"""Inference port and its adapters.

The API only depends on `analyze(image_bytes, filename) -> InferenceResult`.
- YoloInference: the two YOLOv5 models (PyTorch), loaded in-process. Used by the judgement Worker.
- OnnxInference: the same two models exported to ONNX, run with ONNX Runtime (CPU). Same pipeline and verdict rules; needs
  neither torch nor yolov5. Selected with INFERENCE_BACKEND=onnx.
- MockInference: no model needed. Used by tests and when torch is not installed.
- NoInference: for processes that never judge a photo (the API and the Relay). It loads nothing and refuses to analyze.
"""
import logging
import sys
import threading
import time
from dataclasses import dataclass, field

from .. import metrics

log = logging.getLogger(__name__)

NO_VEHICLE = "no_vehicle"
PERMITTED = "permitted"
VIOLATION = "violation"


class InvalidImageError(Exception):
    """The uploaded bytes could not be decoded as an image."""


class InferenceError(Exception):
    """The model could not be loaded or failed while running."""


@dataclass
class InferenceResult:
    has_window: bool
    stickers: list = field(default_factory=list)
    window: dict | None = None
    elapsed_ms: int = 0
    backend: str = "unknown"

    @property
    def verdict(self) -> str:
        if not self.has_window:
            return NO_VEHICLE
        return PERMITTED if self.stickers else VIOLATION


class MockInference:
    """Decides from the file name: contains 'permitted' or 'novehicle', otherwise the default verdict."""

    name = "mock"
    state = "ready"  # nothing to load

    def preload(self, **kwargs) -> dict:
        return {}

    def __init__(self, default_verdict: str = VIOLATION):
        self.default_verdict = default_verdict

    def warm_up(self) -> None:
        """No model to load."""

    def analyze(self, image_bytes: bytes, filename: str = "") -> InferenceResult:
        if not image_bytes:
            raise InvalidImageError("empty image")
        lowered = (filename or "").lower()
        verdict = self.default_verdict
        if "permitted" in lowered:
            verdict = PERMITTED
        elif "novehicle" in lowered:
            verdict = NO_VEHICLE
        elif "violation" in lowered:
            verdict = VIOLATION

        window = {"coords": [0, 0, 100, 100], "confidence": 1.0}
        if verdict == NO_VEHICLE:
            return InferenceResult(has_window=False, backend=self.name)
        stickers = [{"coords": [10, 10, 20, 20], "confidence": 1.0}] if verdict == PERMITTED else []
        return InferenceResult(has_window=True, window=window, stickers=stickers, backend=self.name)


class NoInference:
    """The API and the Relay never run the model (the Worker does), so they have nothing to load.
    INFERENCE_BACKEND=none: ready at once, and analyze() refuses so a mistaken call cannot pass unnoticed."""

    name = "none"
    state = "ready"

    def preload(self, **kwargs) -> dict:
        return {}

    def warm_up(self) -> None:
        """No model to load."""

    def analyze(self, image_bytes: bytes, filename: str = ""):
        raise InferenceError("INFERENCE_BACKEND=none: this process does not judge photos")


