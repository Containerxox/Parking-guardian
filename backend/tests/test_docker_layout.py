"""How the Docker build is laid out. Static checks on the files only; the images are built by CI and docker compose.

  inference-worker  API dependencies + onnxruntime + OpenCV, no torch, no YOLOv5 (`flask judge-worker`; INFERENCE_BACKEND=onnx only).
  api     no torch, no YOLOv5, no OpenCV (INFERENCE_BACKEND=none). It is the LAST stage, so a plain `docker build` makes it.
PyTorch was removed in R6-4: no stage may bring torch or the YOLOv5 source back.
"""
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
DOCKERFILE = (BACKEND / "Dockerfile").read_text(encoding="utf-8")
COMPOSE = (BACKEND.parent / "docker-compose.yml").read_text(encoding="utf-8")


def stages():
    """{stage name: its text}, in file order."""
    parts = re.split(r"^(?=FROM )", DOCKERFILE, flags=re.MULTILINE)
    named = {}
    for part in parts:
        match = re.match(r"FROM \S+ AS (\S+)", part)
        if match:
            named[match.group(1)] = part
    return named


def test_the_targets_exist_and_the_api_stays_the_default():
    found = stages()

    assert list(found) == ["base", "inference-worker", "api"]  # no ai-deps / PyTorch stage, no inference-worker-onnx (merged into inference-worker)
    assert "prototype" not in found and "inference" not in found
    assert list(found)[-1] == "api"  # the last stage is what a plain `docker build` produces


def test_api_image_has_no_ai_dependencies():
    api = stages()["api"]

    for forbidden in ("torch", "yolov5", "libgl", "opencv"):
        assert forbidden not in api.lower(), forbidden
    assert "requirements.txt" in api


def test_api_image_keeps_the_migrations_and_the_start_command():
    api = stages()["api"]

    assert "flask db upgrade" in api and "MIGRATE_ON_START" in api
    assert "gunicorn -c gunicorn.conf.py wsgi:app" in api
    assert re.search(r"INFERENCE_BACKEND=none", api)  # this image never runs the models


def test_worker_image_runs_the_models_and_the_judgement_worker():
    worker = stages()["inference-worker"]

    assert "pip install -r requirements.txt" in worker
    assert re.search(r"INFERENCE_BACKEND=onnx", worker)
    assert 'CMD ["flask", "judge-worker"]' in worker
    assert "gunicorn" not in worker  # it serves no HTTP


def test_no_pytorch_anywhere_in_the_dockerfile():
    code = "\n".join(line for line in DOCKERFILE.splitlines() if not line.lstrip().startswith("#"))
    for forbidden in ("torch", "yolov5", "ultralytics", "download.pytorch.org", "--from=yolov5", "ai-deps"):
        assert forbidden not in code.lower(), forbidden


def test_the_compose_file_builds_the_two_targets_and_gives_the_api_no_model():
    assert re.search(r"target:\s*api\b", COMPOSE) and re.search(r"target:\s*inference-worker\b", COMPOSE)
    # the Worker always runs ONNX Runtime; PyTorch, WORKER_INFERENCE_BACKEND and the yolov5 build context are gone
    assert "INFERENCE_BACKEND: none" in COMPOSE and "INFERENCE_BACKEND: onnx" in COMPOSE
    assert "WORKER_INFERENCE_BACKEND" not in COMPOSE and "yolov5" not in COMPOSE.lower() and "inference-worker-onnx" not in COMPOSE
    assert "flask judge-worker" in COMPOSE and "flask outbox-relay" in COMPOSE
    assert "prototype" not in COMPOSE and "INFERENCE_URL" not in COMPOSE


def pinned(text, package):
    match = re.search(rf"{re.escape(package)}==([0-9][0-9.]*)", text)
    return match.group(1) if match else None


def test_worker_image_has_no_torch_and_no_yolov5():
    # comments (they explain what is NOT here, and the next stage's heading trails this stage) do not count
    onnx_worker = "\n".join(line for line in stages()["inference-worker"].splitlines() if not line.lstrip().startswith("#"))

    for forbidden in ("torch", "yolov5", "libgl", "ultralytics", "gunicorn"):
        assert forbidden not in onnx_worker.lower(), forbidden
    assert "onnxruntime" in onnx_worker and "opencv-python-headless" in onnx_worker
    assert re.search(r"INFERENCE_BACKEND=onnx", onnx_worker)
    assert 'CMD ["flask", "judge-worker"]' in onnx_worker


def test_onnxruntime_has_one_version_everywhere():
    """The Worker images and benchmarks/onnx (where the models were exported and checked) use the same onnxruntime and numpy."""
    export_requirements = (BACKEND.parent / "benchmarks" / "onnx" / "requirements.txt").read_text(encoding="utf-8")
    versions = {pinned(stage, "onnxruntime") for name, stage in stages().items() if name == "inference-worker"}

    assert versions == {pinned(export_requirements, "onnxruntime")} and None not in versions
    assert pinned(stages()["inference-worker"], "numpy") == pinned(export_requirements, "numpy")
