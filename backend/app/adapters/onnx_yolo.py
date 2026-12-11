"""YOLOv5 ONNX model on ONNX Runtime (CPU), with the same pre- and post-processing as the PyTorch path.

The PyTorch path loads a model with `torch.hub.load(..., 'custom')`, which wraps it in yolov5's `AutoShape`
(yolov5 commit 4add2af, models/common.py). `AutoShape` does the pre-processing, calls the network and then does
non-max suppression and the scaling back to the photo's coordinates. The exported .onnx contains only the network
(its output is the raw `(batch, anchors, 6)` prediction: x, y, w, h, objectness, one class score), so everything
around it is re-implemented here with numpy, line by line from yolov5, and tested against yolov5 itself
(tests/test_onnx_equivalence.py).

This module imports neither torch nor yolov5 nor torchvision. `onnxruntime` and `cv2` are imported when a model is
loaded or an image is processed, so the API and the Relay (which never judge a photo) need none of them.

What is copied, and where it comes from (yolov5 4add2af):
  preprocess     AutoShape.forward: gain = size / max(h, w); each side int()-truncated, then rounded UP to a
                 multiple of the stride; `letterbox(im, shape, auto=False)` (aspect ratio kept, grey 114 padding);
                 BHWC -> BCHW; uint8 -> float32 / 255. Including AutoShape's quirk: an image whose first dimension is
                 below 5 is taken to be channel-first and transposed (a crop only 1-4 pixels high is read that way).
  postprocess    utils.general.non_max_suppression with AutoShape's settings: iou 0.45, multi_label False,
                 agnostic False, classes None, max_det 1000 (the confidence threshold is the model's).
  scale          utils.general.scale_boxes (no rounding of the padding) followed by clip_boxes.

Known differences, on purpose or by necessity:
  * NMS time limit. yolov5 stops after an image when the NMS of the batch took longer than 0.5 + 0.05 * batch
    seconds. The check runs AFTER the image has been fully processed and the loop ends after the only image of a
    batch of one anyway, so with batch size 1 (the Worker's case) it can never change a result. It is therefore not
    reproduced. With a batch larger than 1, yolov5 could return empty results for the later images on a slow
    machine; this module never does.
  * max_nms (30000). Kept: only the 30000 best candidates enter the NMS. The network has at most 25200 anchors at
    640 x 640, so the limit cannot be reached with this size; it is implemented for completeness and tested.
  * Early stop at max_det. torchvision's NMS returns every kept box and yolov5 then cuts the list to max_det. The
    greedy NMS visits boxes in score order, so the first max_det kept boxes are the same either way; this module
    stops there instead of computing the rest (identical result, less work when thousands of boxes survive).
  * Ties. yolov5 sorts candidates with torch's argsort (not stable); this module uses a stable sort. Boxes with
    exactly equal confidence may be visited in a different order. That can only change which of two equally scored,
    overlapping boxes is kept.
  * The two runtimes' convolutions differ in the last bits of a float, so a box whose confidence sits right on a
    threshold (0.25 / 0.5) can fall on the other side. This is not a bug of this module; how often it happens is
    for the PyTorch-vs-ONNX evaluation on the real environment (Stage 3c), not measured here.
"""
from __future__ import annotations

import ast
import math

import numpy as np

IOU_THRESHOLD = 0.45  # AutoShape.iou
MAX_DET = 1000        # AutoShape.max_det
MAX_NMS = 30000       # non_max_suppression: boxes going into the NMS
MAX_WH = 7680         # non_max_suppression: class offset that keeps different classes apart
PAD_COLOR = (114, 114, 114)


def make_divisible(x: float, divisor: int) -> int:
    """ultralytics.utils.ops.make_divisible: the smallest multiple of divisor that is >= x."""
    return math.ceil(x / divisor) * divisor


