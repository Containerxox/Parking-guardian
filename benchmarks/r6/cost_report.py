"""작업 1,000건당 EC2 비용 표를 만든다. 가격과 처리량은 인자로 받는다(이 스크립트는 값을 만들어 내지 않는다).

    python benchmarks/r6/cost_report.py --case "m7i-flex.large/onnx,0.1,0.9" --case "c7i.large/onnx,0.09,1.1,1,92.8,50"

--case "이름,시간당USD,Worker 1개의 처리량(건/s)[,노드당 Worker 수=1[,콜드 스타트 초[,burst 당 건수]]]"
  - 가동률 100%(노드가 쉬지 않음)일 때의 하한값 = 시간당 비용 / (처리량 × 3600) × 1000
  - 콜드 스타트 초와 burst 건수를 주면 Scale-to-Zero 로 burst 마다 노드를 새로 띄우는 경우의 비용도 같이 낸다(노드가 뜨는 시간도 과금되므로).
EC2 외 비용(NAT·ALB·RDS·SQS·S3·로그 등)은 포함하지 않는다. 공통 고정비라 방식·유형 비교에는 차이가 없고, 전체 비용은 R7 에서 본다.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r6lib  # noqa: E402


def row(spec: str) -> dict:
    p = [x.strip() for x in spec.split(",")]
    name, price, jps = p[0], float(p[1]), float(p[2])
    wpn = float(p[3]) if len(p) > 3 and p[3] else 1.0
    cold = float(p[4]) if len(p) > 4 and p[4] else None
    burst = int(p[5]) if len(p) > 5 and p[5] else None
    out = {"case": name, "hourly_usd": price, "jobs_per_second_per_worker": jps, "workers_per_node": wpn,
           "usd_per_1000_jobs_full_utilization": r6lib.cost_per_1000_jobs(jps, price, wpn)}
    if cold is not None and burst:
        out["cold_start_seconds"], out["jobs_per_burst"] = cold, burst
        out["usd_per_1000_jobs_scale_to_zero"] = r6lib.cost_per_1000_jobs_with_cold_start(jps, price, burst, cold, wpn)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--case", action="append", required=True)
    args = ap.parse_args()
    print(json.dumps([row(c) for c in args.case], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