class YoloInference:
    """Two-stage detection, same idea as the original capstone process_model.py (git tag legacy-capstone):

    1. Find windshields in the full image, keep only the windshield class, pick the largest box.
    2. Crop that box and look for a disabled-parking sticker inside the crop.
    No windshield -> no vehicle. Sticker found -> permitted. Otherwise -> violation.
    """

    name = "yolo"

    def __init__(self, yolov5_dir, window_model_path, sticker_model_path, window_class_name="car_window",
                 window_conf=0.25, sticker_conf=0.25, image_size=640, load_attempts=3, retry_delay=5.0,
                 torch_threads=0):
        self.yolov5_dir = str(yolov5_dir)
        self.window_model_path = str(window_model_path)
        self.sticker_model_path = str(sticker_model_path)
        # Accept several names ("windshield,car_window") so the windshield model can be swapped
        # for another training run without touching code.
        self.window_class_names = {name.strip() for name in str(window_class_name).split(",") if name.strip()}
        self.window_conf = window_conf
        self.sticker_conf = sticker_conf
        self.image_size = image_size
        # warm_up() tries to load this many times, waiting retry_delay * attempt seconds in between. After the
        # last failure `gave_up` is True and nothing retries in the background any more.
        self.load_attempts = max(1, int(load_attempts))
        self.retry_delay = retry_delay
        self.gave_up = False
        self.torch_threads = int(torch_threads)  # 0 = leave the torch default
        self._lock = threading.Lock()
        self._window_model = None
        self._sticker_model = None
        # cold: not loaded, will load on the first photo (local runs, CLI).
        # loading: warm_up() is loading in the background; /readyz answers 503 so no traffic arrives yet.
        # ready: both models loaded. failed: the last load attempt raised; the next photo retries.
        self.state = "cold"

    def _set_state(self, state: str) -> None:
        self.state = state
        metrics.MODEL_STATE.state(state)

    def preload(self, clock=time.perf_counter, sleep=time.sleep) -> dict:
        """Load the models AND run both of them once, synchronously. For the queue worker, which has no readiness gate (P5).

        warm_up() below loads in the background and returns at once; that suits gunicorn, where /readyz stays 503 until the models
        are in memory. A worker that calls receive() before this returns would pay the load inside its 55-second lease.
        Retries like warm_up (load_attempts, retry_delay * attempt) but in the caller's thread. After the last failure `gave_up` is
        True and InferenceError is raised, so the caller exits without having consumed anything.

        Reports the costs separately because they differ on a fresh Pod (seconds, rounded to milliseconds):
          load_seconds              torch.hub.load of both checkpoints (disk -> memory)
          first_inference_seconds   first forward pass of both models: allocator, kernel and thread-pool start-up
          second_inference_seconds  the same pass again = the steady cost
        """
        if self.state == "cold":
            self._set_state("loading")
        load_seconds, attempts = 0.0, 0
        for attempt in range(1, self.load_attempts + 1):
            attempts = attempt
            started = clock()
            try:
                self._ensure_loaded()
                load_seconds = clock() - started
                break
            except InferenceError:
                if attempt == self.load_attempts:
                    self.gave_up = True
                    log.error("model load failed %d times, giving up", self.load_attempts)
                    raise
                sleep(self.retry_delay * attempt)
                self._set_state("loading")
        passes = []
        for _ in range(2):
            started = clock()
            try:
                self._warm_forward()
            except Exception as exc:   # out of memory, incompatible kernels ...: better to stop now than on a customer photo
                self._set_state("failed")
                log.exception("warm-up inference failed")
                raise InferenceError(f"warm-up inference failed: {exc}") from exc
            passes.append(clock() - started)
        report = {"attempts": attempts, "load_seconds": round(load_seconds, 3),
                  "first_inference_seconds": round(passes[0], 3), "second_inference_seconds": round(passes[1], 3)}
        metrics.MODEL_FIRST_INFERENCE_SECONDS.set(report["first_inference_seconds"])
        return report

    def _warm_forward(self) -> None:
        """One throwaway forward pass of BOTH models on a blank image. The sticker model only runs when a windshield is found, so a pass through
        the window model alone would leave its first-call cost to the first real photo."""
        import numpy as np

        image = np.full((480, 640, 3), 114, dtype=np.uint8)
        with self._lock:
            self._detect(self._window_model, image, self.image_size)
            self._detect(self._sticker_model, image, self.image_size)

    def warm_up(self) -> None:
        """Load the models in a background thread (called once per gunicorn worker, see gunicorn.conf.py).

        Without this a freshly scaled-out Pod is Ready while its first photo still pays the 25-35 s
        model load. With it, /readyz stays 503 until the models are in memory, so the ALB and the
        HPA only see the Pod once it can actually answer in ~1 s.
        """
        if self.state != "cold":
            return
        self._set_state("loading")

        def run():
            for attempt in range(1, self.load_attempts + 1):
                try:
                    self._ensure_loaded()
                    return
                except Exception:  # already logged and recorded as state="failed"; the API keeps serving
                    if attempt == self.load_attempts:
                        break
                    time.sleep(self.retry_delay * attempt)
                    self._set_state("loading")
            self.gave_up = True
            log.error("model load failed %d times, giving up", self.load_attempts)

        threading.Thread(target=run, name="inference-warm-up", daemon=True).start()

    # Models are loaded on first use so the API server starts quickly and works without torch
    # until a device actually uploads an image.
    def _ensure_loaded(self):
        if self._window_model is not None:
            return
        with self._lock:
            if self._window_model is not None:
                return
            try:
                import pathlib

                import torch

                # The checkpoints were saved on Linux (Colab) and contain PosixPath objects,
                # which Windows cannot instantiate. Linux containers do not need this.
                if sys.platform == "win32":
                    pathlib.PosixPath = pathlib.WindowsPath

                self._apply_torch_threads(torch)
                started = time.time()
                window_model = torch.hub.load(self.yolov5_dir, "custom", path=self.window_model_path,
                                              source="local", verbose=False)
                sticker_model = torch.hub.load(self.yolov5_dir, "custom", path=self.sticker_model_path,
                                               source="local", verbose=False)
                window_model.conf = self.window_conf
                sticker_model.conf = self.sticker_conf
                if not self.window_class_names & set(window_model.names.values()):
                    raise InferenceError(
                        f"window model has none of the classes {sorted(self.window_class_names)}: {window_model.names}")
                self._sticker_model = sticker_model
                self._window_model = window_model
                elapsed = time.time() - started
                metrics.MODEL_LOAD_SECONDS.set(elapsed)
                self._set_state("ready")
                log.info("YOLOv5 models loaded in %.1fs", elapsed)
            except InferenceError:
                self._set_state("failed")
                log.exception("model load failed")
                raise
            except Exception as exc:  # missing torch, missing files, incompatible checkpoint ...
                self._set_state("failed")
                log.exception("model load failed")
                raise InferenceError(f"model load failed: {exc}") from exc

    def _apply_torch_threads(self, torch) -> None:
        """Only reaches threads that start afterwards; set OMP_NUM_THREADS in the environment for the rest."""
        if self.torch_threads:
            torch.set_num_threads(self.torch_threads)

    @staticmethod
    def _detect(model, image_bgr, size):
        import cv2

        results = model(cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB), size=size)
        frame = results.pandas().xyxy[0]
        return [
            {
                "name": row["name"],
                "coords": [int(row["xmin"]), int(row["ymin"]), int(row["xmax"]), int(row["ymax"])],
                "confidence": round(float(row["confidence"]), 4),
            }
            for _, row in frame.iterrows()
        ]

    def analyze(self, image_bytes: bytes, filename: str = "") -> InferenceResult:
        """Decode, then run the two models under the lock. Records lock wait, stage times and the outcome."""
        metrics.INFERENCE_IN_FLIGHT.inc()
        try:
            result = self._analyze(image_bytes)
        except InvalidImageError:
            metrics.INFERENCE_REQUESTS.labels("", "invalid_image").inc()
            raise
        except InferenceError:
            metrics.INFERENCE_REQUESTS.labels("", "error").inc()
            raise
        finally:
            metrics.INFERENCE_IN_FLIGHT.dec()
        metrics.INFERENCE_REQUESTS.labels(result.verdict, "ok").inc()
        return result

    def _analyze(self, image_bytes: bytes) -> InferenceResult:
        import cv2
        import numpy as np

        with metrics.INFERENCE_STAGE.labels("decode").time():
            image = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise InvalidImageError("cannot decode image")

        self._ensure_loaded()
        started = time.time()
        try:
            queued = time.perf_counter()
            with self._lock:  # the hub models are not safe for concurrent calls
                metrics.INFERENCE_LOCK_WAIT.observe(time.perf_counter() - queued)
                with metrics.INFERENCE_STAGE.labels("window").time():
                    windows = [d for d in self._detect(self._window_model, image, self.image_size)
                               if d["name"] in self.window_class_names]
                if not windows:
                    return InferenceResult(has_window=False, backend=self.name,
                                           elapsed_ms=int((time.time() - started) * 1000))

                def area(det):
                    x1, y1, x2, y2 = det["coords"]
                    return (x2 - x1) * (y2 - y1)

                largest = max(windows, key=area)
                x1, y1, x2, y2 = largest["coords"]
                crop = image[max(0, y1):y2, max(0, x1):x2]
                stickers = []
                if crop.size:
                    with metrics.INFERENCE_STAGE.labels("sticker").time():
                        detections = self._detect(self._sticker_model, crop, self.image_size)
                    for det in detections:
                        sx1, sy1, sx2, sy2 = det["coords"]
                        # crop-relative -> absolute coordinates in the original image
                        stickers.append({"coords": [x1 + sx1, y1 + sy1, x1 + sx2, y1 + sy2],
                                         "confidence": det["confidence"]})
        except Exception as exc:
            raise InferenceError(f"inference failed: {exc}") from exc

        return InferenceResult(
            has_window=True,
            window={"coords": largest["coords"], "confidence": largest["confidence"]},
            stickers=stickers,
            elapsed_ms=int((time.time() - started) * 1000),
            backend=self.name,
        )