def letterbox(im: np.ndarray, new_shape, color=PAD_COLOR):
    """yolov5 utils.augmentations.letterbox with auto=False, scaleFill=False, scaleup=True.

    Resizes keeping the aspect ratio, then pads with `color` to `new_shape` (height, width).
    """
    import cv2

    shape = im.shape[:2]  # current shape [height, width]
    r = min(new_shape[0] / shape[0], new_shape[1] / shape[1])
    new_unpad = round(shape[1] * r), round(shape[0] * r)
    dw, dh = new_shape[1] - new_unpad[0], new_shape[0] - new_unpad[1]
    dw /= 2
    dh /= 2
    if shape[::-1] != new_unpad:
        im = cv2.resize(im, new_unpad, interpolation=cv2.INTER_LINEAR)
    top, bottom = round(dh - 0.1), round(dh + 0.1)
    left, right = round(dw - 0.1), round(dw + 0.1)
    return cv2.copyMakeBorder(im, top, bottom, left, right, cv2.BORDER_CONSTANT, value=color)


def preprocess(image_rgb: np.ndarray, size: int, stride: int):
    """AutoShape.forward for ONE ndarray image (RGB, uint8, HxWx3).

    Returns (x, shape0, shape1): the float32 network input (1, 3, H, W) in 0..1, the photo's (height, width) and the
    (height, width) the network sees.
    """
    im = image_rgb
    if im.shape[0] < 5:  # AutoShape: "image in CHW"
        im = im.transpose((1, 2, 0))
    im = im[..., :3]
    shape0 = im.shape[:2]
    g = size / max(shape0)
    shape1 = [make_divisible(int(y * g), stride) for y in shape0]
    padded = letterbox(np.ascontiguousarray(im), shape1)
    x = np.ascontiguousarray(padded[None].transpose((0, 3, 1, 2)))  # BHWC -> BCHW
    return x.astype(np.float32) / np.float32(255), shape0, tuple(shape1)


def _xywh2xyxy(x: np.ndarray) -> np.ndarray:
    y = np.empty_like(x)
    xy = x[..., :2]
    wh = x[..., 2:] / 2
    y[..., :2] = xy - wh
    y[..., 2:] = xy + wh
    return y


def nms_indices(boxes: np.ndarray, iou_thres: float, max_keep: int) -> np.ndarray:
    """Greedy NMS over boxes that are ALREADY sorted by score (best first): torchvision.ops.nms's rule.

    A box is dropped when its IoU with a kept, better box is greater than `iou_thres`. IoU is computed in float32 as
    torchvision does (width and height clamped at 0, no +1). Stops once `max_keep` boxes are kept (see module
    docstring). Returns the kept indices in score order.
    """
    n = len(boxes)
    if n == 0:
        return np.empty(0, dtype=np.int64)
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = (x2 - x1) * (y2 - y1)
    suppressed = np.zeros(n, dtype=bool)
    keep = []
    with np.errstate(divide="ignore", invalid="ignore"):
        for i in range(n):
            if suppressed[i]:
                continue
            keep.append(i)
            if len(keep) >= max_keep:
                break
            rest = slice(i + 1, n)
            w = np.maximum(np.float32(0), np.minimum(x2[i], x2[rest]) - np.maximum(x1[i], x1[rest]))
            h = np.maximum(np.float32(0), np.minimum(y2[i], y2[rest]) - np.maximum(y1[i], y1[rest]))
            inter = w * h
            # torchvision compares the float32 IoU with the threshold as a double; np.float64 keeps that comparison exact
            suppressed[rest] |= (inter / (areas[i] + areas[rest] - inter)) > np.float64(iou_thres)
    return np.asarray(keep, dtype=np.int64)


