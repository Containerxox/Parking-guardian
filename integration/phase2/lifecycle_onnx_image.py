"""Worker lifecycle for the inference-worker-onnx image (the other scripts address the `inference-worker` service by name).

    docker compose stop inference-worker; docker compose --profile onnx up -d inference-worker-onnx; python lifecycle_onnx_image.py

1. idle `docker stop`: exit code 0.   2. SIGKILL while a photo is processed: after restart another claim finishes it, one result.
Correctness of the lifecycle only; no time is judged.
"""
import subprocess
import time

from harness import *  # noqa: F401,F403

guard()
NAME = "pg-phase2-inference-worker-onnx-1"


def docker(*args):
    return subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")


assert docker("inspect", "-f", "{{.State.Running}}", NAME).stdout.strip() == "true", "start inference-worker-onnx first"
assert docker("inspect", "-f", "{{.State.Running}}", "pg-phase2-inference-worker-1").stdout.strip() != "true", "stop the `inference-worker` service first"
wait(lambda: "ready" in docker("logs", NAME).stdout + docker("logs", NAME).stderr, 60, what="inference-worker-onnx ready")

# 1. idle stop
docker("stop", "-t", "60", NAME)
code = int(docker("inspect", "-f", "{{.State.ExitCode}}", NAME).stdout.strip())
print("idle stop exit code", code)
assert code == 0
docker("start", NAME)
wait(lambda: "ready" in docker("logs", "--since", "30s", NAME).stdout + docker("logs", "--since", "30s", NAME).stderr, 60, what="ready again")

# 2. SIGKILL while processing
s = new_session()
assert send(item(s, 1, "arrived", IMG_CAR)).kind == "accepted"
wait(lambda: job_rows(s) and job_rows(s)[0][2] == "processing", 60, 0.2, what="processing")
docker("kill", NAME)
print("killed while:", job_rows(s))
docker("start", NAME)
rows = wait(lambda: job_rows(s) if job_rows(s) and job_rows(s)[0][2] == "done" else None, 180, what="done after takeover")
n = db("select count(*) from detection_results r join detection_jobs j on j.id = r.job_id where j.session_id = %s", s)[0][0]
print("after restart:", rows, "results", n)
assert rows[0][3] >= 2 and n == 1
print("PASS")
