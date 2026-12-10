"""How the Docker build is laid out. Static checks on the files only; the images are built by CI and docker compose.

  inference-worker  API dependencies + torch + YOLOv5 + onnxruntime (`flask judge-worker`; INFERENCE_BACKEND=yolo or onnx).
  inference-worker-onnx  API dependencies + onnxruntime + OpenCV, no torch, no YOLOv5 (INFERENCE_BACKEND=onnx only).
  api     no torch, no YOLOv5, no OpenCV (INFERENCE_BACKEND=none). It is the LAST stage, so a plain `docker build` makes it.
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

    assert {"inference-worker", "inference-worker-onnx", "api"} <= set(found)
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

    assert "torch" in DOCKERFILE and "yolov5" in DOCKERFILE.lower()
    assert "pip install -r requirements.txt" in worker
    assert re.search(r"INFERENCE_BACKEND=yolo", worker)
    assert 'CMD ["flask", "judge-worker"]' in worker
    assert "gunicorn" not in worker  # it serves no HTTP


def test_the_compose_file_builds_the_two_targets_and_gives_the_api_no_model():
    assert re.search(r"target:\s*api\b", COMPOSE) and re.search(r"target:\s*inference-worker\b", COMPOSE)
    # the Worker's backend is chosen with WORKER_INFERENCE_BACKEND and stays yolo (PyTorch) unless it is set
    assert "INFERENCE_BACKEND: none" in COMPOSE and "INFERENCE_BACKEND: ${WORKER_INFERENCE_BACKEND:-yolo}" in COMPOSE
    assert "flask judge-worker" in COMPOSE and "flask outbox-relay" in COMPOSE
    assert "prototype" not in COMPOSE and "INFERENCE_URL" not in COMPOSE


def pinned(text, package):
    match = re.search(rf"{re.escape(package)}==([0-9][0-9.]*)", text)
    return match.group(1) if match else None


def test_onnx_worker_image_has_no_torch_and_no_yolov5():
    # comments (they explain what is NOT here, and the next stage's heading trails this stage) do not count
    onnx_worker = "\n".join(line for line in stages()["inference-worker-onnx"].splitlines() if not line.lstrip().startswith("#"))

    for forbidden in ("torch", "yolov5", "libgl", "ultralytics", "gunicorn"):
        assert forbidden not in onnx_worker.lower(), forbidden
    assert "onnxruntime" in onnx_worker and "opencv-python-headless" in onnx_worker
    assert re.search(r"INFERENCE_BACKEND=onnx", onnx_worker)
    assert 'CMD ["flask", "judge-worker"]' in onnx_worker


def test_onnxruntime_has_one_version_everywhere():
    """The Worker images and benchmarks/onnx (where the models were exported and checked) use the same onnxruntime and numpy."""
    export_requirements = (BACKEND.parent / "benchmarks" / "onnx" / "requirements.txt").read_text(encoding="utf-8")
    versions = {pinned(stage, "onnxruntime") for name, stage in stages().items() if name in ("ai-deps", "inference-worker-onnx")}

    assert versions == {pinned(export_requirements, "onnxruntime")} and None not in versions
    assert pinned(stages()["inference-worker-onnx"], "numpy") == pinned(export_requirements, "numpy")


def test_the_onnx_worker_service_is_off_unless_the_profile_is_chosen():
    assert re.search(r"inference-worker-onnx:\n\s+profiles:\s*\[\"onnx\"\]", COMPOSE)
    assert re.search(r"target:\s*inference-worker-onnx\b", COMPOSE)
