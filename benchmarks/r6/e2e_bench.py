"""실제 큐 경로(ALB → Backend → S3·DB → SQS → Worker → DB)로 콜드 스타트와 처리량을 잰다. EKS 환경 전용(dev, kubectl 컨텍스트 pg-dev).

    python benchmarks/r6/e2e_bench.py guard      --backend onnx
    python benchmarks/r6/e2e_bench.py cold       --backend onnx --cycles 5 --out <폴더>             (--execute 없으면 계획만 출력)
    python benchmarks/r6/e2e_bench.py throughput --backend onnx --jobs 60 --repeats 3 --out <폴더>  (--execute 없으면 계획만 출력)

--backend 는 "지금 클러스터에서 도는 Worker 가 이 방식이어야 한다"는 기대값이다. PyTorch↔ONNX 전환은 Git(Config 의 components/experiment-onnx)이 하고, 이 스크립트는
Deployment inference-worker 의 이미지·Pod 어노테이션·설정이 기대값과 같은지 확인(guard)한 뒤에만 측정한다. Worker Deployment 는 하나뿐이라 같은 큐를 두 방식이 동시에 소비할 수 없다.

기본은 **계획만 출력(dry-run)** 이다. 클러스터를 읽고 쓰는 일은 모두 --execute 를 줘야 한다. 이 스크립트는 사용자 승인 뒤에만 --execute 로 돌린다.
이 스크립트가 클러스터에 하는 변경은 단 하나: throughput 에서 ScaledObject inference-worker 의 주석 autoscaling.keda.sh/paused-replicas=1 (Worker 를 1개로 고정, 끝나면 제거).
cold 는 읽기와 장비 API 로 사진을 올리는 것(시험 작업 생성)뿐이다. Argo CD 의 selfHeal 이 주석을 되돌리는지는 실행 때 확인한다.

측정하는 것(원본은 --out 아래 JSON): 콜드 스타트 사이클마다 [접수 시각, Pod 생성, 노드 배치, (새 노드이면) NodeClaim 생성→노드 Ready, 이미지 풀 이벤트(초),
init 컨테이너(모델 다운로드) 시작·종료, 메인 컨테이너 시작, 워커 로그의 preload 보고(load/first/second), Pod Ready, 첫 작업 done].
처리량: 큐에 jobs 건을 한꺼번에 올리고 Worker 1개가 끝내는 간격으로 jobs/s, 작업별 접수→판정 시간(p50·p95·p99).
메트릭이 없는 상태를 0 으로 바꾸지 않는다: 읽지 못한 값은 null.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r6lib  # noqa: E402

CTX = ["--context", os.environ.get("KUBE_CONTEXT", "pg-dev"), "-n", "parking-guardian"]
API = os.environ.get("PG_API", "https://dev.pg.yuhyun-lab.cloud/api/v1")
WORKER = "inference-worker"  # Worker Deployment·ScaledObject 이름(PyTorch·ONNX 공통, 하나뿐)
PAUSE = "autoscaling.keda.sh/paused-replicas"


def kc(*args, inp=None, timeout=120):
    r = subprocess.run(["kubectl", *CTX, *args], capture_output=True, text=True, encoding="utf-8", input=inp, timeout=timeout)
    return r.stdout, r.stderr, r.returncode


def kjson(*args):
    out, err, rc = kc(*args, "-o", "json")
    if rc:
        raise RuntimeError(err[-300:])
    return json.loads(out)


def parse_ts(s: str | None) -> float | None:
    """Kubernetes 의 RFC3339 시각(초 단위)을 epoch 초로. 없으면 None."""
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc).timestamp()


# --- 가드: 기대한 방식의 Worker 하나만 있고 다른 소비자는 없다(R-018) -----------------------------------------------------------

def guard_problems(deployments: list[dict], configmaps: list[dict], expect: str) -> list[str]:
    """Deployment 목록(JSON items)과 ConfigMap 목록에서 구성 문제를 찾는다. expect = 'yolo' | 'onnx'."""
    problems = []
    workers = [d for d in deployments if d["metadata"]["name"].startswith("inference-worker")]
    names = sorted(d["metadata"]["name"] for d in workers)
    if names != [WORKER]:
        problems.append(f"Worker Deployment 는 {WORKER} 하나여야 한다(같은 큐를 두 Deployment 가 소비하면 안 된다): {names}")
    dep = next((d for d in workers if d["metadata"]["name"] == WORKER), None)
    if dep is None:
        return problems
    tpl = dep["spec"]["template"]
    image = next(c["image"] for c in tpl["spec"]["containers"] if c["name"] == WORKER)
    repo = image.split(":")[0].rsplit("/", 1)[-1]
    want_repo = "inference-worker-onnx" if expect == "onnx" else "inference-worker"
    if repo != want_repo:
        problems.append(f"이미지 저장소가 {repo} 이다(기대: {want_repo})")
    ann = (tpl["metadata"].get("annotations") or {}).get("pg/inference-backend")
    if (expect == "onnx") != (ann == "onnx"):
        problems.append(f"Pod 어노테이션 pg/inference-backend={ann!r} 가 기대({expect})와 다르다")
    cfg = [c for c in configmaps if c["metadata"]["name"].startswith("inference-worker-config")]
    backends = {c["data"].get("INFERENCE_BACKEND") for c in cfg}
    if backends != {expect}:
        problems.append(f"inference-worker-config 의 INFERENCE_BACKEND={sorted(map(str, backends))} 가 기대({expect})와 다르다")
    return problems


def pod_backend_problems(pods: list[dict], expect: str) -> list[str]:
    """실행 중인 Pod 가 모두 기대한 방식의 이미지인지(롤링 도중 옛 Pod 가 남아 있지 않은지)."""
    problems = []
    want_repo = "inference-worker-onnx" if expect == "onnx" else "inference-worker"
    for p in pods:
        image = next((c["image"] for c in p["spec"]["containers"] if c["name"] == WORKER), "")
        if image.split(":")[0].rsplit("/", 1)[-1] != want_repo:
            problems.append(f"Pod {p['metadata']['name']} 의 이미지가 {image} 이다(기대 저장소 {want_repo})")
    return problems


def do_guard(expect: str) -> list[str]:
    probs = guard_problems(kjson("get", "deploy")["items"], kjson("get", "configmap")["items"], expect)
    probs += pod_backend_problems(kjson("get", "pods", "-l", f"app.kubernetes.io/name={WORKER}")["items"], expect)
    print(json.dumps({"expect": expect, "problems": probs}, ensure_ascii=False))
    return probs


# --- 장비 API·DB ------------------------------------------------------------------------------------------------------------

def load_device_client():
    sys.path.insert(0, str(r6lib.REPO / "device"))
    from outbox import OutboxItem  # noqa: E402
    from pi_client import post_job  # noqa: E402
    return OutboxItem, post_job


def device_key(serial="RPI-A-GANGNAM-01") -> str:
    out, err, rc = kc("exec", "deploy/backend", "--", "flask", "device-key", serial)
    if rc:
        raise RuntimeError(err[-300:])
    return out.strip().split()[-1]  # 키는 출력하지 않는다


class Db:
    """backend Pod 안에서 SQL 을 받아 JSON 줄로 답하는 프로세스 하나(연결 재사용). 읽기 전용 SELECT 만 보낸다."""
    CODE = ("import json,sys\nfrom app import create_app\nfrom app.extensions import db\nfrom sqlalchemy import text\n"
            "app=create_app()\nctx=app.app_context(); ctx.push()\n"
            "for line in sys.stdin:\n    try:\n        db.session.rollback()\n"
            "        rows=db.session.execute(text(line.strip())).mappings().all()\n"
            "        print(json.dumps([{k:(v.isoformat() if hasattr(v,'isoformat') else v) for k,v in r.items()} for r in rows],default=str),flush=True)\n"
            "    except Exception as e:\n        print(json.dumps({'error':str(e)[:200]}),flush=True)\n")

    def __init__(self):
        self.p = subprocess.Popen(["kubectl", *CTX, "exec", "-i", "deploy/backend", "--", "python", "-u", "-c", self.CODE],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")

    def q(self, sql: str):
        assert sql.lstrip().lower().startswith("select"), "읽기 전용"
        self.p.stdin.write(sql.replace("\n", " ") + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())


TERMINAL = ("done", "stale", "rejected", "dead_lettered")  # 더 이상 바뀌지 않는 상태


def job_status_counts(rows: list[dict], sent: int) -> dict:
    """상태별 건수. done=성공, stale=판정은 저장됐지만 순서 가드로 상태 미반영(정상 처리), rejected·dead_lettered=실패,
    unfinished=아직 끝나지 않음, missing=DB 에서 못 찾음. 합이 sent 와 같다."""
    c = {k: 0 for k in ("done", "stale", "rejected", "dead_lettered")}
    unfinished = 0
    for r in rows:
        st = r.get("status")
        if st in c:
            c[st] += 1
        else:
            unfinished += 1
    c["unfinished"] = unfinished
    c["missing"] = sent - len(rows)
    c["sent"] = sent
    return c


def job_times(rows: list[dict], statuses: tuple = ("done",)) -> list[dict]:
    """detection_jobs 행 → 접수→판정 초. received_at·updated_at 이 모두 있고 상태가 statuses 에 드는 것만."""
    out = []
    for r in rows:
        if r.get("status") not in statuses or not r.get("received_at") or not r.get("updated_at"):
            continue
        a = datetime.fromisoformat(r["received_at"]).timestamp()
        b = datetime.fromisoformat(r["updated_at"]).timestamp()
        out.append({"event_id": r["event_id"], "status": r["status"], "e2e_s": b - a, "done_at": b})
    return out


def throughput_from_done(done_times: list[float]) -> float | None:
    """완료 시각 목록에서 처리량(건/s) = (건수-1) / (마지막 - 처음). 건수가 2 미만이면 None."""
    if len(done_times) < 2:
        return None
    span = max(done_times) - min(done_times)
    return (len(done_times) - 1) / span if span > 0 else None


def send_one(OutboxItem, post_job, key, image: bytes):
    sid = str(uuid.uuid4())
    it = OutboxItem.new(sid, 1, "arrived", image, time.time)
    t0 = time.time()
    try:
        res = post_job(API, key, it, timeout=(5, 120))
        outcome = res.kind
    except Exception as e:  # 클라이언트 쪽 전송 오류(타임아웃 등). 서버가 받았는지는 DB 로 따로 확인한다
        outcome = f"exception:{type(e).__name__}"
    return {"event_id": it.event_id, "session_id": sid, "client_send": t0, "client_resp": time.time(), "outcome": outcome}


def wait_jobs(db: Db, events: list[str], timeout: float) -> list[dict]:
    end = time.time() + timeout
    ids = ",".join(f"'{e}'" for e in events)
    while time.time() < end:
        rows = db.q(f"select event_id,status,received_at,updated_at from detection_jobs where event_id in ({ids})")
        if isinstance(rows, list) and len(rows) == len(events) and all(r["status"] in TERMINAL for r in rows):
            return rows
        time.sleep(1.0)
    return db.q(f"select event_id,status,received_at,updated_at from detection_jobs where event_id in ({ids})")


# --- 콜드 스타트 ---------------------------------------------------------------------------------------------------------------

def collect_pod_timeline(pod: dict, events: list[dict], nodeclaims: list[dict], nodes: dict[str, dict]) -> dict:
    """Pod JSON·이벤트·NodeClaim·Node JSON 에서 콜드 스타트 구간 시각(epoch 초)을 뽑는다. 값이 없으면 None(0 이 아니다)."""
    st = pod["status"]
    conds = {c["type"]: parse_ts(c.get("lastTransitionTime")) for c in st.get("conditions", [])}
    init = (st.get("initContainerStatuses") or [{}])[0].get("state", {}).get("terminated", {})
    main = (st.get("containerStatuses") or [{}])[0].get("state", {}).get("running", {})
    node_name = pod["spec"].get("nodeName")
    nc = next((c for c in nodeclaims if c.get("status", {}).get("nodeName") == node_name), None)
    pulls, cached = [], []
    for e in events:
        if e.get("reason") != "Pulled":
            continue
        item = {"message": e.get("message", ""), "ts": parse_ts(e.get("lastTimestamp") or e.get("eventTime"))}
        (cached if "already present" in e.get("message", "") else pulls).append(item)
    return {
        "pod": pod["metadata"]["name"], "node": node_name, "node_created": parse_ts((nodes.get(node_name) or {}).get("metadata", {}).get("creationTimestamp")),
        "pod_created": parse_ts(pod["metadata"].get("creationTimestamp")), "scheduled": conds.get("PodScheduled"),
        "nodeclaim_created": parse_ts((nc or {}).get("metadata", {}).get("creationTimestamp")),
        "nodeclaim_registered": next((parse_ts(c.get("lastTransitionTime")) for c in (nc or {}).get("status", {}).get("conditions", []) if c["type"] == "Registered"), None),
        "nodeclaim_initialized": next((parse_ts(c.get("lastTransitionTime")) for c in (nc or {}).get("status", {}).get("conditions", []) if c["type"] == "Initialized"), None),
        "init_started": parse_ts(init.get("startedAt")), "init_finished": parse_ts(init.get("finishedAt")),
        "main_started": parse_ts(main.get("startedAt")), "initialized": conds.get("Initialized"), "ready": conds.get("Ready"),
        "image_pulls": pulls, "image_already_present": cached,
        "image_cache": ("miss(풀 발생)" if pulls and not cached else "hit(이미 있음)" if cached and not pulls else "일부" if pulls and cached else None),
    }


def do_cold(args) -> None:
    OutboxItem, post_job = load_device_client()
    if do_guard(args.backend):
        raise SystemExit("가드 실패")
    key = device_key()
    image = (r6lib.REPO / "backend" / "uploads" / "sample_b.jpg").read_bytes()
    db = Db()
    cycles = []
    for i in range(1, args.cycles + 1):
        print(f"[cold {i}/{args.cycles}] 대상 {WORKER}", flush=True)
        end = time.time() + max(args.settle, 900)  # Worker 0개 → inference 노드 0개가 될 때까지(KEDA 축소 + Karpenter 노드 정리). 매 사이클 신규 노드에서 시작
        while time.time() < end and (kjson("get", "pods", "-l", f"app.kubernetes.io/name={WORKER}")["items"]
                                     or kjson("get", "nodes", "-l", "pg/pool=inference")["items"]):
            time.sleep(10)
        time.sleep(5)
        sent = send_one(OutboxItem, post_job, key, image)
        rows = wait_jobs(db, [sent["event_id"]], 600)
        pods = kjson("get", "pods", "-l", f"app.kubernetes.io/name={WORKER}")["items"]
        events = kjson("get", "events")["items"]
        ncs = json.loads(kc("get", "nodeclaims.karpenter.sh", "-o", "json")[0] or '{"items":[]}')["items"]
        nodes = {n["metadata"]["name"]: n for n in kjson("get", "nodes")["items"]}
        logs = kc("logs", pods[0]["metadata"]["name"], "-c", WORKER)[0] if pods else ""
        tl = [collect_pod_timeline(p, [e for e in events if e["involvedObject"].get("name") == p["metadata"]["name"]], ncs, nodes) for p in pods]
        for t in tl:  # 이 사이클에서 노드가 새로 만들어졌는가(접수 5초 전 이후 생성)
            t["new_node_this_cycle"] = None if t["node_created"] is None else t["node_created"] >= sent["client_send"] - 5
        cycles.append({"cycle": i, "sent": sent, "job": rows, "status_counts": job_status_counts(rows, 1), "timeline": tl,
                       "worker_log_tail": logs[-3000:]})
        r6lib.write_json(Path(args.out) / f"cold-cycle{i}.json", cycles[-1])
        print(f"  사이클 {i} 저장(원본)", flush=True)

    r6lib.write_json(Path(args.out) / "cold-all.json", {"conditions": r6lib.conditions({"backend": args.backend}), "cycles": cycles})


# --- 처리량 --------------------------------------------------------------------------------------------------------------------

def do_throughput(args) -> None:
    OutboxItem, post_job = load_device_client()
    if do_guard(args.backend):
        raise SystemExit("가드 실패")
    key = device_key()
    images = [(r6lib.REPO / "backend" / "uploads" / f"sample_{n}.jpg").read_bytes() for n in "bef"]
    db = Db()
    results = []
    try:
        kc("annotate", f"scaledobject/{WORKER}", "autoscaling.keda.sh/paused-replicas=1", "--overwrite")  # KEDA 가 Worker 를 1개로 고정한다
        while kjson("get", "deploy", WORKER)["status"].get("readyReplicas", 0) < 1:
            time.sleep(3)
        for rep in range(1, args.repeats + 1):
            print(f"[throughput {rep}/{args.repeats}] {args.jobs}건", flush=True)
            with ThreadPoolExecutor(8) as ex:  # 접수는 빠르게(202), 처리는 Worker 가 한 건씩
                sent = list(ex.map(lambda i: send_one(OutboxItem, post_job, key, images[i % len(images)]), range(args.jobs)))
            ok_ids = [x["event_id"] for x in sent if not x["outcome"].startswith("exception:")]
            wait_jobs(db, ok_ids, 900)  # 전송 오류 건은 기다리지 않고, 마지막에 DB 에 들어갔는지만 본다
            ids = ",".join(f"'{x['event_id']}'" for x in sent)
            rows = db.q(f"select event_id,status,received_at,updated_at from detection_jobs where event_id in ({ids})")
            jt = job_times(rows, ("done", "stale"))
            counts = job_status_counts(rows, len(sent))
            results.append({"repeat": rep, "sent": len(sent), "status_counts": counts, "processed": len(jt),
                            "client_outcomes": {k: sum(1 for x in sent if x["outcome"] == k) for k in {x["outcome"] for x in sent}},
                            "jobs_per_second": throughput_from_done([j["done_at"] for j in jt]),
                            "e2e_s": r6lib.summarize([j["e2e_s"] for j in jt]), "jobs": jt})
            r6lib.write_json(Path(args.out) / f"throughput-rep{rep}.json", results[-1])
    finally:
        kc("annotate", f"scaledobject/{WORKER}", "autoscaling.keda.sh/paused-replicas-")  # 주석 제거 = 원래 자동 확장으로 복원
    r6lib.write_json(Path(args.out) / "throughput-all.json", {"conditions": r6lib.conditions({"backend": args.backend, "paused_replicas_annotation_removed": True}), "repeats": results,
                                                              "jobs_per_second": r6lib.summarize([r["jobs_per_second"] for r in results])})


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("phase", choices=["guard", "cold", "throughput"])
    ap.add_argument("--backend", required=True, choices=["yolo", "onnx"], help="지금 클러스터의 Worker 가 이 방식이어야 한다(기대값)")
    ap.add_argument("--cycles", type=int, default=5)
    ap.add_argument("--jobs", type=int, default=60)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--settle", type=int, default=240, help="cold: 사이클 사이 노드 정리를 기다리는 초")
    ap.add_argument("--out", default="r6-e2e-out")
    ap.add_argument("--execute", action="store_true", help="클러스터에 실제로 접속·변경한다(없으면 계획만 출력)")
    args = ap.parse_args()

    if args.phase == "guard":
        raise SystemExit(1 if do_guard(args.backend) else 0)
    plan = {"phase": args.phase, "backend": args.backend, "cycles": args.cycles, "jobs": args.jobs, "repeats": args.repeats, "out": args.out,
            "cluster_changes": "throughput 만: ScaledObject/inference-worker 에 paused-replicas=1 주석(끝나면 제거). 그 밖은 읽기와 장비 API 업로드뿐"}
    if not args.execute:
        print("계획만 출력(--execute 없음):", json.dumps(plan, ensure_ascii=False, indent=1))
        return
    (do_cold if args.phase == "cold" else do_throughput)(args)


if __name__ == "__main__":
    main()
