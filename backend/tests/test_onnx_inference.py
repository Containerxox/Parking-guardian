"""OnnxInference without onnxruntime or model files: the pipeline, the verdict rules, loading, and choosing the backend.

OnnxYoloModel is replaced by a fake, so these run anywhere (CI included). The real models and ONNX Runtime are in
test_onnx_real.py, the numpy copy of yolov5's pre/post-processing in test_onnx_equivalence.py.
"""
import numpy as np
import pytest

from app.adapters import onnx_yolo
from app.adapters.inference import (InferenceError, MockInference, NoInference, OnnxInference, YoloInference,
                                    build_inference)
from app.config import Config

PHOTO = np.zeros((1000, 2000, 3), dtype=np.uint8)
JPEG_OK = None  # filled lazily: analyze() takes bytes


def jpeg(shape=(1000, 2000)):
    import cv2

    ok, buf = cv2.imencode(".jpg", np.zeros((*shape, 3), dtype=np.uint8))
    assert ok
    return buf.tobytes()


class FakeModel:
    """Stands in for OnnxYoloModel: detect() answers from a script, and records the images it was given."""

    instances = []
    script = {}      # path -> function(image_bgr) -> list of detections
    names = {}       # path -> class names
    fail = {}        # path -> exception to raise on construction

    def __init__(self, path, conf, num_threads=0, **kwargs):
        if path in FakeModel.fail:
            raise FakeModel.fail[path]
        self.path, self.conf, self.num_threads, self.seen = path, conf, num_threads, []
        self.names = FakeModel.names.get(path, {0: "windshield"})
        FakeModel.instances.append(self)

    def detect(self, image_bgr, size):
        self.seen.append((image_bgr.shape, size))
        return FakeModel.script.get(self.path, lambda image: [])(image_bgr)


@pytest.fixture(autouse=True)
def fake_models(monkeypatch):
    FakeModel.instances, FakeModel.script, FakeModel.names, FakeModel.fail = [], {}, {}, {}
    monkeypatch.setattr(onnx_yolo, "OnnxYoloModel", FakeModel)
    return FakeModel


def make(**kwargs):
    return OnnxInference("window.onnx", "sticker.onnx", window_class_name="windshield,car_window", window_conf=0.25,
                         sticker_conf=0.5, load_attempts=1, retry_delay=0, **kwargs)


def window(box, conf=0.9, name="windshield"):
    return {"name": name, "coords": list(box), "confidence": conf}


def test_it_is_a_yolo_inference_with_its_own_name_and_no_torch_dependency():
    model = make()
    assert isinstance(model, YoloInference) and model.name == "onnx" and model.state == "cold"


def test_no_windshield_means_no_vehicle():
    result = make().analyze(jpeg(), "a.jpg")
    assert result.verdict == "no_vehicle" and not result.has_window and result.backend == "onnx"


def test_a_windshield_without_a_sticker_is_a_violation(fake_models):
    fake_models.script["window.onnx"] = lambda image: [window((100, 200, 500, 400))]
    result = make().analyze(jpeg(), "a.jpg")
    assert result.verdict == "violation" and result.window == {"coords": [100, 200, 500, 400], "confidence": 0.9}
    assert result.stickers == []


def test_a_sticker_inside_the_windshield_is_permitted_and_mapped_back_to_the_photo(fake_models):
    """Boxes of the sticker model are relative to the crop; the result is in the photo's coordinates (x1 + sx1, y1 + sy1)."""
    fake_models.script["window.onnx"] = lambda image: [window((100, 200, 500, 400))]
    fake_models.script["sticker.onnx"] = lambda image: [{"name": "Sticker", "coords": [10, 20, 60, 70], "confidence": 0.8}]
    model = make()

    result = model.analyze(jpeg(), "a.jpg")

    assert result.verdict == "permitted"
    assert result.stickers == [{"coords": [110, 220, 160, 270], "confidence": 0.8}]
    sticker_model = fake_models.instances[1]
    assert sticker_model.seen == [((200, 400, 3), 640)]  # the sticker model saw the crop (height 200, width 400)


def test_the_largest_windshield_is_the_one_that_is_cropped(fake_models):
    fake_models.script["window.onnx"] = lambda image: [window((0, 0, 50, 50), 0.99), window((100, 100, 700, 500), 0.4)]
    result = make().analyze(jpeg(), "a.jpg")
    assert result.window["coords"] == [100, 100, 700, 500]


def test_other_classes_of_the_window_model_are_ignored(fake_models):
    fake_models.script["window.onnx"] = lambda image: [window((100, 200, 500, 400), name="wheel")]
    assert make().analyze(jpeg(), "a.jpg").verdict == "no_vehicle"


def test_an_empty_crop_skips_the_sticker_model(fake_models):
    fake_models.script["window.onnx"] = lambda image: [window((300, 300, 300, 300))]
    result = make().analyze(jpeg(), "a.jpg")
    assert result.verdict == "violation" and fake_models.instances[1].seen == []


def test_an_undecodable_photo_is_an_invalid_image():
    from app.adapters.inference import InvalidImageError

    with pytest.raises(InvalidImageError):
        make().analyze(b"not an image", "a.jpg")


