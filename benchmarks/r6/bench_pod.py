"""Worker 와 같은 조건(이미지·리소스·노드 유형·모델 fetch)의 '시험용 Pod' 를 만들고 지운다. 큐를 소비하지 않는다(명령 = sleep).

    python benchmarks/r6/bench_pod.py create --name r6-bench-pytorch --out <폴더>      (--execute 없으면 매니페스트만 출력)
    python benchmarks/r6/bench_pod.py delete --name r6-bench-pytorch --execute

왜 별도 Pod 인가: 실행 중인 Worker Pod 안에서 추론을 돌리면 컨테이너 메모리 한도(2Gi)를 Worker 프로세스와 나눠 써서 OOM 위험이 있고, 큐 처리와 CPU 를 다툰다.
Deployment `inference-worker` 의 Pod 템플릿을 그대로 복사하고 바꾸는 것은 이름·라벨(app.kubernetes.io/name=r6-bench, 그래서 PodMonitor·KEDA·가드에 잡히지 않음)·
명령(sleep)·프로브 제거·Secret 제거(DB 접속 정보 불필요)뿐이다. ServiceAccount(S3 모델 읽기 권한)·이미지·리소스·nodeAffinity·toleration·configMap 환경변수·initContainer 는 같다.
"""
from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
import time
from pathlib import Path

CTX = ["--context", "pg-dev", "-n", "parking-guardian"]


def kubectl(*args, inp=None, check=True):
    r = subprocess.run(["kubectl", *CTX, *args], input=inp, capture_output=True, text=True, encoding="utf-8")
    if check and r.returncode:
        raise SystemExit(f"kubectl 실패: {r.stderr[-500:]}")
    return r.stdout


def build_manifest(deploy: dict, name: str) -> dict:
    tpl = copy.deepcopy(deploy["spec"]["template"])
    spec = tpl["spec"]
    spec["restartPolicy"] = "Always"  # Worker Deployment 와 같다: init 이 죽으면 재시도(재시작 횟수는 측정 항목)
    spec.get("affinity", {}).pop("podAntiAffinity", None)
    c = spec["containers"][0]
    c["command"], c["args"] = ["sleep", "7200"], []
    for k in ("livenessProbe", "readinessProbe", "startupProbe", "ports"):
        c.pop(k, None)
    c["envFrom"] = [e for e in c.get("envFrom", []) if "configMapRef" in e]  # Secret(pipeline-secrets) 제외
    return {"apiVersion": "v1", "kind": "Pod",
            "metadata": {"name": name, "labels": {"app.kubernetes.io/name": "r6-bench", "r6/purpose": "benchmark"}},
            "spec": spec}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["create", "delete"])
    ap.add_argument("--name", required=True)
    ap.add_argument("--out", default=".")
    ap.add_argument("--execute", action="store_true")
    a = ap.parse_args()
    if a.action == "delete":
        if not a.execute:
            print(f"계획만: kubectl delete pod {a.name}")
            return
        print(kubectl("delete", "pod", a.name, "--wait=true", check=False))
        return
    deploy = json.loads(kubectl("get", "deploy", "inference-worker", "-o", "json"))
    man = build_manifest(deploy, a.name)
    if not a.execute:
        print(json.dumps(man, ensure_ascii=False, indent=1)[:3000])
        return
    t0 = time.time()
    kubectl("create", "-f", "-", inp=json.dumps(man))
    print("생성 요청", a.name, flush=True)
    end = time.time() + 900
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    while time.time() < end:
        pod = json.loads(kubectl("get", "pod", a.name, "-o", "json", check=False) or "{}")
        if not pod:
            raise SystemExit("Pod 가 사라졌다(노드 삭제 등)")
        if any(c["type"] == "Ready" and c["status"] == "True" for c in pod["status"].get("conditions", [])):
            break
        failed = pod["status"].get("phase") == "Failed"
        if failed:  # Karpenter 가 빈 노드를 지우기 전에 원인 자료를 저장한다
            (out / f"{a.name}-FAILED-pod.json").write_text(json.dumps(pod, ensure_ascii=False, indent=1), encoding="utf-8")
            for c in ("fetch-models", "inference-worker"):
                (out / f"{a.name}-FAILED-{c}.log").write_text(kubectl("logs", a.name, "-c", c, check=False), encoding="utf-8")
            raise SystemExit(f"Pod 실패: 원본을 {out} 에 저장")
        time.sleep(3)
    else:
        raise SystemExit("Ready 시간 초과")
    (out / f"{a.name}-pod.json").write_text(json.dumps(pod, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / f"{a.name}-events.json").write_text(kubectl("get", "events", "--field-selector", f"involvedObject.name={a.name}", "-o", "json"), encoding="utf-8")
    print(f"Ready (생성 요청 후 {time.time() - t0:.0f}초). 원본 저장:", out)


if __name__ == "__main__":
    main()
