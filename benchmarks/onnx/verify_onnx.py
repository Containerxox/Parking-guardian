"""변환된 .onnx 가 올바르게 만들어졌고 ONNX Runtime(CPUExecutionProvider)에서 실행되는지만 확인한다. (Stage 3a)

    benchmarks/onnx/.venv/Scripts/python benchmarks/onnx/verify_onnx.py

확인하는 것: onnx checker, 입출력 이름·shape·동적 축, 메타데이터, 원본·변환 파일 해시가 manifest 와 같은지,
정사각형·직사각형·배치 2 입력의 실행(출력 shape, anchors 수, NaN/Inf 없음).
확인하지 않는 것: 속도, 정확도, PyTorch 결과와의 일치(Stage 3b). 시간을 재지 않는다.
결과는 manifest.json 의 "verification" 에 기록하고, 하나라도 어긋나면 종료 코드 1 이다.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import sys

import numpy as np
import onnx
import onnxruntime as ort

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
MANIFEST = HERE / "manifest.json"
STRIDES = (8, 16, 32)
ANCHORS_PER_CELL = 3
# (이름, 배치, 높이, 너비): 높이·너비는 32의 배수. 현재 AutoShape 경로가 만드는 입력도 32의 배수 직사각형이다.
CASES = [("square_640", 1, 640, 640), ("rect_480x640", 1, 480, 640), ("rect_640x384", 1, 640, 384),
         ("small_crop_128x192", 1, 128, 192), ("batch2_320x320", 2, 320, 320)]
SAMPLE = REPO / "backend" / "uploads" / "sample_b.jpg"


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def expected_anchors(h: int, w: int) -> int:
    return sum((h // s) * (w // s) * ANCHORS_PER_CELL for s in STRIDES)


def letterbox_sample(h: int, w: int) -> np.ndarray | None:
    """실제 사진 1장을 AutoShape 와 같은 방식(긴 변 맞춤 + 회색 114 패딩)으로 h×w 입력에 넣는다. 사진이 없으면 None."""
    if not SAMPLE.is_file():
        return None
    import cv2

    img = cv2.imread(str(SAMPLE))
    r = min(h / img.shape[0], w / img.shape[1])
    nh, nw = int(round(img.shape[0] * r)), int(round(img.shape[1] * r))
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((h, w, 3), 114, np.uint8)
    top, left = (h - nh) // 2, (w - nw) // 2
    canvas[top:top + nh, left:left + nw] = resized
    rgb = canvas[:, :, ::-1].transpose(2, 0, 1)  # BGR -> RGB, HWC -> CHW
    return (np.ascontiguousarray(rgb, dtype=np.float32) / 255.0)[None]


def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    failures, report = [], {"onnxruntime": ort.__version__, "onnx": onnx.__version__, "numpy": np.__version__, "models": []}

    def check(ok: bool, msg: str, sink: list) -> None:
        sink.append({"ok": bool(ok), "check": msg})
        print(("  PASS " if ok else "  FAIL ") + msg)
        if not ok:
            failures.append(msg)

    for entry in manifest["models"]:
        role, src, out = entry["role"], entry["source"], entry["output"]
        print(f"[{role}] {out['file']}")
        checks: list = []
        path = REPO / out["file"]
        src_path = REPO / src["file"]
        check(sha256(path) == out["sha256"], "변환 파일 해시가 manifest 와 같음", checks)
        check(sha256(src_path) == src["sha256"], "원본 .pt 해시가 manifest 와 같음(변환이 원본을 바꾸지 않았음)", checks)
        model = onnx.load(str(path))
        onnx.checker.check_model(model)
        check(True, "onnx.checker 통과", checks)
        check(entry["output"]["opset"] == [17], f"opset 17 (실제 {entry['output']['opset']})", checks)
        inp = {i.name: [d.dim_param or d.dim_value for d in i.type.tensor_type.shape.dim] for i in model.graph.input}
        outp = {o.name: [d.dim_param or d.dim_value for d in o.type.tensor_type.shape.dim] for o in model.graph.output}
        check(inp == {"images": ["batch", 3, "height", "width"]}, f"입력 images [batch,3,height,width] 동적 (실제 {inp})", checks)
        # 마지막 축은 그래프에 6으로 고정되지 않고 내부 이름("Concat…_dim_2")으로 남는다. 실제 크기 6은 아래 실행 결과로 확인한다.
        check(list(outp) == ["output0"] and outp["output0"][:2] == ["batch", "anchors"] and len(outp["output0"]) == 3,
              f"출력 output0 [batch,anchors,*] (실제 {outp}, 마지막 축 크기 6은 실행 결과로 확인)", checks)
        meta = {p.key: p.value for p in model.metadata_props}
        check(meta.get("stride") == "32", f"메타데이터 stride=32 (실제 {meta.get('stride')})", checks)
        names = {int(k): v for k, v in eval(meta["names"], {"__builtins__": {}}).items()}  # "{0: 'x'}" 형식 문자열
        check(names == {int(k): v for k, v in src["names"].items()}, f"클래스 이름이 원본과 같음 {names}", checks)

        sess = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        check(sess.get_providers() == ["CPUExecutionProvider"], f"실행 공급자는 CPUExecutionProvider 뿐 (실제 {sess.get_providers()})", checks)
        runs = []
        for name, b, h, w in CASES:
            rng = np.random.default_rng(0)
            x = rng.random((b, 3, h, w), dtype=np.float32)
            y = sess.run(None, {"images": x})[0]
            ok = (y.shape == (b, expected_anchors(h, w), 6) and np.isfinite(y).all() and y.dtype == np.float32)
            check(ok, f"{name}: 입력 {tuple(x.shape)} -> 출력 {tuple(y.shape)} (기대 anchors {expected_anchors(h, w)}), 유한한 값, float32", checks)
            runs.append({"case": name, "input": [b, 3, h, w], "output": list(y.shape), "finite": bool(np.isfinite(y).all())})
        for name, h, w in (("sample_photo_square", 640, 640), ("sample_photo_rect", 480, 640)):
            x = letterbox_sample(h, w)
            if x is None:
                continue
            y = sess.run(None, {"images": x})[0]
            check(y.shape == (1, expected_anchors(h, w), 6) and np.isfinite(y).all(),
                  f"{name}: 실제 사진 letterbox 입력 {tuple(x.shape)} -> 출력 {tuple(y.shape)}, 유한한 값", checks)
            runs.append({"case": name, "input": list(x.shape), "output": list(y.shape), "finite": bool(np.isfinite(y).all())})
        report["models"].append({"role": role, "file": out["file"], "checks": checks, "runs": runs})

    report["passed"] = not failures
    report["scope"] = "정상 실행 확인만. 시간 측정 없음, PyTorch 와의 결과 비교 없음."
    manifest["verification"] = report
    MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("결과:", "모두 통과" if not failures else f"{len(failures)}개 실패")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