class OnnxInference(YoloInference):
    """The same two-stage pipeline as YoloInference, with the models run by ONNX Runtime instead of PyTorch.

    Everything except the models is inherited unchanged: the lock, the states (cold/loading/ready/failed), preload(),
    warm_up(), the metrics, the largest-windshield rule, the crop and the mapping of sticker boxes back to the photo,
    and the verdict. Only the two places that touch a model are replaced: _ensure_loaded() (load the .onnx files) and
    _detect() (yolov5's pre- and post-processing in numpy, see onnx_yolo.py). It imports neither torch nor yolov5.
    """

    name = "onnx"

    def __init__(self, window_model_path, sticker_model_path, window_class_name="car_window", window_conf=0.25,
                 sticker_conf=0.25, image_size=640, load_attempts=3, retry_delay=5.0, onnx_threads=0):
        super().__init__(yolov5_dir="", window_model_path=window_model_path, sticker_model_path=sticker_model_path,
                         window_class_name=window_class_name, window_conf=window_conf, sticker_conf=sticker_conf,
                         image_size=image_size, load_attempts=load_attempts, retry_delay=retry_delay, torch_threads=0)
        self.onnx_threads = int(onnx_threads)  # 0 = ONNX Runtime's default

    def _ensure_loaded(self):
        if self._window_model is not None:
            return
        with self._lock:
            if self._window_model is not None:
                return
            try:
                from .onnx_yolo import OnnxYoloModel

                started = time.time()
                window_model = OnnxYoloModel(self.window_model_path, self.window_conf, self.onnx_threads)
                sticker_model = OnnxYoloModel(self.sticker_model_path, self.sticker_conf, self.onnx_threads)
                if not self.window_class_names & set(window_model.names.values()):
                    raise InferenceError(
                        f"window model has none of the classes {sorted(self.window_class_names)}: {window_model.names}")
                self._sticker_model = sticker_model
                self._window_model = window_model
                elapsed = time.time() - started
                metrics.MODEL_LOAD_SECONDS.set(elapsed)
                self._set_state("ready")
                log.info("ONNX models loaded in %.1fs", elapsed)
            except InferenceError:
                self._set_state("failed")
                log.exception("model load failed")
                raise
            except Exception as exc:  # missing onnxruntime, missing or broken .onnx file ...
                self._set_state("failed")
                log.exception("model load failed")
                raise InferenceError(f"model load failed: {exc}") from exc

    @staticmethod
    def _detect(model, image_bgr, size):
        return model.detect(image_bgr, size)


