"""R6 측정 도구의 순수 계산·가드 테스트 (클러스터·모델 없이). 실행: backend/venv/Scripts/python -m pytest benchmarks/r6/test_r6.py"""
import importlib.util
import math
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import r6lib  # noqa: E402
import accuracy_compare as ac  # noqa: E402


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


e2e = _load("e2e_bench", "e2e_bench.py")
cost = _load("cost_report", "cost_report.py")


def test_percentile_matches_linear_interpolation():
    xs = list(range(1, 101))
    assert r6lib.percentile(xs, 50) == pytest.approx(50.5)
    assert r6lib.percentile(xs, 95) == pytest.approx(95.05)
    assert r6lib.percentile(xs, 99) == pytest.approx(99.01)
    assert r6lib.percentile([7], 99) == 7
    assert r6lib.percentile([], 50) is None


def test_summarize_ignores_none_and_nan_and_never_invents_zero():
    s = r6lib.summarize([None, float("nan")])
    assert s["n"] == 0 and s["mean"] is None and s["p95"] is None
    s = r6lib.summarize([1.0, None, 3.0])
    assert s["n"] == 2 and s["mean"] == 2.0 and s["std"] == pytest.approx(math.sqrt(2))
    assert r6lib.summarize([4.0])["std"] is None


def test_cost_per_1000_jobs_formula():
    # 시간당 $0.36, 1건/s -> 3600건/h -> 1,000건 = $0.1
    assert r6lib.cost_per_1000_jobs(1.0, 0.36) == pytest.approx(0.1)
    assert r6lib.cost_per_1000_jobs(2.0, 0.36, workers_per_node=1) == pytest.approx(0.05)
    assert r6lib.cost_per_1000_jobs(0.0, 0.36) is None
    assert r6lib.cost_per_1000_jobs(None, 0.36) is None


def test_cost_with_cold_start_is_not_cheaper_than_full_utilization():
    base = r6lib.cost_per_1000_jobs(1.0, 0.36)
    burst = r6lib.cost_per_1000_jobs_with_cold_start(1.0, 0.36, jobs_per_burst=100, cold_start_seconds=90)
    assert burst > base
    assert burst == pytest.approx(0.36 * (90 + 100) / 3600 / 100 * 1000)


def test_cost_report_row_parses_optional_fields():
    r = cost.row("c7i.large/onnx,0.09,1.1")
    assert "usd_per_1000_jobs_scale_to_zero" not in r
    r = cost.row("c7i.large/onnx,0.09,1.1,1,92.8,50")
    assert r["usd_per_1000_jobs_scale_to_zero"] > r["usd_per_1000_jobs_full_utilization"]


def test_iou():
    assert ac.iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert ac.iou([0, 0, 10, 10], [20, 20, 30, 30]) == 0.0
    assert ac.iou([0, 0, 10, 10], [5, 0, 15, 10]) == pytest.approx(50 / 150)
    assert ac.iou(None, [0, 0, 1, 1]) is None


def deploy(name="inference-worker", image="123.dkr.ecr/parking-guardian/inference-worker:t", ann=None):
    return {"metadata": {"name": name}, "spec": {"template": {"metadata": {"annotations": ann or {}},
            "spec": {"containers": [{"name": "inference-worker", "image": image}]}}}}


def cfg(backend):
    return {"metadata": {"name": "inference-worker-config-abc"}, "data": {"INFERENCE_BACKEND": backend}}


ONNX_IMAGE = "123.dkr.ecr/parking-guardian/inference-worker-onnx:t"


def test_guard_accepts_matching_configurations():
    assert e2e.guard_problems([deploy()], [cfg("yolo")], "yolo") == []
    assert e2e.guard_problems([deploy(image=ONNX_IMAGE, ann={"pg/inference-backend": "onnx"})], [cfg("onnx")], "onnx") == []


def test_guard_blocks_a_second_worker_deployment():
    probs = e2e.guard_problems([deploy(), deploy("inference-worker-onnx", ONNX_IMAGE)], [cfg("yolo")], "yolo")
    assert any("같은 큐" in p for p in probs)


def test_guard_blocks_expectation_mismatch_in_image_annotation_and_config():
    # ONNX 를 기대하는데 PyTorch 구성이 떠 있다
    probs = e2e.guard_problems([deploy()], [cfg("yolo")], "onnx")
    assert len(probs) == 3
    # PyTorch 를 기대하는데 ONNX 구성이 떠 있다
    probs = e2e.guard_problems([deploy(image=ONNX_IMAGE, ann={"pg/inference-backend": "onnx"})], [cfg("onnx")], "yolo")
    assert len(probs) == 3


def test_guard_blocks_missing_worker():
    assert e2e.guard_problems([], [], "yolo")


def test_pod_backend_problems_catch_old_pod_left_during_rollout():
    pod = lambda img: {"metadata": {"name": "p"}, "spec": {"containers": [{"name": "inference-worker", "image": img}]}}
    assert e2e.pod_backend_problems([pod(ONNX_IMAGE)], "onnx") == []
    assert e2e.pod_backend_problems([pod("x/inference-worker:t"), pod(ONNX_IMAGE)], "onnx")


def test_throughput_from_done_times():
    assert e2e.throughput_from_done([10.0, 11.0, 12.0, 13.0]) == pytest.approx(1.0)
    assert e2e.throughput_from_done([5.0]) is None
    assert e2e.throughput_from_done([5.0, 5.0]) is None


def test_job_times_skips_unfinished_and_missing_values():
    rows = [{"event_id": "a", "status": "done", "received_at": "2026-12-11T10:00:00+00:00", "updated_at": "2026-12-11T10:00:02.5+00:00"},
            {"event_id": "b", "status": "queued", "received_at": "2026-12-11T10:00:00+00:00", "updated_at": None},
            {"event_id": "c", "status": "done", "received_at": None, "updated_at": "2026-12-11T10:00:01+00:00"}]
    out = e2e.job_times(rows)
    assert [j["event_id"] for j in out] == ["a"] and out[0]["e2e_s"] == pytest.approx(2.5)


def test_parse_ts_none_stays_none():
    assert e2e.parse_ts(None) is None
    assert e2e.parse_ts("1970-01-01T00:00:10Z") == 10.0


def test_variants_are_deterministic_jpegs():
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    img = np.full((120, 160, 3), 100, np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    v1 = ac.make_variants(buf.tobytes(), 3)
    v2 = ac.make_variants(buf.tobytes(), 3)
    assert [n for n, _ in v1] == ["flip", "scale75", "bright+30"] and v1 == v2


def test_job_status_counts_and_statuses():
    import e2e_bench as e
    rows = [{"status": "done"}, {"status": "stale"}, {"status": "rejected"}, {"status": "processing"}]
    c = e.job_status_counts(rows, 5)
    assert c == {"done": 1, "stale": 1, "rejected": 1, "dead_lettered": 0, "unfinished": 1, "missing": 1, "sent": 5}
    r = [{"event_id": "a", "status": "stale", "received_at": "2026-12-11T00:00:00", "updated_at": "2026-12-11T00:00:02"}]
    assert e.job_times(r) == [] and len(e.job_times(r, ("done", "stale"))) == 1
