"""R6-2B: 같은 노드 한 대에서 (1) fetch-models init 메모리 시험, (2) PyTorch↔ONNX 번갈아 비교. 격리된 시험용 Pod 만 쓴다(큐를 소비하지 않음).

    python benchmarks/r6/node_tests.py plan                      # 계획만 출력
    python benchmarks/r6/node_tests.py run --out <폴더> --execute   # 앵커 Pod → init 시험 A·B → 노드 비교 → 정리

만드는 Pod(모두 label r6/purpose=benchmark, 끝나면 삭제):
  r6-anchor            작은 Pod. inference 노드를 한 대 만들고 시험 내내 노드가 '빈 노드'로 지워지지 않게 붙들어 둔다. 이후 모든 시험 Pod 는 nodeName 으로 이 노드에 놓는다.
  r6-initmem-a-<MiB>-<n>  (A) fetch-models 와 같은 명령(aws s3 sync, ONNX 모델)을 일반 컨테이너로 실행하고 cgroup 메모리(current/anon/file/dirty/writeback)를 0.25초마다 로그로 남긴다. restartPolicy Never.
  r6-initmem-b-<MiB>-<n>  (B) 실제 Deployment 와 같은 모양: initContainers=fetch-models(같은 명령, limit 만 바꿈) + 대기 메인. restartPolicy Always(재시작 횟수·init 전체 시간 측정).
  r6-ab-<backend>-<n>   (노드 비교) Worker Deployment 의 Pod 템플릿 그대로(requests 1000m/1536Mi, limit 2Gi, 같은 SA·configMap·모델 fetch), 명령만 sleep. 한 번에 하나씩만 띄운다.
Worker Deployment·ScaledObject·ConfigMap 은 읽기만 한다. 리소스 설정은 바꾸지 않는다.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r6lib  # noqa: E402

NS = ["--context", "pg-dev", "-n", "parking-guardian"]
LIMITS = [256, 384, 512]
ROUNDS = 3
AB_ORDER = ["yolo", "onnx", "onnx", "yolo", "yolo", "onnx"]  # A B B A A B: 순서(캐시·시간대) 영향을 상쇄


def kc(*args, inp=None, check=True, timeout=300):
    r = subprocess.run(["kubectl", *NS, *args], input=inp, capture_output=True, text=True, encoding="utf-8", timeout=timeout)
    if check and r.returncode:
        raise RuntimeError(f"kubectl {' '.join(args[:3])} 실패: {r.stderr[-400:]}")
    return r.stdout


def kjson(*args):
    return json.loads(kc(*args, "-o", "json"))


def deploy_spec() -> dict:
    return kjson("get", "deploy", "inference-worker")["spec"]["template"]["spec"]


def sleep_main(requests=None, limits=None):
    return {"name": "main", "image": "public.ecr.aws/aws-cli/aws-cli:2.38.6", "command": ["sleep", "7200"],
            "resources": {"requests": requests or {"cpu": "10m", "memory": "16Mi"}, "limits": limits or {"memory": "64Mi"}}}


def base_pod(name: str, spec: dict, node: str | None) -> dict:
    spec = copy.deepcopy(spec)
    spec.get("affinity", {}).pop("podAntiAffinity", None)
    if node:
        spec["nodeName"] = node
        spec.pop("affinity", None)
    return {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": name, "labels": {"app.kubernetes.io/name": "r6-test", "r6/purpose": "benchmark"}}, "spec": spec}


def anchor_pod(spec: dict) -> dict:
    s = copy.deepcopy(spec)
    s["containers"] = [sleep_main()]
    s.pop("initContainers", None)
    s.pop("volumes", None)
    s["restartPolicy"] = "Always"
    return base_pod("r6-anchor", s, None)


SAMPLER = r'''
cg=/sys/fs/cgroup
rm -rf /models/* 2>/dev/null
echo "CONF aws=$(aws --version 2>&1 | head -1) limit=$(cat $cg/memory.max) file0=$(awk '/^file /{print $2}' $cg/memory.stat) anon0=$(awk '/^anon /{print $2}' $cg/memory.stat)"
echo "AWSCFG $(cat ~/.aws/config 2>/dev/null | tr '\n' ' ') maxconc=${AWS_MAX_CONCURRENT_REQUESTS:-default}"
( while true; do echo "S $(date +%s.%N) cur=$(cat $cg/memory.current) $(awk '/^(anon|file|file_dirty|file_writeback|shmem) /{printf "%s=%s ",$1,$2}' $cg/memory.stat)"; sleep 0.25; done ) &
SP=$!
echo "START $(date +%s.%N)"
aws s3 sync "s3://${MODELS_BUCKET}/${MODEL_VERSION}-onnx/" /models/onnx/ --no-progress
rc=$?
echo "END $(date +%s.%N) rc=$rc"
kill $SP 2>/dev/null
echo "PEAK $(cat $cg/memory.peak 2>/dev/null)"
echo "EVENTS $(tr '\n' ' ' < $cg/memory.events)"
echo "STAT_END $(awk '/^(anon|file|file_dirty|file_writeback) /{printf "%s=%s ",$1,$2}' $cg/memory.stat)"
exit $rc
'''


def initmem_a(spec: dict, node: str, lim: int, n: int) -> dict:
    init = copy.deepcopy(spec["initContainers"][0])
    init["command"], init["args"] = ["/bin/sh", "-c"], [SAMPLER]
    init["resources"] = {"requests": {"cpu": "100m", "memory": "128Mi"}, "limits": {"memory": f"{lim}Mi"}}
    s = copy.deepcopy(spec)
    s["initContainers"] = []
    s.pop("initContainers")
    s["containers"] = [init]
    s["restartPolicy"] = "Never"
    return base_pod(f"r6-initmem-a-{lim}-{n}", s, node)


def initmem_b(spec: dict, node: str, lim: int, n: int) -> dict:
    s = copy.deepcopy(spec)
    s["initContainers"][0]["resources"] = {"requests": {"cpu": "100m", "memory": "128Mi"}, "limits": {"memory": f"{lim}Mi"}}
    s["containers"] = [sleep_main()]
    s["restartPolicy"] = "Always"
    return base_pod(f"r6-initmem-b-{lim}-{n}", s, node)


def worker_shape(spec: dict, node: str, backend: str, n: int) -> dict:
    s = copy.deepcopy(spec)
    c = s["containers"][0]
    c["command"], c["args"] = ["sleep", "7200"], []
    for k in ("livenessProbe", "readinessProbe", "startupProbe", "ports"):
        c.pop(k, None)
    c["envFrom"] = [e for e in c.get("envFrom", []) if "configMapRef" in e]
    s["restartPolicy"] = "Always"
    if backend == "yolo":  # 같은 App 커밋의 PyTorch Worker 이미지와 v1/ 모델
        c["image"] = re.sub(r"/inference-worker-onnx:", "/inference-worker:", c["image"])
        arg = s["initContainers"][0]["args"][0]
        arg = arg.replace('${MODEL_VERSION}-onnx/', '${MODEL_VERSION}/').replace("/models/onnx/", "/models/").replace("ls -l /models/onnx", "ls -l /models")
        s["initContainers"][0]["args"] = [arg]
    return base_pod(f"r6-ab-{backend}-{n}", s, node)


def wait_pod(name: str, cond: str, timeout=600):
    end = time.time() + timeout
    while time.time() < end:
        out = kc("get", "pod", name, "-o", "json", check=False)
        if out:
            pod = json.loads(out)
            if cond == "ready" and any(c["type"] == "Ready" and c["status"] == "True" for c in pod["status"].get("conditions", [])):
                return pod
            if cond == "done" and pod["status"].get("phase") in ("Succeeded", "Failed"):
                return pod
        time.sleep(2)
    raise TimeoutError(name)


def delete(name: str):
    kc("delete", "pod", name, "--wait=true", "--grace-period=5", check=False)


def parse_sampler(log: str) -> dict:
    t0 = tend = None
    peak = {"cur": 0, "anon": 0, "file": 0, "file_dirty": 0, "file_writeback": 0}
    series = []
    for line in log.splitlines():
        if line.startswith("START "):
            t0 = float(line.split()[1])
        elif line.startswith("END "):
            tend = float(line.split()[1])
        elif line.startswith("S "):
            kv = dict(p.split("=") for p in line.split()[2:] if "=" in p)
            row = {"t": float(line.split()[1]), **{k: int(v) for k, v in kv.items()}}
            series.append(row)
            for k, key in (("cur", "cur"), ("anon", "anon"), ("file", "file"), ("file_dirty", "file_dirty"), ("file_writeback", "file_writeback")):
                if key in row:
                    peak[k] = max(peak[k], row[key])
    mib = {k: round(v / 2**20, 1) for k, v in peak.items()}
    ev = next((l for l in log.splitlines() if l.startswith("EVENTS")), None)
    pk = next((l.split()[1] for l in log.splitlines() if l.startswith("PEAK") and len(l.split()) > 1), None)
    return {"sampler_peak_mib": mib, "samples": len(series), "download_seconds": (tend - t0) if (t0 and tend) else None,
            "memory_peak_file_mib": round(int(pk) / 2**20, 1) if pk else None, "events": ev, "last_sample": series[-1] if series else None, "series": series}


def term_state(pod: dict, name="fetch-models", init=False) -> dict:
    key = "initContainerStatuses" if init else "containerStatuses"
    cs = next((c for c in pod["status"].get(key, []) if c["name"] == name), {})
    st = cs.get("state", {}).get("terminated") or {}
    last = cs.get("lastState", {}).get("terminated") or {}
    return {"restartCount": cs.get("restartCount"), "state_reason": st.get("reason"), "exitCode": st.get("exitCode"), "started": st.get("startedAt"), "finished": st.get("finishedAt"),
            "last_reason": last.get("reason"), "last_exitCode": last.get("exitCode"), "last_started": last.get("startedAt"), "last_finished": last.get("finishedAt")}


def cond_time(pod: dict, typ: str):
    c = next((c for c in pod["status"].get("conditions", []) if c["type"] == typ), None)
    return r6lib_ts(c["lastTransitionTime"]) if c else None


def r6lib_ts(s):
    import datetime as dt
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def run_initmem(spec, node, out: Path):
    res = {"A": [], "B": []}
    for rnd in range(1, ROUNDS + 1):
        for lim in LIMITS:  # 한도를 라운드마다 섞어 시간대 영향을 분산
            name = f"r6-initmem-a-{lim}-{rnd}"
            print(f"[A] {name}", flush=True)
            kc("create", "-f", "-", inp=json.dumps(initmem_a(spec, node, lim, rnd)))
            pod = wait_pod(name, "done")
            log = kc("logs", name, "-c", "fetch-models", check=False)
            (out / f"{name}.log").write_text(log, encoding="utf-8")
            (out / f"{name}-pod.json").write_text(json.dumps(pod, ensure_ascii=False, indent=1), encoding="utf-8")
            row = {"limit_mib": lim, "round": rnd, **term_state(pod, init=False), **{k: v for k, v in parse_sampler(log).items() if k != "series"}}
            res["A"].append(row)
            print("   ", {k: row[k] for k in ("state_reason", "exitCode", "download_seconds", "sampler_peak_mib", "memory_peak_file_mib")}, flush=True)
            delete(name)
    for rnd in range(1, ROUNDS + 1):
        for lim in LIMITS:
            name = f"r6-initmem-b-{lim}-{rnd}"
            print(f"[B] {name}", flush=True)
            kc("create", "-f", "-", inp=json.dumps(initmem_b(spec, node, lim, rnd)))
            pod = wait_pod(name, "ready")
            ts = term_state(pod, init=True)
            sched, inited, ready = cond_time(pod, "PodScheduled"), cond_time(pod, "Initialized"), cond_time(pod, "Ready")
            log = kc("logs", name, "-c", "fetch-models", check=False)
            prev = kc("logs", name, "-c", "fetch-models", "--previous", check=False)
            (out / f"{name}.log").write_text(log, encoding="utf-8")
            (out / f"{name}-previous.log").write_text(prev, encoding="utf-8")
            (out / f"{name}-pod.json").write_text(json.dumps(pod, ensure_ascii=False, indent=1), encoding="utf-8")
            row = {"limit_mib": lim, "round": rnd, **ts, "init_phase_seconds": inited - sched if (sched and inited) else None, "ready_after_sched": ready - sched if (sched and ready) else None}
            res["B"].append(row)
            print("   ", {k: row[k] for k in ("restartCount", "last_reason", "init_phase_seconds")}, flush=True)
            delete(name)
    return res


def run_ab(spec, node, out: Path, images: Path):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    results = []
    count = {"yolo": 0, "onnx": 0}
    for i, backend in enumerate(AB_ORDER, 1):
        count[backend] += 1
        n = count[backend]
        name = f"r6-ab-{backend}-{n}"
        print(f"[AB {i}/{len(AB_ORDER)}] {name}", flush=True)
        kc("create", "-f", "-", inp=json.dumps(worker_shape(spec, node, backend, n)))
        pod = wait_pod(name, "ready")
        (out / f"{name}-pod.json").write_text(json.dumps(pod, ensure_ascii=False, indent=1), encoding="utf-8")
        time.sleep(20)  # init 의 파일 쓰기(writeback)가 끝나도록
        runner = ["python", str(Path(__file__).resolve().parent / "run_in_pod.py"), "--exec", f"kubectl --context pg-dev -n parking-guardian exec -i {name} -c inference-worker --",
                  "--images", str(images), "--out", str(out / f"run{i}-{backend}"), "--script", "bench_inference.py", "--", "warm", "--backends", backend, "--rounds", "1",
                  "--n", "100", "--warmup", "10", "--threads", "1"]
        r = subprocess.run(runner, capture_output=True, text=True, encoding="utf-8")
        (out / f"run{i}-{backend}.log").write_text(r.stdout[-6000:] + r.stderr[-2000:], encoding="utf-8")
        results.append({"order": i, "backend": backend, "pod": name, "rc": r.returncode, "node": pod["spec"]["nodeName"]})
        delete(name)
        time.sleep(15)
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["plan", "run"])
    ap.add_argument("--out", default="r6-2b-out")
    ap.add_argument("--images", default="docs/r6-onnx/raw/r6-1-pytorch-v2/images")
    ap.add_argument("--execute", action="store_true")
    a = ap.parse_args()
    if a.action == "plan" or not a.execute:
        print(json.dumps({"limits_MiB": LIMITS, "rounds": ROUNDS, "init_trials": len(LIMITS) * ROUNDS * 2, "ab_order": AB_ORDER, "note": "--execute 없으면 계획만"}, ensure_ascii=False, indent=1))
        return
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    spec = deploy_spec()
    t_start = time.time()
    try:
        kc("create", "-f", "-", inp=json.dumps(anchor_pod(spec)))
        pod = wait_pod("r6-anchor", "ready")
        node = pod["spec"]["nodeName"]
        (out / "anchor-pod.json").write_text(json.dumps(pod, ensure_ascii=False, indent=1), encoding="utf-8")
        (out / "node.json").write_text(kc("get", "node", node, "-o", "json") if False else subprocess.run(["kubectl", "--context", "pg-dev", "get", "node", node, "-o", "json"], capture_output=True, text=True, encoding="utf-8").stdout, encoding="utf-8")
        print("노드 준비 완료", time.time() - t_start, flush=True)
        init_res = run_initmem(spec, node, out)
        r6lib.write_json(out / "initmem-summary.json", init_res)
        ab_res = run_ab(spec, node, out, Path(a.images))
        r6lib.write_json(out / "ab-summary.json", ab_res)
    finally:
        for pod in kc("get", "pods", "-l", "r6/purpose=benchmark", "-o", "name", check=False).split():
            kc("delete", pod, "--wait=false", "--grace-period=5", check=False)
        print("정리 완료. 총 시간(초):", round(time.time() - t_start), flush=True)


if __name__ == "__main__":
    main()