def test_the_thresholds_and_threads_reach_the_models(fake_models):
    model = OnnxInference("window.onnx", "sticker.onnx", window_class_name="windshield", window_conf=0.3, sticker_conf=0.6, onnx_threads=3)
    model.preload()
    window_model, sticker_model = fake_models.instances
    assert (window_model.conf, sticker_model.conf) == (0.3, 0.6)
    assert (window_model.num_threads, sticker_model.num_threads) == (3, 3)


def test_preload_loads_both_models_and_runs_them_once_each_time(fake_models):
    model = make()
    report = model.preload()
    assert model.state == "ready" and report["attempts"] == 1
    assert [m.path for m in fake_models.instances] == ["window.onnx", "sticker.onnx"]
    assert [m.seen for m in fake_models.instances] == [[((480, 640, 3), 640)] * 2] * 2  # two throwaway passes through each model


def test_a_window_model_without_the_windshield_class_fails_to_load(fake_models):
    fake_models.names["window.onnx"] = {0: "tree"}
    model = make()
    with pytest.raises(InferenceError, match="none of the classes"):
        model.preload()
    assert model.state == "failed" and model.gave_up


def test_a_missing_or_broken_model_file_is_an_inference_error_and_is_retried(fake_models):
    fake_models.fail["window.onnx"] = FileNotFoundError("window.onnx")
    model = OnnxInference("window.onnx", "sticker.onnx", load_attempts=3, retry_delay=0)
    with pytest.raises(InferenceError, match="model load failed"):
        model.preload()
    assert model.state == "failed" and model.gave_up


def test_a_transient_load_failure_is_retried(fake_models):
    calls = {"n": 0}
    original = FakeModel.__init__

    def flaky(self, path, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("not there yet")
        original(self, path, *args, **kwargs)

    FakeModel.__init__ = flaky
    try:
        model = OnnxInference("window.onnx", "sticker.onnx", window_class_name="windshield", load_attempts=3, retry_delay=0)
        model.preload()
    finally:
        FakeModel.__init__ = original
    assert model.state == "ready" and not model.gave_up


# --- choosing the backend -------------------------------------------------------------------------------------------

def base_config(**extra):
    config = {"YOLOV5_DIR": "yolov5", "WINDOW_MODEL_PATH": "w.pt", "STICKER_MODEL_PATH": "s.pt", "WINDOW_ONNX_PATH": "w.onnx",
              "STICKER_ONNX_PATH": "s.onnx", "WINDOW_CLASS_NAME": "windshield", "WINDOW_CONF": 0.25, "STICKER_CONF": 0.5,
              "INFERENCE_IMAGE_SIZE": 640}
    config.update(extra)
    return config


def test_build_inference_picks_the_adapter_for_each_backend():
    assert type(build_inference(base_config(INFERENCE_BACKEND="yolo"))) is YoloInference
    assert type(build_inference(base_config(INFERENCE_BACKEND="onnx"))) is OnnxInference
    assert isinstance(build_inference(base_config(INFERENCE_BACKEND="mock")), MockInference)
    assert isinstance(build_inference(base_config(INFERENCE_BACKEND="none")), NoInference)


def test_unset_means_yolo_as_before():
    config = base_config()
    assert "INFERENCE_BACKEND" not in config
    assert type(build_inference(config)) is YoloInference


def test_onnx_gets_its_own_paths_and_the_shared_settings():
    model = build_inference(base_config(INFERENCE_BACKEND="onnx", ONNX_NUM_THREADS=2, WINDOW_CONF=0.3, STICKER_CONF=0.7,
                                        INFERENCE_IMAGE_SIZE=320, WINDOW_CLASS_NAME="car_window"))
    assert (model.window_model_path, model.sticker_model_path) == ("w.onnx", "s.onnx")
    assert (model.window_conf, model.sticker_conf, model.image_size, model.onnx_threads) == (0.3, 0.7, 320, 2)
    assert model.window_class_names == {"car_window"}


@pytest.mark.parametrize("value", ["", "onnxx", "torch", "yolov5", "onnx runtime", "0", "true"])
def test_an_unknown_backend_is_an_error_not_a_silent_yolo(value):
    with pytest.raises(ValueError, match="unknown INFERENCE_BACKEND"):
        build_inference(base_config(INFERENCE_BACKEND=value))


@pytest.mark.parametrize("value", [" onnx ", "ONNX", "Yolo"])
def test_case_and_surrounding_spaces_are_tolerated(value):
    assert build_inference(base_config(INFERENCE_BACKEND=value)).name in {"onnx", "yolo"}


def test_the_app_refuses_to_start_with_an_unknown_backend(monkeypatch):
    from app import create_app

    monkeypatch.setenv("INFERENCE_BACKEND", "tensorrt")
    with pytest.raises(ValueError, match="unknown INFERENCE_BACKEND"):
        create_app({"TESTING": True, "DATABASE_URL": "sqlite://", "INFERENCE_BACKEND": "tensorrt"})


def test_config_defaults_point_at_the_models_folder():
    assert Config.WINDOW_ONNX_PATH.replace("\\", "/").endswith("models/onnx/default.onnx")
    assert Config.STICKER_ONNX_PATH.replace("\\", "/").endswith("models/onnx/last.onnx")
    assert Config.ONNX_NUM_THREADS == 0 and Config.INFERENCE_BACKEND in {"yolo", "onnx", "mock", "none"}
