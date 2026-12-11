"""PyTorch(yolo)와 ONNX Runtime(onnx)의 추론 시간을 같은 이미지·같은 스레드 수로 잰다. 앱의 추론 객체(build_inference)를 그대로 쓴다.

    python benchmarks/r6/bench_inference.py cold --backends yolo,onnx --runs 5  --images <폴더> --threads 1 --out <폴더>
    python benchmarks/r6/bench_inference.py warm --backends yolo,onnx --rounds 3 --n 100 --images <폴더> --threads 1 --out <폴더>

cold  새 프로세스를 띄워 (파이썬 모듈 가져오기) + (모델 적재) + (첫·둘째 추론) + (실제 사진 첫 판정)을 잰다. 모델별 --runs 회, 두 방식을 번갈아·무작위 순서로.
      모델 파일은 OS 페이지 캐시에 있을 수 있다. S3 다운로드·이미지 풀·노드 생성은 이 스크립트가 아니라 e2e_bench.py 가 잰다(Pod 수준).
warm  새 프로세스에서 적재·워밍업 후 --warmup 건을 버리고 --n 건을 잰다. --rounds 회, 방식을 번갈아·무작위 순서로. 사진은 폴더 안 파일을 돌려 가며 쓴다.
      건별: 디코드, 앞유리 모델, 스티커 모델(앞유리를 찾았을 때만), 전체(analyze 호출 전체), 판정 결과. 회차별: CPU 시간, RSS 피크, cgroup 스로틀링 변화.
      처리량은 "한 건씩 순차 처리(동시성 1)일 때 1/평균 시간"이다. 실제 큐 경로의 처리량은 e2e_bench.py.

로컬(개발 PC)에서 돌린 값은 동작 확인용이다. 근거로 쓰는 수치는 EKS 노드의 Pod 안에서 같은 명령으로 잰 것만이다(R6_PLAN §1).
"""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r6lib  # noqa: E402


def child_cold(args) -> dict:
    t0 = time.perf_counter()
    images = r6lib.list_images(args.images)
    inf = r6lib.build_backend(args.backend, args.threads)  # app 모듈 가져오기 포함
    t_built = time.perf_counter()
    report = inf.preload()  # 적재 + 합성 입력 2회(load_seconds, first/second_inference_seconds)
    t_ready = time.perf_counter()
    first = None
    if images:
        data = images[0].read_bytes()
        s = time.perf_counter()
        res = inf.analyze(data, images[0].name)
        first = {"image": images[0].name, "seconds": time.perf_counter() - s, "verdict": res.verdict}
    return {"mode": "cold", "backend": args.backend, "threads": args.threads, "import_and_build_seconds": t_built - t0,
            "preload": report, "ready_seconds_after_build": t_ready - t_built, "process_to_ready_seconds": t_ready - t0,
            "first_real_photo": first, "process": r6lib.process_stats()}


def child_warm(args) -> dict:
    import cv2
    import numpy as np

    images = r6lib.list_images(args.images)
    if not images:
        raise SystemExit("이미지가 없다: " + str(args.images))
    blobs = [(p.name, p.read_bytes()) for p in images]
    inf = r6lib.build_backend(args.backend, args.threads)
    report = inf.preload()

    # 단계별 시간: 모델에 닿는 _detect 호출만 감싼다(앱 코드는 바꾸지 않는다). 호출 순서 = 앞유리 먼저, 스티커는 앞유리를 찾았을 때만.
    stage = []
    orig = inf._detect

    def timed(model, image, size):
        s = time.perf_counter()
        out = orig(model, image, size)
        stage.append(time.perf_counter() - s)
        return out

    inf._detect = timed

    def one(i):
        name, data = blobs[i % len(blobs)]
        stage.clear()
        s = time.perf_counter()
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)  # 디코드 시간만 따로(analyze 가 다시 디코드한다)
        decode = time.perf_counter() - s
        s = time.perf_counter()
        res = inf.analyze(data, name)
        total = time.perf_counter() - s
        return {"image": name, "verdict": res.verdict, "decode_s": decode, "window_s": stage[0] if stage else None,
                "sticker_s": stage[1] if len(stage) > 1 else None, "analyze_s": total, "has_window": res.has_window,
                "window_conf": (res.window or {}).get("confidence"), "n_stickers": len(res.stickers),
                "shape": None if img is None else list(img.shape[:2])}

    for i in range(args.warmup):
        one(i)
    app0 = r6lib.app_stage_totals()  # 앱 자신의 단계 히스토그램(Worker 가 /metrics 로 내보내는 것과 같은 계측)
    cg0, ps0 = r6lib.cgroup_cpu_stat(), r6lib.process_stats()
    wall0 = time.perf_counter()
    rows = [one(i) for i in range(args.n)]
    wall = time.perf_counter() - wall0
    cg1, ps1 = r6lib.cgroup_cpu_stat(), r6lib.process_stats()
    app1 = r6lib.app_stage_totals()
    app_means = {st: (app1[st][0] - app0.get(st, (0, 0))[0]) / (app1[st][1] - app0.get(st, (0, 0))[1])
                 for st in app1 if app1[st][1] - app0.get(st, (0, 0))[1] > 0} if app1 else None
    delta = None
    if cg0 and cg1:
        delta = {k: cg1[k] - cg0[k] for k in cg1 if k in cg0 and k in ("usage_usec", "nr_periods", "nr_throttled", "throttled_usec")}
    return {"mode": "warm", "backend": args.backend, "threads": args.threads, "preload": report, "n": args.n, "warmup": args.warmup,
            "wall_seconds": wall, "jobs_per_second_sequential": args.n / wall if wall > 0 else None,
            "cpu_seconds": ps1["cpu_seconds"] - ps0["cpu_seconds"], "rss_mib": ps1["rss_mib"], "peak_rss_mib": ps1["peak_rss_mib"],
            "cgroup_delta": delta, "rows": rows,
            # 하니스 보정용: jobs_per_second_sequential 은 사진마다 따로 하는 디코드(one() 의 imdecode)를 포함하므로 부풀려진다. analyze 만의 값을 따로 둔다.
            "jobs_per_second_analyze_only": args.n / sum(r["analyze_s"] for r in rows),
            "app_stage_means_s": app_means, "runtime": r6lib.runtime_info()}


