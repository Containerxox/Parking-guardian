"""The ONNX path with the real exported models and ONNX Runtime (CPUExecutionProvider).

Skipped when onnxruntime, the .onnx files (benchmarks/onnx, backend/models/onnx) or, for the photo tests, the sample photos
(backend/uploads, not in Git) are missing. Checks that the path RUNS and gives the verdicts the PyTorch path gives on the
sample photos; it measures no time and says nothing about accuracy (four photos prove nothing about that).
"""
import json
import pathlib
import subprocess
import sys
import textwrap

import numpy as np
import pytest

from app.adapters import onnx_yolo
from app.adapters.inference import InferenceError, OnnxInference, YoloInference

ort = pytest.importorskip("onnxruntime")
BACKEND = pathlib.Path(__file__).resolve().parent.parent
WINDOW_ONNX = BACKEND / "models" / "onnx" / "default.onnx"
STICKER_ONNX = BACKEND / "models" / "onnx" / "last.onnx"
SAMPLES = BACKEND / "uploads"
# What the PyTorch path answered for these photos when this test was written (2026-12-09).
EXPECTED = {"sample_b.jpg": "violation", "sample_d.jpg": "violation", "sample_e.jpg": "permitted", "sample_f.jpg": "no_vehicle"}

needs_models = pytest.mark.skipif(not (WINDOW_ONNX.exists() and STICKER_ONNX.exists()), reason="backend/models/onnx/*.onnx not found")
needs_samples = pytest.mark.skipif(not all((SAMPLES / n).exists() for n in EXPECTED), reason="backend/uploads/sample_*.jpg not found")


def make(**kwargs):
    return OnnxInference(str(WINDOW_ONNX), str(STICKER_ONNX), window_class_name="windshield,car_window",
                                   window_conf=0.25, sticker_conf=0.5, **kwargs)


@pytest.fixture(scope="module")
def adapter():
    model = make()
    model.preload()
    return model


@needs_models
def test_preload_loads_both_models_on_the_cpu_provider(adapter):
    assert adapter.state == "ready" and adapter.name == "onnx"
    for model in (adapter._window_model, adapter._sticker_model):
        assert model.session.get_providers() == ["CPUExecutionProvider"]
        assert model.stride == 32
    assert adapter._window_model.names == {0: "windshield"} and adapter._sticker_model.names == {0: "Sticker"}


@needs_models
@needs_samples
@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_the_sample_photos_get_the_verdicts_the_pytorch_path_gave(adapter, name):
    result = adapter.analyze((SAMPLES / name).read_bytes(), name)

    assert result.verdict == EXPECTED[name] and result.backend == "onnx"
    assert result.has_window == (EXPECTED[name] != "no_vehicle")
    assert bool(result.stickers) == (EXPECTED[name] == "permitted")


@needs_models
@needs_samples
def test_same_boxes_as_pytorch_when_torch_is_available(adapter):
    pytest.importorskip("torch")
    yolov5 = BACKEND.parent / "yolov5"
    if not (yolov5 / "hubconf.py").exists() or not (BACKEND / "models" / "default.pt").exists():
        pytest.skip("yolov5 source or .pt checkpoints not found")
    torch_adapter = YoloInference(str(yolov5), str(BACKEND / "models" / "default.pt"), str(BACKEND / "models" / "last.pt"),
                                            window_class_name="windshield,car_window", window_conf=0.25, sticker_conf=0.5)
    for name in sorted(EXPECTED):
        data = (SAMPLES / name).read_bytes()
        a, b = torch_adapter.analyze(data, name), adapter.analyze(data, name)
        assert (a.verdict, a.window, a.stickers) == (b.verdict, b.window, b.stickers), name


@needs_models
@pytest.mark.parametrize("shape", [(640, 640), (480, 640), (640, 384), (128, 192), (37, 41), (9, 200), (5, 5)])
def test_square_and_rectangular_inputs_run(adapter, shape):
    """Squares, landscape, portrait and tiny crops: the network accepts the sizes the letterbox produces."""
    rng = np.random.default_rng(1)
    image = rng.integers(0, 256, size=(*shape, 3), dtype=np.uint8)

    detections = adapter._detect(adapter._window_model, image, 640)

    assert isinstance(detections, list)
    for d in detections:
        assert set(d) == {"name", "coords", "confidence"} and len(d["coords"]) == 4


@needs_models
def test_a_one_pixel_crop_raises_inference_error_like_the_pytorch_path(adapter):
    import cv2

    ok, jpeg = cv2.imencode(".jpg", np.zeros((1, 1, 3), dtype=np.uint8))
    with pytest.raises(InferenceError):
        adapter.analyze(jpeg.tobytes(), "x.jpg")


@needs_models
@needs_samples
def test_raw_network_output_is_close_to_pytorchs(adapter):
    """Conversion sanity, not a benchmark: the exported network gives (almost) the numbers the checkpoint gives."""
    torch = pytest.importorskip("torch")
    yolov5 = BACKEND.parent / "yolov5"
    if not (yolov5 / "hubconf.py").exists() or not (BACKEND / "models" / "default.pt").exists():
        pytest.skip("yolov5 source or .pt checkpoints not found")
    import cv2

    if sys.platform == "win32":
        pathlib.PosixPath = pathlib.WindowsPath
    reference = torch.hub.load(str(yolov5), "custom", path=str(BACKEND / "models" / "default.pt"), source="local", verbose=False)
    image = cv2.cvtColor(cv2.imread(str(SAMPLES / "sample_b.jpg")), cv2.COLOR_BGR2RGB)
    x, _, _ = onnx_yolo.preprocess(image, 640, 32)

    ours = adapter._window_model.predict(x)
    with torch.no_grad():
        theirs = reference.model(torch.from_numpy(x))
    theirs = (theirs[0] if isinstance(theirs, (list, tuple)) else theirs).numpy()

    assert ours.shape == theirs.shape
    assert np.abs(ours[..., 4] - theirs[..., 4]).max() < 1e-4   # objectness
    assert np.abs(ours - theirs).max() < 5e-3                    # box coordinates are in pixels (up to ~640)


@needs_models
@needs_samples
def test_it_runs_without_torch_yolov5_pandas_or_ultralytics():
    """A separate Python process in which importing those packages is an error: the ONNX path must not need them."""
    script = textwrap.dedent(f"""
        import importlib.abc, json, sys

        class Block(importlib.abc.MetaPathFinder):
            BLOCKED = ("torch", "torchvision", "ultralytics", "yolov5", "pandas", "seaborn")
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in self.BLOCKED:
                    raise ImportError("blocked: " + name)

        sys.meta_path.insert(0, Block())
        sys.path.insert(0, {str(BACKEND)!r})
        from app.adapters.inference import OnnxInference
        model = OnnxInference({str(WINDOW_ONNX)!r}, {str(STICKER_ONNX)!r}, window_class_name="windshield,car_window",
                              window_conf=0.25, sticker_conf=0.5)
        model.preload()
        out = {{n: model.analyze(open({str(SAMPLES)!r} + "/" + n, "rb").read(), n).verdict for n in {sorted(EXPECTED)!r}}}
        loaded = sorted(m for m in sys.modules if m.split(".")[0] in Block.BLOCKED)
        print(json.dumps({{"verdicts": out, "blocked_modules_loaded": loaded}}))
    """)
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=300)

    assert done.returncode == 0, done.stderr[-2000:]
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["verdicts"] == EXPECTED
    assert result["blocked_modules_loaded"] == []
