"""The numpy pre- and post-processing of the ONNX path (app/adapters/onnx_yolo.py) against yolov5 itself.

The ONNX path must judge a photo by the same rules as the PyTorch path, so the code around the network is a copy of
yolov5's AutoShape (letterbox, non-max suppression, scaling back). These tests prove the copy, without involving the
network's numbers: a forward hook on the real AutoShape replaces the network's output with a prediction made here, and
the same prediction goes through onnx_yolo. Everything else (the input tensor, NMS, scaling, the dict that YoloInference
builds from the result) must be identical.

Needs torch and the yolov5 source (../yolov5) and the two checkpoints; skipped when any is missing (CI has none).
This checks correctness only. It measures no time and compares no accuracy.
"""
import pathlib
import sys

import numpy as np
import pytest

from app.adapters import onnx_yolo

torch = pytest.importorskip("torch")
BACKEND = pathlib.Path(__file__).resolve().parent.parent
YOLOV5 = BACKEND.parent / "yolov5"
WINDOW_PT = BACKEND / "models" / "default.pt"
STICKER_PT = BACKEND / "models" / "last.pt"

pytestmark = pytest.mark.skipif(not (YOLOV5 / "hubconf.py").exists(), reason="yolov5 source not found")


@pytest.fixture(scope="module")
def yolov5_general():
    sys.path.insert(0, str(YOLOV5))
    try:
        from utils import general
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"cannot import yolov5 utils: {exc}")
    finally:
        sys.path.remove(str(YOLOV5))
    return general


@pytest.fixture(scope="module")
def autoshape():
    """The real model as the PyTorch path loads it (torch.hub, AutoShape)."""
    if not WINDOW_PT.exists():
        pytest.skip("backend/models/default.pt not found")
    import pathlib as pl

    if sys.platform == "win32":
        pl.PosixPath = pl.WindowsPath  # same workaround as YoloInference
    model = torch.hub.load(str(YOLOV5), "custom", path=str(WINDOW_PT), source="local", verbose=False)
    return model


