# Parking Guardian backend images (multi-target). docker-compose.yml builds the worker with the YOLOv5 source
# (../yolov5) passed as a second build context named "yolov5":
#
#   docker build --target api    -t pg-api ...     -> Flask API and Outbox Relay image, NO torch / YOLOv5 / OpenCV
#   docker build --target worker -t pg-worker ...  -> judgement Worker: API dependencies + torch + YOLOv5
#
# api     INFERENCE_BACKEND=none. Runs `gunicorn` (the API) or `flask outbox-relay` (the Relay): same image, other command.
#         It is the LAST stage, so a plain `docker build` produces it.
# worker  `flask judge-worker`: loads the two models in-process and talks to PostgreSQL, S3 and SQS directly.
#
# The model weights (default.pt, last.pt) are never in an image. They are mounted at /models.

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1


# ---------------------------------------------------------------------------------------------------------
# AI dependencies (large and rarely changed, so they come first for layer caching). Used by the worker
# stage only: the API image has none of it.
# ---------------------------------------------------------------------------------------------------------
FROM base AS ai-deps

# Shared libraries OpenCV needs at import time
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# CPU build of PyTorch, same versions as verified locally.
COPY --from=yolov5 requirements.txt /tmp/yolov5-requirements.txt
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install torch==2.14.1 torchvision==0.29.1 --index-url https://download.pytorch.org/whl/cpu \
    && pip install -r /tmp/yolov5-requirements.txt
COPY --from=yolov5 . /opt/yolov5


# ---------------------------------------------------------------------------------------------------------
# worker: the judgement Worker. API dependencies (it uses the same models, services and database) plus torch and
# YOLOv5, so the image is large (about 660 MB compressed). It serves no HTTP.
# ---------------------------------------------------------------------------------------------------------
FROM ai-deps AS worker

COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements.txt

COPY . .

# Run as a normal user. /data/storage is where photos go when STORAGE_BACKEND=local (a volume).
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /data/storage \
    && chown -R app:app /data
USER app

ENV FLASK_APP=wsgi \
    YOLOV5_DIR=/opt/yolov5 \
    WINDOW_MODEL_PATH=/models/default.pt \
    STICKER_MODEL_PATH=/models/last.pt \
    INFERENCE_BACKEND=yolo \
    IMAGE_STORAGE_DIR=/data/storage

# `flask judge-worker` handles SIGTERM itself: it finishes the message in hand, takes no new one and exits 0.
CMD ["flask", "judge-worker"]


# ---------------------------------------------------------------------------------------------------------
# api: no AI packages at all. YoloInference imports torch/cv2/numpy only inside its methods, and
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
