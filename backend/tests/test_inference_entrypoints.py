"""How the models are started (INFERENCE_BACKEND) and how many torch threads they use.

What is pinned here:
  * the API starts without loading any model (INFERENCE_BACKEND=none, and the gunicorn hook never warms one up);
  * torch threads: 0 leaves torch's own default, a positive value is applied.

gunicorn itself cannot run on Windows (it imports `grp`), so the config file is loaded as a plain Python module and its
hook is called with a stand-in for gunicorn's worker object.
"""
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

from app import create_app
from app.adapters.inference import NoInference, YoloInference, build_inference

BACKEND = Path(__file__).resolve().parent.parent


def load_module(filename, name):
    """Import a file such as gunicorn.conf.py (the dot in its name rules out a normal import)."""
    spec = importlib.util.spec_from_file_location(name, BACKEND / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules.pop(name, None)
    spec.loader.exec_module(module)
    return module


class Recorder:
    state = "cold"
    name = "recorder"

    def __init__(self):
        self.warm_ups = 0

    def warm_up(self):
        self.warm_ups += 1


def fake_worker(app, workers=1, threads=4):
    return SimpleNamespace(app=SimpleNamespace(wsgi=lambda: app), cfg=SimpleNamespace(workers=workers, threads=threads))


# --- which adapter INFERENCE_BACKEND builds -------------------------------------

def test_the_backend_setting_picks_the_adapter():
    from app.adapters.inference import MockInference

    assert isinstance(build_inference({"INFERENCE_BACKEND": "mock", "MOCK_INFERENCE_VERDICT": "violation"}),
                      MockInference)
    yolo = build_inference({"INFERENCE_BACKEND": "yolo", "YOLOV5_DIR": "yolov5", "WINDOW_MODEL_PATH": "w.pt",
                            "STICKER_MODEL_PATH": "s.pt", "WINDOW_CLASS_NAME": "car_window", "WINDOW_CONF": 0.25,
                            "STICKER_CONF": 0.5, "INFERENCE_IMAGE_SIZE": 640, "TORCH_NUM_THREADS": 2})
    assert isinstance(yolo, YoloInference)
    assert yolo.state == "cold"          # nothing is loaded just by building it
    assert yolo.torch_threads == 2       # the Worker's thread setting reaches the model


# --- the API never loads a model ------------------------------------------------

def test_the_none_backend_builds_a_model_free_adapter():
    adapter = build_inference({"INFERENCE_BACKEND": "none"})

    assert isinstance(adapter, NoInference) and adapter.state == "ready"


def test_the_gunicorn_hook_starts_metrics_and_never_warms_up_a_model():
    conf = load_module("gunicorn.conf.py", "gunicorn_api_conf")
    app = create_app({"TESTING": True, "INFERENCE_BACKEND": "none", "METRICS_PORT": 0})
    app.extensions["pg_inference"] = Recorder()

    conf.post_worker_init(fake_worker(app))

    assert app.extensions["pg_inference"].warm_ups == 0


# --- torch threads ------------------------------------------------------------

class FakeTorch:
    def __init__(self):
        self.calls = []

    def set_num_threads(self, n):
        self.calls.append(n)


def test_torch_threads_are_applied_when_set():
    model = YoloInference("yolov5", "w.pt", "s.pt", torch_threads=1)
    torch = FakeTorch()

    model._apply_torch_threads(torch)

    assert torch.calls == [1]


def test_torch_threads_are_left_alone_by_default():
    model = YoloInference("yolov5", "w.pt", "s.pt")
    torch = FakeTorch()

    model._apply_torch_threads(torch)

    assert torch.calls == []


def test_config_default_leaves_torch_untouched():
    from app.config import Config

    assert Config.TORCH_NUM_THREADS == 0  # 0 = do not touch torch's default