BACKENDS = ("yolo", "onnx", "mock", "none")


def build_inference(config) -> object:
    """INFERENCE_BACKEND: yolo (PyTorch, the default when unset), onnx, mock or none. Anything else raises ValueError, so a
    misspelling stops the process at start-up instead of silently running another backend."""
    backend = str(config.get("INFERENCE_BACKEND", "yolo")).strip().lower()
    if backend not in BACKENDS:
        raise ValueError(f"unknown INFERENCE_BACKEND {config.get('INFERENCE_BACKEND')!r}: use one of {', '.join(BACKENDS)}")
    if backend == "mock":
        return MockInference(config.get("MOCK_INFERENCE_VERDICT", VIOLATION))
    if backend == "none":
        return NoInference()
    if backend == "onnx":
        return OnnxInference(
            window_model_path=config["WINDOW_ONNX_PATH"],
            sticker_model_path=config["STICKER_ONNX_PATH"],
            window_class_name=config["WINDOW_CLASS_NAME"],
            window_conf=config["WINDOW_CONF"],
            sticker_conf=config["STICKER_CONF"],
            image_size=config["INFERENCE_IMAGE_SIZE"],
            load_attempts=config.get("MODEL_LOAD_ATTEMPTS", 3),
            retry_delay=config.get("MODEL_LOAD_RETRY_SECONDS", 5.0),
            onnx_threads=config.get("ONNX_NUM_THREADS", 0),
        )
    return YoloInference(
        yolov5_dir=config["YOLOV5_DIR"],
        window_model_path=config["WINDOW_MODEL_PATH"],
        sticker_model_path=config["STICKER_MODEL_PATH"],
        window_class_name=config["WINDOW_CLASS_NAME"],
        window_conf=config["WINDOW_CONF"],
        sticker_conf=config["STICKER_CONF"],
        image_size=config["INFERENCE_IMAGE_SIZE"],
        load_attempts=config.get("MODEL_LOAD_ATTEMPTS", 3),
        retry_delay=config.get("MODEL_LOAD_RETRY_SECONDS", 5.0),
        torch_threads=config.get("TORCH_NUM_THREADS", 0),
    )