def non_max_suppression(prediction: np.ndarray, conf_thres: float, iou_thres: float = IOU_THRESHOLD,
                        max_det: int = MAX_DET) -> list[np.ndarray]:
    """yolov5 utils.general.non_max_suppression with multi_label=False, agnostic=False, classes=None.

    prediction: float32 (batch, anchors, 5 + classes). Returns one (n, 6) float32 array [x1, y1, x2, y2, conf, class]
    per image, best first. Works on a copy; the input is not modified.
    """
    assert 0 <= conf_thres <= 1, f"Invalid Confidence threshold {conf_thres}, valid values are between 0.0 and 1.0"
    assert 0 <= iou_thres <= 1, f"Invalid IoU {iou_thres}, valid values are between 0.0 and 1.0"
    output = []
    for image_prediction in prediction:
        x = image_prediction[image_prediction[..., 4] > conf_thres]  # candidates (boolean indexing copies)
        if not x.shape[0]:
            output.append(np.zeros((0, 6), dtype=np.float32))
            continue
        x[:, 5:] *= x[:, 4:5]  # conf = objectness * class score
        box = _xywh2xyxy(x[:, :4])
        scores = x[:, 5:].max(1, keepdims=True)
        classes = x[:, 5:].argmax(1)[:, None].astype(np.float32)
        x = np.concatenate((box, scores, classes), 1)[scores.reshape(-1) > conf_thres]
        if not x.shape[0]:
            output.append(np.zeros((0, 6), dtype=np.float32))
            continue
        x = x[np.argsort(-x[:, 4], kind="stable")[:MAX_NMS]]
        offset = x[:, 5:6] * np.float32(MAX_WH)  # classes never overlap each other
        keep = nms_indices(x[:, :4] + offset, iou_thres, max_det)
        output.append(x[keep])
    return output


def scale_boxes(shape1, boxes: np.ndarray, shape0) -> np.ndarray:
    """yolov5 utils.general.scale_boxes + clip_boxes: from the network's input back to the photo (in place)."""
    gain = min(shape1[0] / shape0[0], shape1[1] / shape0[1])
    pad = (shape1[1] - shape0[1] * gain) / 2, (shape1[0] - shape0[0] * gain) / 2
    boxes[..., [0, 2]] -= pad[0]
    boxes[..., [1, 3]] -= pad[1]
    boxes[..., :4] /= gain
    h, w = shape0[:2]
    boxes[..., [0, 2]] = boxes[..., [0, 2]].clip(0, w)
    boxes[..., [1, 3]] = boxes[..., [1, 3]].clip(0, h)
    return boxes


def parse_metadata(meta: dict) -> tuple[dict, int]:
    """Class names and stride from the .onnx metadata that yolov5's export writes ("names" is a dict literal)."""
    names = ast.literal_eval(meta["names"])  # literal_eval: the file is data, never code
    if isinstance(names, (list, tuple)):
        names = dict(enumerate(names))
    return {int(k): str(v) for k, v in names.items()}, int(meta["stride"])


class OnnxYoloModel:
    """One exported YOLOv5 detection model on ONNX Runtime's CPUExecutionProvider.

    `detect(image_bgr, size)` returns the same list of dicts as the removed PyTorch path's YoloInference._detect (git tag pre-r6-4-pytorch) did:
    {"name", "coords": [x1, y1, x2, y2] (int, truncated), "confidence": round(.., 4)}.
    Not thread-safe by itself; OnnxInference calls it under their lock.
    """

    def __init__(self, path, conf: float, num_threads: int = 0, iou: float = IOU_THRESHOLD, max_det: int = MAX_DET):
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.log_severity_level = 3  # errors only
        if num_threads:
            options.intra_op_num_threads = int(num_threads)  # 0 = onnxruntime's own default
        options.inter_op_num_threads = 1
        self.path = str(path)
        self.session = ort.InferenceSession(self.path, sess_options=options, providers=["CPUExecutionProvider"])
        self.names, self.stride = parse_metadata(self.session.get_modelmeta().custom_metadata_map)
        self.input_name = self.session.get_inputs()[0].name
        self.conf, self.iou, self.max_det = conf, iou, max_det

    def predict(self, x: np.ndarray) -> np.ndarray:
        """The network alone: (batch, 3, H, W) float32 -> raw (batch, anchors, 6)."""
        return self.session.run(None, {self.input_name: x})[0]

    def postprocess(self, prediction: np.ndarray, shape1, shape0) -> list[dict]:
        det = non_max_suppression(prediction, self.conf, self.iou, self.max_det)[0]
        scale_boxes(shape1, det[:, :4], shape0)
        return [{"name": self.names[int(row[5])],
                 "coords": [int(row[0]), int(row[1]), int(row[2]), int(row[3])],
                 "confidence": round(float(row[4]), 4)} for row in det]

    def detect(self, image_bgr: np.ndarray, size: int) -> list[dict]:
        import cv2

        x, shape0, shape1 = preprocess(cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB), size, self.stride)
        return self.postprocess(self.predict(x), shape1, shape0)
