# Parking Guardian backend images (multi-target):
#
#   docker build --target api              -t pg-api ...              -> Flask API and Outbox Relay image: NO onnxruntime / OpenCV / models
#   docker build --target inference-worker -t pg-inference-worker ... -> judgement Worker: API dependencies + onnxruntime + OpenCV (headless)
#
# api     INFERENCE_BACKEND=none. Runs `gunicorn` (the API) or `flask outbox-relay` (the Relay): same image, other command.
#         It is the LAST stage, so a plain `docker build` produces it.
# inference-worker  `flask judge-worker`: loads the two ONNX models in-process (ONNX Runtime) and talks to PostgreSQL, S3 and SQS directly.
#         PyTorch inference was removed in R6-4 (ONNX: analyze -13 %, image 3.5x smaller; see docs). The PyTorch Worker is in git tag pre-r6-4-pytorch.
#
# The model weights (onnx/default.onnx, onnx/last.onnx) are never in an image. They are mounted at /models.

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1


# ---------------------------------------------------------------------------------------------------------
# inference-worker: the judgement Worker that runs the models with ONNX Runtime only. No torch, no torchvision, no YOLOv5 source:
# onnx_yolo.py re-implements yolov5's pre/post-processing with numpy. OpenCV (headless, no GUI libraries) is for the resize and the
# padding. Versions are the ones benchmarks/onnx used to export and check the models.
# ---------------------------------------------------------------------------------------------------------
FROM base AS inference-worker

WORKDIR /app

RUN --mount=type=cache,target=/root/.cache/pip \
    pip install numpy==2.5.2 opencv-python-headless==5.0.0.93 onnxruntime==1.32.0

COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements.txt

COPY . .

RUN useradd --create-home --uid 10001 app \
    && mkdir -p /data/storage \
    && chown -R app:app /data
USER app

ENV FLASK_APP=wsgi \
    WINDOW_ONNX_PATH=/models/onnx/default.onnx \
    STICKER_ONNX_PATH=/models/onnx/last.onnx \
    INFERENCE_BACKEND=onnx \
    IMAGE_STORAGE_DIR=/data/storage

CMD ["flask", "judge-worker"]


# ---------------------------------------------------------------------------------------------------------
# api: no AI packages at all. OnnxInference imports cv2/numpy/onnxruntime only inside its methods, and
# INFERENCE_BACKEND=none never calls it.
# ---------------------------------------------------------------------------------------------------------
FROM base AS api

WORKDIR /app

COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements.txt

COPY . .

# Run as a normal user. /data/storage is where violation photos are written (a volume).
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /data/storage \
    && chown -R app:app /data
USER app

ENV FLASK_APP=wsgi \
    INFERENCE_BACKEND=none \
    IMAGE_STORAGE_DIR=/data/storage

EXPOSE 5000

# 1. Apply database migrations and optionally create demo data -- unless MIGRATE_ON_START=0.
#    On Kubernetes a pre-sync Job runs these once per deploy, because two replicas (HPA) running
#    `flask db upgrade` at the same time would race on the alembic_version table. docker-compose keeps
#    the default (1): one container, migrate on start.
# 2. Start gunicorn. `exec` makes gunicorn PID 1 so it receives SIGTERM and shuts down gracefully.
CMD if [ "${MIGRATE_ON_START:-1}" = "1" ]; then         flask db upgrade         && if [ "$SEED_DEMO_DATA" = "1" ]; then flask seed; fi;     fi     && exec gunicorn -c gunicorn.conf.py wsgi:app         --bind 0.0.0.0:5000         --workers "${WEB_CONCURRENCY:-1}"         --threads "${GUNICORN_THREADS:-4}"         --timeout "${GUNICORN_TIMEOUT:-120}"         --access-logfile -
