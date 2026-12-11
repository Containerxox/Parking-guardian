"""R6-3: 클러스터 안에서 보내는 큐 사전 적재 방식 처리량 시험 — Worker 구성 A/B/C 를 같은 노드에서 교차 실행한다.

    python benchmarks/r6/load_test.py plan
    python benchmarks/r6/load_test.py run --out <폴더> --execute [--jobs 120] [--repeats 3]

구성(요청 CPU 는 시험 Pod 에만 적용. 실제 Deployment·ScaledObject 설정은 읽기만 하고 바꾸지 않는다):
  A  Worker 1개, cpu request 1000m (현재 운영값)
  B  Worker 1개, cpu request  800m
  C  Worker 2개, cpu request  800m 씩 (같은 노드)
교차 순서: A B C | C B A | A B C (시험 시간대·노드 상태 영향을 분산)

한 번의 시험(run):
  1. Worker 시험 Pod 를 만든다(운영 Deployment 의 Pod 템플릿 복사, 이름·라벨만 다름. 처리는 /tmp/go 파일이 생길 때까지 대기시킨다).
     → 스케줄러가 노드 CPU/메모리 요청을 실제로 검사한다(노드 선택은 hostname 하나로 고정, 풀 nodeAffinity·toleration 은 그대로).
  2. 클러스터 안 전송 Pod(백엔드 이미지)가 시험 장비 5대로 장비마다 한 스레드로 **순차** 전송한다(세션마다 새 session_id, seq 1).
     KEDA 는 paused-replicas=0 으로 Worker 를 0 으로 고정해 둔 상태라 운영 Worker 는 큐를 소비하지 않는다.
  3. 전부 큐에 발행(DB queued, SQS visible)된 것을 확인한 뒤 /tmp/go 를 만들어 처리를 시작시킨다.
  4. 모두 끝나면 Worker 로그(job_claimed/job_done/job_stale 의 ts·duration_ms)·DB·cgroup·노드 /proc/stat 을 수집하고 Pod 를 지운다.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import statistics as st
import subprocess
import sys
import time
import datetime as dt
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r6lib  # noqa: E402
import node_tests as nt  # noqa: E402
import e2e_bench as eb  # noqa: E402

REPO = r6lib.REPO
SERIALS = ["RPI-A-GANGNAM-01", "RPI-A-PANGYO-01", "RPI-A-SUWON-01", "RPI-B-HQ-01", "RPI-B-LOGIS-01"]
CONFIGS = {"A": {"workers": 1, "cpu": "1000m"}, "B": {"workers": 1, "cpu": "800m"}, "C": {"workers": 2, "cpu": "800m"}}
ORDER = ["A", "B", "C", "C", "B", "A", "A", "B", "C"]
SENDER_URL = "http://backend.parking-guardian.svc:5000/api/v1"  # 클러스터 안 Service 로 직접(ALB·인터넷 경유 없음)
NODE_PRICE_PER_H = 0.11771  # m7i-flex.large 서울 on-demand

SENDER_SCRIPT = r'''
import json, os, sys, time, uuid, threading
sys.path.insert(0, "/tmp/device")
from outbox import OutboxItem
from pi_client import post_job
sys.path.insert(0, os.getcwd())
from app.cli import dev_api_key
url, per_dev = sys.argv[1], int(sys.argv[2])
serials = sys.argv[3:]
imgs = [open(f"/tmp/img/sample_{n}.jpg", "rb").read() for n in "bef"]
out, lock = [], threading.Lock()
def run(serial, di):
    key = dev_api_key(serial)
    for i in range(per_dev):  # 장비 하나는 순차 전송: 응답(202)을 받은 뒤 다음 세션을 보낸다
        sid = str(uuid.uuid4())
        it = OutboxItem.new(sid, 1, "arrived", imgs[(di + i) % 3], time.time)
        t0 = time.time()
        try:
            r = post_job(url, key, it, timeout=(5, 120)); outcome = r.kind
        except Exception as e:
            outcome = "exception:" + type(e).__name__
        with lock:
            out.append({"serial": serial, "event_id": it.event_id, "session_id": sid, "t_send": t0, "t_resp": time.time(), "outcome": outcome})
ts = [threading.Thread(target=run, args=(s, i)) for i, s in enumerate(serials)]
[t.start() for t in ts]; [t.join() for t in ts]
print("RESULT " + json.dumps(out))
'''


def sender_pod(deploy_spec: dict) -> dict:
    s = copy.deepcopy(deploy_spec)
    c = s["containers"][0]
    c["command"], c["args"] = ["sleep", "14400"], []
    for k in ("livenessProbe", "readinessProbe", "startupProbe", "ports"):
        c.pop(k, None)
    c["resources"] = {"requests": {"cpu": "100m", "memory": "256Mi"}, "limits": {"memory": "1Gi"}}
    s.pop("affinity", None)
    s.pop("topologySpreadConstraints", None)
    s["restartPolicy"] = "Always"
    return {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "r6-sender", "labels": {"app.kubernetes.io/name": "r6-test", "r6/purpose": "benchmark"}}, "spec": s}


def worker_pod(spec: dict, node: str, name: str, cpu: str) -> dict:
    s = copy.deepcopy(spec)
    aff = s.get("affinity", {})
    aff.pop("podAntiAffinity", None)  # 시험 Pod 는 라벨이 달라 어차피 적용되지 않는다. 운영 설정은 결과 문서에 따로 기록한다
    s["affinity"] = aff
    s.pop("topologySpreadConstraints", None)
    s["nodeSelector"] = {"kubernetes.io/hostname": node}
    c = s["containers"][0]
    orig = (c.get("command") or []) + (c.get("args") or [])
    c["command"] = ["sh", "-c", "while [ ! -e /tmp/go ]; do sleep 0.2; done; exec " + " ".join(orig)]
    c["args"] = []
    for k in ("livenessProbe", "readinessProbe", "startupProbe"):
        c.pop(k, None)
    c["resources"]["requests"]["cpu"] = cpu  # CPU limit 은 원래 없다(그대로). 메모리 request·limit·스레드 수는 그대로
    s["restartPolicy"] = "Always"
    return {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": name, "labels": {"app.kubernetes.io/name": "r6-test", "r6/purpose": "benchmark", "r6/role": "worker"}}, "spec": s}


def k(*a, **kw):
    return nt.kc(*a, **kw)


def pct(xs, p):
    xs = sorted(xs)
    if not xs:
        return None
    i = (len(xs) - 1) * p
    lo, hi = int(i), min(int(i) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (i - lo)


def ts(s: str) -> float:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def node_cpu(pod="r6-anchor") -> dict | None:
    """노드(호스트) 전체 CPU 시간 — 컨테이너에서도 /proc/stat 은 호스트 값이다."""
    out = k("exec", pod, "--", "head", "-1", "/proc/stat", check=False).split()
    if len(out) < 9:
        return None
    v = list(map(int, out[1:9]))
    return {"user": v[0], "nice": v[1], "system": v[2], "idle": v[3], "iowait": v[4], "irq": v[5], "softirq": v[6], "steal": v[7]}


def pod_cgroup(pod: str) -> dict:
    out = k("exec", pod, "-c", "inference-worker", "--", "sh", "-c",
            "cat /sys/fs/cgroup/cpu.stat; echo MEMPEAK $(cat /sys/fs/cgroup/memory.peak 2>/dev/null); echo MEMCUR $(cat /sys/fs/cgroup/memory.current)", check=False)
    d = {}
    for line in out.splitlines():
        p = line.split()
        if len(p) == 2:
            d[p[0]] = int(p[1]) if p[1].isdigit() else p[1]
    return d


def sqs_visible() -> dict | None:
    """SQS 대기 메시지 수(읽기 전용 조회). URL 은 출력하지 않는다."""
    try:
        cm = json.loads(subprocess.run(["kubectl", "--context", "pg-dev", "-n", "parking-guardian", "get", "cm", "queue-config-7ct9h6t9tk", "-o", "json"],
                                       capture_output=True, text=True, encoding="utf-8").stdout)["data"]
        url = cm["SQS_QUEUE_URL"]
        r = subprocess.run(["aws", "--profile", "parking-guardian", "--region", "ap-northeast-2", "sqs", "get-queue-attributes", "--queue-url", url,
                            "--attribute-names", "ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible", "--output", "json"],
                           capture_output=True, text=True, encoding="utf-8")
        a = json.loads(r.stdout)["Attributes"]
        return {"visible": int(a["ApproximateNumberOfMessages"]), "not_visible": int(a["ApproximateNumberOfMessagesNotVisible"])}
    except Exception:
        return None


def parse_logs(text: str) -> list[dict]:
    rows = []
    for line in text.splitlines():
        try:
            j = json.loads(line)
        except ValueError:
            continue
        if j.get("event") in ("job_claimed", "job_done", "job_stale", "worker_ready", "job_failed", "job_apply_failed"):
            rows.append(j)
    return rows


def one_run(i: int, cfg: str, spec: dict, node: str, out: Path, db: "eb.Db", jobs: int, send_rec: dict) -> dict:
    c = CONFIGS[cfg]
    names = [f"r6-lt-{cfg.lower()}-{i}-{n}" for n in range(1, c["workers"] + 1)]
    rec = {"run": i, "config": cfg, "workers": c["workers"], "cpu_request": c["cpu"], "pods": names}
    t_create = time.time()
    for n in names:
        k("create", "-f", "-", inp=json.dumps(worker_pod(spec, node, n, c["cpu"])))
    pods = [nt.wait_pod(n, "ready", 300) for n in names]  # 대기 상태로 Ready(초기화 모델 다운로드 포함)
    rec["pod_ready_seconds"] = [nt.cond_time(p, "Ready") - t_create for p in pods]
    rec["nodes"] = sorted({p["spec"]["nodeName"] for p in pods})
    rec["scheduled_same_node"] = rec["nodes"] == [node]
    desc = k("describe", "node", node, check=False) if False else subprocess.run(["kubectl", "--context", "pg-dev", "describe", "node", node], capture_output=True, text=True, encoding="utf-8").stdout
    m = re.search(r"Allocated resources:.*?cpu\s+(\S+) \((\d+)%\)\s+(\S+)\s+\(\d+%\)\s*\n\s*memory\s+(\S+) \((\d+)%\)", desc, re.S)
    rec["node_allocated_requests"] = {"cpu": m.group(1), "cpu_pct": int(m.group(2)), "memory": m.group(4), "memory_pct": int(m.group(5))} if m else None
    rec["restart_before"] = [p["status"]["containerStatuses"][0]["restartCount"] for p in pods]
    time.sleep(10)  # 초기화 컨테이너의 파일 쓰기(writeback)가 끝나도록

    # 3. 클러스터 안 전송: 큐에 미리 채운다
    per_dev = jobs // len(SERIALS)
    t_fill = time.time()
    r = subprocess.run(["kubectl", "--context", "pg-dev", "-n", "parking-guardian", "exec", "r6-sender", "--", "python", "/tmp/send.py", SENDER_URL, str(per_dev), *SERIALS],
                       capture_output=True, text=True, encoding="utf-8")
    line = next((l for l in r.stdout.splitlines() if l.startswith("RESULT ")), None)
    if not line:
        raise RuntimeError("전송 실패: " + (r.stderr or r.stdout)[-300:])
    sent = json.loads(line[7:])
    rec["fill_seconds"] = time.time() - t_fill
    rec["send_outcomes"] = {o: sum(1 for x in sent if x["outcome"] == o) for o in {x["outcome"] for x in sent}}
    ids = [x["event_id"] for x in sent if not x["outcome"].startswith("exception:")]
    idl = ",".join(f"'{e}'" for e in ids)
    deadline = time.time() + 120
    while time.time() < deadline:  # 모두 발행(queued)될 때까지(Relay 가 pending_publish 를 보낸다)
        rows = db.q(f"select status,count(*) as n from detection_jobs where event_id in ({idl}) group by status")
        cnt = {r_["status"]: r_["n"] for r_ in rows} if isinstance(rows, list) else {}
        if cnt.get("queued", 0) == len(ids):
            break
        time.sleep(1)
    rec["status_before_release"] = cnt
    rec["sqs_before_release"] = sqs_visible()
    rec["published_all"] = cnt.get("queued", 0) == len(ids)
    if not rec["published_all"]:
        raise RuntimeError(f"큐 발행 미완료: {cnt}")

    # 4. 처리 시작
    cg0 = {n: pod_cgroup(n) for n in names}
    nc0 = node_cpu()
    t_release = time.time()
    for n in names:
        k("exec", n, "-c", "inference-worker", "--", "touch", "/tmp/go")
    deadline = time.time() + 600
    while time.time() < deadline:
        rows = db.q(f"select status,count(*) as n from detection_jobs where event_id in ({idl}) group by status")
        cnt = {r_["status"]: r_["n"] for r_ in rows} if isinstance(rows, list) else {}
        if sum(v for s_, v in cnt.items() if s_ in ("done", "stale", "dead_lettered", "rejected")) >= len(ids):
            break
        time.sleep(1)
    t_end = time.time()
    time.sleep(2)
    cg1 = {n: pod_cgroup(n) for n in names}
    nc1 = node_cpu()
    rec["t_release"], rec["t_end_seen"] = t_release, t_end
    rec["status_after"] = cnt

    # 수집
    logs = {n: parse_logs(k("logs", n, "-c", "inference-worker", check=False)) for n in names}
    ids_rows = db.q(f"select event_id,status,worker_id,received_at,published_at,updated_at from detection_jobs where event_id in ({idl})")
    (out / f"run{i}-{cfg}-db.json").write_text(json.dumps(ids_rows, ensure_ascii=False, default=str), encoding="utf-8")
    (out / f"run{i}-{cfg}-logs.json").write_text(json.dumps(logs, ensure_ascii=False), encoding="utf-8")
    (out / f"run{i}-{cfg}-send.json").write_text(json.dumps(sent, ensure_ascii=False), encoding="utf-8")
    pods_after = [json.loads(k("get", "pod", n, "-o", "json")) for n in names]
    rec["restart_after"] = [p["status"]["containerStatuses"][0]["restartCount"] for p in pods_after]
    rec["oom_killed"] = [bool((p["status"]["containerStatuses"][0].get("lastState", {}).get("terminated") or {}).get("reason") == "OOMKilled") for p in pods_after]
    rec["cpu_usec_delta"] = {n: cg1[n].get("usage_usec", 0) - cg0[n].get("usage_usec", 0) for n in names}
    rec["throttled_delta"] = {n: cg1[n].get("nr_throttled", 0) - cg0[n].get("nr_throttled", 0) for n in names}
    rec["memory_peak_mib"] = {n: round(int(cg1[n].get("MEMPEAK", 0) or 0) / 2**20, 1) for n in names}
    if nc0 and nc1:
        d = {x: nc1[x] - nc0[x] for x in nc0}
        tot = sum(d.values())
        rec["node_cpu_pct"] = {x: round(100 * d[x] / tot, 2) for x in d} if tot else None
    rec.update(analyze(logs, ids_rows, t_release, names))
    for n in names:
        nt.delete(n)
    return rec


def analyze(logs: dict, rows: list[dict], t_release: float, names: list[str]) -> dict:
    ev = [dict(e, pod=n) for n, es in logs.items() for e in es]
    claimed = [e for e in ev if e["event"] == "job_claimed"]
    done = [e for e in ev if e["event"] in ("job_done", "job_stale")]
    ready = [ts(e["ts"]) for e in ev if e["event"] == "worker_ready"]
    claim_ts = {e["job_id"]: ts(e["ts"]) for e in claimed}
    svc = [e["duration_ms"] / 1000 for e in done if e.get("duration_ms") is not None]
    done_t = sorted(ts(e["ts"]) for e in done)
    out = {"inference_started": len(claimed), "job_done_events": sum(e["event"] == "job_done" for e in ev), "job_stale_events": sum(e["event"] == "job_stale" for e in ev),
           "worker_ready_after_release_s": [round(r - t_release, 2) for r in sorted(ready)]}
    if done_t:
        first_claim = min(claim_ts.values()) if claim_ts else done_t[0]
        out["drain_seconds_first_claim_to_last_done"] = done_t[-1] - first_claim
        out["throughput_node_jobs_per_s"] = len(done_t) / (done_t[-1] - first_claim) if done_t[-1] > first_claim else None
        out["throughput_steady_jobs_per_s"] = (len(done_t) - 1) / (done_t[-1] - done_t[0]) if len(done_t) > 1 and done_t[-1] > done_t[0] else None
        out["completion_since_release_s"] = {"p50": pct([t - t_release for t in done_t], .5), "p95": pct([t - t_release for t in done_t], .95), "p99": pct([t - t_release for t in done_t], .99)}
    if svc:
        out["service_time_s"] = {"n": len(svc), "mean": st.mean(svc), "p50": pct(svc, .5), "p95": pct(svc, .95), "p99": pct(svc, .99), "max": max(svc)}
    per = {}
    for n in names:
        d = sorted(ts(e["ts"]) for e in ev if e["pod"] == n and e["event"] in ("job_done", "job_stale"))
        c_ = [ts(e["ts"]) for e in ev if e["pod"] == n and e["event"] == "job_claimed"]
        sv = [e["duration_ms"] / 1000 for e in ev if e["pod"] == n and e["event"] in ("job_done", "job_stale") and e.get("duration_ms") is not None]
        per[n] = {"jobs": len(d), "jobs_per_s": (len(d) / (d[-1] - min(c_))) if d and c_ and d[-1] > min(c_) else None, "service_mean_s": st.mean(sv) if sv else None}
    out["per_worker"] = per
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["plan", "run"])
    ap.add_argument("--out", default="r6-3-load-out")
    ap.add_argument("--jobs", type=int, default=120)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--execute", action="store_true")
    a = ap.parse_args()
    order = ORDER if a.repeats == 3 else ORDER[: 3 * a.repeats]
    if a.action == "plan" or not a.execute:
        print(json.dumps({"configs": CONFIGS, "order": order, "jobs_per_run": a.jobs, "devices": len(SERIALS)}, ensure_ascii=False, indent=1))
        return
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    spec = nt.deploy_spec()
    backend_spec = json.loads(k("get", "deploy", "backend", "-o", "json"))["spec"]["template"]["spec"]
    if eb.do_guard("onnx"):
        raise SystemExit("가드 실패")
    results, db = [], eb.Db()
    t0 = time.time()
    try:
        k("annotate", f"scaledobject/{eb.WORKER}", "autoscaling.keda.sh/paused-replicas=0", "--overwrite")  # KEDA 가 Worker 를 0 으로 고정 = 운영 Worker 가 큐를 소비하지 않는다
        k("create", "-f", "-", inp=json.dumps(nt.anchor_pod(spec)))
        node = nt.wait_pod("r6-anchor", "ready")["spec"]["nodeName"]
        k("create", "-f", "-", inp=json.dumps(sender_pod(backend_spec)))
        nt.wait_pod("r6-sender", "ready")
        # 전송 도구 설치: 장비 클라이언트 코드·시험 사진·전송 스크립트
        subprocess.run(["kubectl", "--context", "pg-dev", "-n", "parking-guardian", "exec", "-i", "r6-sender", "--", "sh", "-c", "cat > /tmp/send.py"], input=SENDER_SCRIPT, text=True, encoding="utf-8", check=True)
        tar = subprocess.run(["tar", "cf", "-", "-C", str(REPO), "device/outbox.py", "device/pi_client.py"] + [f"backend/uploads/sample_{n}.jpg" for n in "bef"], capture_output=True, check=True).stdout
        subprocess.run(["kubectl", "--context", "pg-dev", "-n", "parking-guardian", "exec", "-i", "r6-sender", "--", "sh", "-c",
                        "mkdir -p /tmp/x /tmp/img && tar xf - -C /tmp/x && mv /tmp/x/device /tmp/device && mv /tmp/x/backend/uploads/*.jpg /tmp/img/"], input=tar, check=True)
        print("준비 완료", node, round(time.time() - t0), flush=True)
        for i, cfg in enumerate(order, 1):
            print(f"[run {i}/{len(order)}] 구성 {cfg}", flush=True)
            try:
                rec = one_run(i, cfg, spec, node, out, db, a.jobs, {})
            except Exception as e:  # 하나가 실패해도 정리하고 중단한다(예상 못한 장애 → 멈춘다)
                print("  실패:", e, flush=True)
                results.append({"run": i, "config": cfg, "error": str(e)})
                r6lib.write_json(out / "summary.json", results)
                raise
            results.append(rec)
            r6lib.write_json(out / "summary.json", results)
            print("  ", {x: rec.get(x) for x in ("throughput_node_jobs_per_s", "throughput_steady_jobs_per_s", "inference_started", "job_stale_events", "restart_after", "scheduled_same_node")}, flush=True)
    finally:
        k("annotate", f"scaledobject/{eb.WORKER}", "autoscaling.keda.sh/paused-replicas-", check=False)  # 주석 제거 = 원래 자동 확장 복원
        for pod in k("get", "pods", "-l", "r6/purpose=benchmark", "-o", "name", check=False).split():
            k("delete", pod, "--wait=false", "--grace-period=5", check=False)
        print("정리 완료(KEDA 주석 제거, 시험 Pod 삭제). 총 시간(초):", round(time.time() - t0), flush=True)


if __name__ == "__main__":
    main()
