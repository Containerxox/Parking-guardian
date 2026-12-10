"""Does the Worker judge photos the same way with each inference backend? (Stage 3b)

    python judgement.py yolo      # PyTorch Worker
    python judgement.py onnx      # ONNX Runtime Worker (same image with WORKER_INFERENCE_BACKEND=onnx, or the inference-worker-onnx image)

Run it against the pg-phase2 stack with the matching Worker running. It sends the four sample photos through the real path
(API -> S3 -> SQS -> Worker -> PostgreSQL) and checks, per photo, the verdict the Worker stored, and which backend stored it
(detection_results.model_version):
  sample_f  no vehicle                          -> no_vehicle
  sample_e  windshield with a disabled sticker  -> permitted
  sample_b  windshield without a sticker, twice (arrived + refresh in one session) -> violation, linked to a violation
A photo that is not a violation may still carry a violation_id: when the zone has an open violation, such a photo is the one that
ends it (the existing closing rule). So the link is only required for the violation case, where it must exist.
It checks correctness only. It measures no time and compares no accuracy.
"""
import os
import sys

from harness import *  # noqa: F401,F403

backend = sys.argv[1] if len(sys.argv) > 1 else "yolo"
assert backend in ("yolo", "onnx"), "usage: judgement.py yolo|onnx"
guard()
IMG_PERMITTED = open(os.path.join(ROOT, "backend/uploads/sample_e.jpg"), "rb").read()


def run(photo, events):
    session = new_session()
    for seq, event in enumerate(events, start=1):
        assert send(item(session, seq, event, photo)).kind == "accepted"
    wait(lambda: len(job_rows(session)) == len(events) and all(r[2] == "done" for r in job_rows(session)), 150, what="jobs done")
    rows = db("select r.verdict, r.model_version, r.violation_id from detection_results r join detection_jobs j on j.id = r.job_id"
              " where j.session_id = %s order by j.seq", session)
    return session, rows


failures = []


def check(label, rows, verdict, violation):
    ok = all(r[0] == verdict and r[1] == backend for r in rows) and (not violation or rows[-1][2] is not None)
    print(("PASS" if ok else "FAIL"), label, rows)
    if not ok:
        failures.append(label)


_, rows = run(IMG_EMPTY, ["arrived"])
check("sample_f no vehicle", rows, "no_vehicle", False)
_, rows = run(IMG_PERMITTED, ["arrived", "refresh"])
check("sample_e permitted", rows, "permitted", False)
_, rows = run(IMG_CAR, ["arrived", "refresh"])
check("sample_b violation", rows, "violation", True)
print("queue", qcount(), "dlq", qcount("pg-judgement-dlq.fifo"))
sys.exit(1 if failures else 0)