def run_child(argv_extra: list[str]) -> dict:
    cmd = [sys.executable, str(Path(__file__).resolve()), "--child", *argv_extra]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"자식 프로세스 실패({proc.returncode}): {proc.stderr[-600:]}")
    line = [ln for ln in proc.stdout.splitlines() if ln.startswith("R6JSON ")]
    if not line:
        raise RuntimeError("자식 출력에 결과가 없다: " + proc.stdout[-300:])
    return json.loads(line[-1][len("R6JSON "):])


def summarize_runs(mode: str, runs: list[dict]) -> dict:
    out = {}
    for backend in sorted({r["backend"] for r in runs}):
        rs = [r for r in runs if r["backend"] == backend]
        if mode == "cold":
            out[backend] = {
                "runs": len(rs),
                "import_and_build_s": r6lib.summarize([r["import_and_build_seconds"] for r in rs]),
                "load_s": r6lib.summarize([r["preload"]["load_seconds"] for r in rs]),
                "first_inference_s": r6lib.summarize([r["preload"]["first_inference_seconds"] for r in rs]),
                "second_inference_s": r6lib.summarize([r["preload"]["second_inference_seconds"] for r in rs]),
                "process_to_ready_s": r6lib.summarize([r["process_to_ready_seconds"] for r in rs]),
                "first_real_photo_s": r6lib.summarize([(r["first_real_photo"] or {}).get("seconds") for r in rs]),
                "peak_rss_mib": r6lib.summarize([r["process"]["peak_rss_mib"] for r in rs]),
            }
        else:
            rows = [x for r in rs for x in r["rows"]]
            out[backend] = {
                "rounds": len(rs), "photos": len(rows),
                "analyze_s": r6lib.summarize([x["analyze_s"] for x in rows]),
                "decode_s": r6lib.summarize([x["decode_s"] for x in rows]),
                "window_s": r6lib.summarize([x["window_s"] for x in rows]),
                "sticker_s": r6lib.summarize([x["sticker_s"] for x in rows]),
                "per_round_mean_analyze_s": [r6lib.summarize([x["analyze_s"] for x in r["rows"]])["mean"] for r in rs],
                "jobs_per_second_sequential": r6lib.summarize([r["jobs_per_second_sequential"] for r in rs]),
                "cpu_seconds_per_photo": r6lib.summarize([r["cpu_seconds"] / r["n"] for r in rs]),
                "peak_rss_mib": r6lib.summarize([r["peak_rss_mib"] for r in rs]),
                "cgroup_throttled_periods": [(r["cgroup_delta"] or {}).get("nr_throttled") for r in rs],
                "verdicts": {x["image"]: x["verdict"] for x in rows},
            }
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["cold", "warm"])
    ap.add_argument("--backends", default="yolo,onnx")
    ap.add_argument("--backend", help=argparse.SUPPRESS)
    ap.add_argument("--images", required=True)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--runs", type=int, default=5, help="cold: 방식마다 새 프로세스 실행 횟수")
    ap.add_argument("--rounds", type=int, default=3, help="warm: 방식마다 회차 수")
    ap.add_argument("--n", type=int, default=100, help="warm: 회차마다 측정 건수")
    ap.add_argument("--warmup", type=int, default=10, help="warm: 버리는 건수")
    ap.add_argument("--seed", type=int, default=20261211)
    ap.add_argument("--out")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()

    if args.child:
        res = child_cold(args) if args.mode == "cold" else child_warm(args)
        print("R6JSON " + json.dumps(res, default=str))
        return

    backends = [b.strip() for b in args.backends.split(",") if b.strip()]
    count = args.runs if args.mode == "cold" else args.rounds
    order = [b for b in backends for _ in range(count)]
    random.Random(args.seed).shuffle(order)  # 두 방식을 섞어 순서·열 상태(CPU 크레딧) 영향을 나눠 가진다
    runs = []
    for i, backend in enumerate(order, 1):
        extra = [args.mode, "--backend", backend, "--images", args.images, "--threads", str(args.threads),
                 "--n", str(args.n), "--warmup", str(args.warmup)]
        print(f"[{i}/{len(order)}] {args.mode} {backend}", flush=True)
        r = run_child(extra)
        r["order_index"] = i
        runs.append(r)
    result = {"conditions": r6lib.conditions({"threads": args.threads, "seed": args.seed, "order": order,
                                              "images": [p.name for p in r6lib.list_images(args.images)]}),
              "summary": summarize_runs(args.mode, runs), "runs": runs}
    out = Path(args.out) if args.out else Path("r6-out")
    path = out / f"{args.mode}-{time.strftime('%Y%m%dT%H%M%S')}.json"
    r6lib.write_json(path, result)
    print(json.dumps(result["summary"], ensure_ascii=False, indent=1))
    print("원본:", path)


if __name__ == "__main__":
    main()
