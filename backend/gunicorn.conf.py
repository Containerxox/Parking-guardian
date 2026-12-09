"""gunicorn settings for the container (Dockerfile: `gunicorn -c gunicorn.conf.py wsgi:app`).

Bind, workers, threads and timeout stay on the command line / environment so docker-compose and the
Kubernetes manifests keep working unchanged. This file only adds the worker hook.
"""


def post_worker_init(worker):
    """Runs in each worker right after it imported the app. Starts the Prometheus endpoint on its own port.
    The API never loads the models (INFERENCE_BACKEND=none); the judgement Worker preloads them itself
    (`flask judge-worker`). The CLI (`flask db upgrade`, `flask seed`) never goes through gunicorn."""
    from app.metrics import start_metrics_server

    app = worker.app.wsgi()
    port = app.config.get("METRICS_PORT", 0)
    if port:
        start_metrics_server(port)  # /metrics on its own port, independent of the request threads
