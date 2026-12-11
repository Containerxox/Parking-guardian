"""How the models are started (INFERENCE_BACKEND) and how many ONNX Runtime threads they use.

What is pinned here:
  * the API starts without loading any model (INFERENCE_BACKEND=none, and the gunicorn hook never warms one up);
  * ONNX Runtime threads: 0 leaves its default, a positive value reaches the model; the removed PyTorch value "yolo" is an error.

gunicorn itself cannot run on Windows (it imports `grp`), so the config file is loaded as a plain Python module and its
hook is called with a stand-in for gunicorn's worker object.
"""
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

from app import create_app
from app.adapters.inference import NoInference, OnnxInference, build_inference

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
    onnx = build_inference({"INFERENCE_BACKEND": "onnx", "WINDOW_ONNX_PATH": "w.onnx", "STICKER_ONNX_PATH": "s.onnx",
                            "WINDOW_CLASS_NAME": "car_window", "WINDOW_CONF": 0.25, "STICKER_CONF": 0.5,
                            "INFERENCE_IMAGE_SIZE": 640, "ONNX_NUM_THREADS": 2})
    assert isinstance(onnx, OnnxInference)
    assert onnx.state == "cold"          # nothing is loaded just by building it
    assert onnx.onnx_threads == 2        # the Worker's thread setting reaches the model


def test_onnx_is_the_default_and_the_removed_pytorch_value_is_an_error():
    import pytest

    config = {"WINDOW_ONNX_PATH": "w.onnx", "STICKER_ONNX_PATH": "s.onnx", "WINDOW_CLASS_NAME": "car_window",
              "WINDOW_CONF": 0.25, "STICKER_CONF": 0.5, "INFERENCE_IMAGE_SIZE": 640}
    assert isinstance(build_inference(config), OnnxInference)  # INFERENCE_BACKEND unset
    with pytest.raises(ValueError, match="removed in R6-4"):
        build_inference({**config, "INFERENCE_BACKEND": "yolo"})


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


# --- ONNX Runtime threads --------------------------------------------------------

def test_config_defaults():
    from app.config import Config

    assert Config.ONNX_NUM_THREADS == 0  # 0 = ONNX Runtime's own default
    assert Config.INFERENCE_BACKEND == "onnx"
    assert not hasattr(Config, "TORCH_NUM_THREADS") and not hasattr(Config, "YOLOV5_DIR")