def anchors(h, w):
    return sum((h // s) * (w // s) * 3 for s in (8, 16, 32))


def random_prediction(rng, h, w, density):
    """Raw network output (1, anchors, 6): x, y, w, h (pixels of the network input), objectness, class score."""
    n = anchors(h, w)
    pred = np.zeros((1, n, 6), dtype=np.float32)
    pred[0, :, 0] = rng.uniform(0, w, n)
    pred[0, :, 1] = rng.uniform(0, h, n)
    pred[0, :, 2] = rng.uniform(4, max(5, w / 3), n)
    pred[0, :, 3] = rng.uniform(4, max(5, h / 3), n)
    pred[0, :, 4] = np.where(rng.random(n) < density, rng.uniform(0.2, 1.0, n), rng.uniform(0, 0.2, n))
    pred[0, :, 5] = rng.uniform(0.3, 1.0, n)
    return pred


def run_both(autoshape, image_bgr, make_prediction, conf):
    """-> (reference x, reference detections, our x, our detections, prediction)."""
    from app.adapters.inference import YoloInference
    import cv2

    seen = {}

    def pre(module, args):
        seen["x"] = args[0].detach().cpu().numpy().copy()

    def post(module, args, output):
        seen["pred"] = make_prediction(seen["x"].shape[2], seen["x"].shape[3])
        return torch.from_numpy(seen["pred"].copy())

    h1 = autoshape.model.register_forward_pre_hook(pre)
    h2 = autoshape.model.register_forward_hook(post)
    autoshape.conf = conf
    try:
        reference = YoloInference._detect(autoshape, image_bgr, 640)
    finally:
        h1.remove()
        h2.remove()

    x, shape0, shape1 = onnx_yolo.preprocess(cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB), 640, 32)
    model = onnx_yolo.OnnxYoloModel.__new__(onnx_yolo.OnnxYoloModel)  # no .onnx file needed: only post-processing
    model.names, model.conf, model.iou, model.max_det = {0: autoshape.names[0]}, conf, onnx_yolo.IOU_THRESHOLD, onnx_yolo.MAX_DET
    ours = model.postprocess(seen["pred"].copy(), shape1, shape0)
    return seen["x"], reference, x, ours, seen["pred"]


# (height, width) of photos and crops, including the odd ones: portrait, tiny crops, a crop only 3 pixels high
# (AutoShape reads an image with fewer than 5 rows as channel-first).
SHAPES = [(480, 640), (640, 480), (720, 1280), (1280, 720), (1080, 1920), (640, 640), (333, 517), (128, 192),
          (37, 41), (200, 9), (9, 200), (5, 5), (4, 200), (3, 200)]


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("conf", [0.25, 0.5])
def test_input_tensor_and_detections_match_yolov5(autoshape, shape, conf):
    rng = np.random.default_rng(abs(hash((shape, conf))) % 2**32)
    image = rng.integers(0, 256, size=(*shape, 3), dtype=np.uint8)

    ref_x, reference, our_x, ours, _ = run_both(autoshape, image, lambda h, w: random_prediction(rng, h, w, 0.02), conf)

    assert ref_x.shape == our_x.shape and ref_x.dtype == our_x.dtype
    assert np.array_equal(ref_x, our_x), "the network input differs from AutoShape's"
    assert ours == reference


def test_a_one_pixel_image_fails_in_both_paths(autoshape):
    """AutoShape cannot handle a 1 x 1 image (it reads it as channel-first and cv2 drops the channel axis). The ONNX path fails the
    same way, and YoloInference turns either failure into InferenceError, so behaviour is unchanged."""
    import cv2

    image = np.zeros((1, 1, 3), dtype=np.uint8)
    with pytest.raises(Exception):
        autoshape(cv2.cvtColor(image, cv2.COLOR_BGR2RGB), size=640)
    with pytest.raises(Exception):
        onnx_yolo.preprocess(image, 640, 32)


@pytest.mark.parametrize("density", [0.0, 0.05, 0.5, 1.0])
def test_many_candidates_give_the_same_detections(autoshape, density):
    """From no candidate to every anchor a candidate (at 640 x 640: 25200 boxes, heavily overlapping)."""
    rng = np.random.default_rng(7)
    image = rng.integers(0, 256, size=(640, 640, 3), dtype=np.uint8)

    _, reference, _, ours, pred = run_both(autoshape, image, lambda h, w: random_prediction(rng, h, w, density), 0.25)

    assert ours == reference
    if density == 0.0:
        assert (pred[0, :, 4] > 0.25).sum() == 0 and ours == []
    if density == 1.0:
        assert (pred[0, :, 4] > 0.25).sum() > 20000  # nearly all of the 25200 anchors were candidates


def test_more_than_max_det_surviving_boxes_are_cut_to_1000(autoshape):
    """4000 small boxes on a grid never overlap, so all survive the NMS and the 1000 best are returned."""
    def grid(h, w):
        n = anchors(h, w)
        pred = np.zeros((1, n, 6), dtype=np.float32)
        side = int(np.ceil(np.sqrt(4000)))
        idx = np.arange(4000)
        pred[0, idx, 0] = (idx % side) * (w / side) + 2
        pred[0, idx, 1] = (idx // side) * (h / side) + 2
        pred[0, idx, 2:4] = 3
        pred[0, idx, 4] = np.linspace(0.99, 0.3, 4000, dtype=np.float32)  # distinct scores: no ties
        pred[0, idx, 5] = 1.0
        return pred

    image = np.zeros((640, 640, 3), dtype=np.uint8)
    _, reference, _, ours, _ = run_both(autoshape, image, grid, 0.25)

    assert len(reference) == onnx_yolo.MAX_DET == len(ours)
    assert ours == reference


def test_nms_function_matches_yolov5_for_more_than_max_nms_candidates(yolov5_general):
    """Above 30000 candidates only the 30000 best enter the NMS (the network itself has at most 25200 anchors)."""
    rng = np.random.default_rng(11)
    n = 45000
    pred = np.zeros((1, n, 6), dtype=np.float32)
    pred[0, :, 0] = rng.uniform(0, 640, n)
    pred[0, :, 1] = rng.uniform(0, 640, n)
    pred[0, :, 2:4] = rng.uniform(2, 60, (n, 2))
    pred[0, :, 4] = rng.permutation(np.linspace(0.26, 1.0, n, dtype=np.float32))  # distinct scores
    pred[0, :, 5] = 1.0

    ref = yolov5_general.non_max_suppression(torch.from_numpy(pred.copy()), 0.25, 0.45, None, False, False, max_det=1000)[0].numpy()
    ours = onnx_yolo.non_max_suppression(pred, 0.25, 0.45, 1000)[0]

    assert ref.shape == ours.shape == (1000, 6) or ref.shape == ours.shape
    assert np.array_equal(ref, ours)
    assert len(ours) <= 1000


def test_nms_keeps_classes_apart_like_yolov5(yolov5_general):
    """Two classes with identical boxes: the class offset keeps both (a class-agnostic NMS would keep one)."""
    pred = np.zeros((1, 4, 7), dtype=np.float32)  # 2 classes
    pred[0, :, :4] = [[100, 100, 50, 50]] * 4
    pred[0, :, 4] = 0.9
    pred[0, 0, 5], pred[0, 1, 6], pred[0, 2, 5], pred[0, 3, 6] = 0.9, 0.8, 0.7, 0.6

    ref = yolov5_general.non_max_suppression(torch.from_numpy(pred.copy()), 0.25, 0.45, None, False, False, max_det=1000)[0].numpy()
    ours = onnx_yolo.non_max_suppression(pred, 0.25, 0.45, 1000)[0]

    assert np.array_equal(ref, ours) and len(ours) == 2
