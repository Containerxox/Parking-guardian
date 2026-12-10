# F6 only. The DLQ scenario (F7) is faults3b.py: a photo that is simply missing is rejected at once as `missing_image`
# and never reaches the DLQ, so waiting for dead_lettered after deleting the inbox photo cannot succeed.
import time
from harness import *
guard()

# F6 worker killed while it holds the job
dc("restart", "inference-worker")
s = new_session(); send(item(s, 1, "arrived"))
wait(lambda: db("select claim_attempt from detection_jobs where session_id=%s and status='processing'", s), 120, 0.3, what="claimed")
t_kill = time.time()
subprocess.run(["docker", "kill", "pg-phase2-inference-worker-1"], check=True, capture_output=True)
print("F6 killed while processing:", job_rows(s))
dc("start", "inference-worker")
wait(lambda: job_rows(s) and job_rows(s)[0][2] == "done", 240, 2, what="F6 done")
print(f"F6 recovered after {time.time()-t_kill:.0f}s:", job_rows(s), "results:", db("select count(*) from detection_results r join detection_jobs j on j.result_id=r.id where j.session_id=%s", s))
