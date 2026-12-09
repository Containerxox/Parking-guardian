"""YOLOv5 .pt 모델 2개(앞유리, 스티커)를 ONNX 로 변환하고 manifest.json 에 조건을 기록한다. (Stage 3a)

    benchmarks/onnx/.venv/Scripts/python benchmarks/onnx/export_models.py

변환 조건(고정): 동적 shape(배치·높이·너비), FP32, opset 17, simplify 끔, 입력 예시 640x640, CPU.
성능·정확도는 측정하지 않는다(Stage 3b).

안전장치
- 원본 .pt 는 읽기만 한다. yolov5 export 는 가중치 파일 옆에 .onnx 를 쓰므로 임시 폴더에 복사한 것을 변환하고,
  변환 전후로 원본의 SHA-256 이 같은지 확인한다.
- 출력 파일이 이미 있으면 덮어쓰지 않고 중단한다(--force 로만 덮어씀).
- YOLOv5 소스는 저장소 루트의 yolov5/ 이고 커밋을 manifest 에 기록한다. 기대 커밋과 다르면 중단한다.
- 빠진 패키지를 자동 설치하지 않도록 YOLOv5_AUTOINSTALL=false 로 실행한다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

os.environ["YOLOv5_AUTOINSTALL"] = "false"  # export.py 의 check_requirements 가 pip install 을 하지 않게 한다

REPO = pathlib.Path(__file__).resolve().parents[2]
YOLOV5 = REPO / "yolov5"
EXPECTED_YOLOV5_COMMIT = "4add2af"  # 운영 Worker 가 쓰는 소스(Compose 가 ./yolov5 를 빌드 컨텍스트로 씀)
MODELS = REPO / "backend" / "models"
DEFAULT_OUT = MODELS / "onnx"
JOBS = [  # (역할, 원본 파일, 출력 파일)
    ("windshield", "default.pt", "default.onnx"),
    ("sticker", "last.pt", "last.onnx"),
]
OPTIONS = {"imgsz": [640, 640], "dynamic": True, "half": False, "simplify": False, "opset": 17,
           "device": "cpu", "include": ["onnx"], "batch_size": 1}


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_commit(path: pathlib.Path) -> str:
    return subprocess.run(["git", "-C", str(path), "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


def tool_versions() -> dict:
    from importlib import metadata

    names = ["torch", "torchvision", "ultralytics", "onnx", "onnxruntime", "numpy", "opencv-python", "protobuf"]
    out = {"python": platform.python_version()}
    for n in names:
        try:
            out[n] = metadata.version(n)
        except metadata.PackageNotFoundError:
            out[n] = None
    return out


def describe_checkpoint(path: pathlib.Path) -> dict:
    import torch

    ck = torch.load(path, map_location="cpu", weights_only=False)
    key = "ema" if ck.get("ema") else "model"  # yolov5 attempt_load 와 같은 선택
    m = ck[key]
    yaml = getattr(m, "yaml", {}) or {}
    return {"weights_key_used_by_export": key, "has_optimizer_state": ck.get("optimizer") is not None,
            "names": {int(k): v for k, v in m.names.items()}, "nc": int(m.nc), "stride": [float(s) for s in m.stride],
            "parameters": int(sum(p.numel() for p in m.parameters())),
            "depth_multiple": yaml.get("depth_multiple"), "width_multiple": yaml.get("width_multiple"),
            "stored_dtype": str(next(m.parameters()).dtype).replace("torch.", "")}


def io_signature(path: pathlib.Path) -> dict:
    import onnx

    model = onnx.load(str(path))
    onnx.checker.check_model(model)

    def dims(t):
        return [d.dim_param or d.dim_value for d in t.type.tensor_type.shape.dim]

    return {"opset": [o.version for o in model.opset_import if o.domain in ("", "ai.onnx")],
            "inputs": [{"name": i.name, "shape": dims(i)} for i in model.graph.input],
            "outputs": [{"name": o.name, "shape": dims(o)} for o in model.graph.output],
            "metadata": {p.key: p.value for p in model.metadata_props}, "nodes": len(model.graph.node)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", type=pathlib.Path, default=DEFAULT_OUT)
    ap.add_argument("--manifest", type=pathlib.Path, default=pathlib.Path(__file__).with_name("manifest.json"))
    ap.add_argument("--force", action="store_true", help="이미 있는 .onnx 를 덮어쓴다 (.pt 원본은 어떤 경우에도 쓰지 않음)")
    args = ap.parse_args()

    commit = git_commit(YOLOV5)
    if commit != EXPECTED_YOLOV5_COMMIT:
        print(f"중단: yolov5 커밋이 {commit} 입니다(기대 {EXPECTED_YOLOV5_COMMIT}).", file=sys.stderr)
        return 2
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for _, src, dst in JOBS:
        if not (MODELS / src).is_file():
            print(f"중단: 원본이 없습니다: {MODELS / src}", file=sys.stderr)
            return 2
        if (args.out_dir / dst).exists() and not args.force:
            print(f"중단: 이미 있습니다(덮어쓰지 않음): {args.out_dir / dst}", file=sys.stderr)
            return 2

    # Windows 에서는 Linux(Colab)에서 저장된 체크포인트의 PosixPath 를 읽지 못한다(운영 코드 YoloInference 와 같은 우회).
    if sys.platform == "win32":
        pathlib.PosixPath = pathlib.WindowsPath
    sys.path.insert(0, str(YOLOV5))
    import export as yolov5_export  # yolov5/export.py

    entries = []
    for role, src, dst in JOBS:
        src_path, out_path = MODELS / src, args.out_dir / dst
        before = sha256(src_path)
        info = describe_checkpoint(src_path)
        with tempfile.TemporaryDirectory(prefix="onnx-export-") as tmp:
            tmp_pt = pathlib.Path(tmp) / src
            shutil.copy2(src_path, tmp_pt)
            print(f"[{role}] 변환 시작: {src} ({src_path.stat().st_size:,} B)")
            yolov5_export.run(weights=tmp_pt, imgsz=tuple(OPTIONS["imgsz"]), batch_size=OPTIONS["batch_size"],
                              device=OPTIONS["device"], include=tuple(OPTIONS["include"]), half=OPTIONS["half"],
                              dynamic=OPTIONS["dynamic"], simplify=OPTIONS["simplify"], opset=OPTIONS["opset"])
            produced = tmp_pt.with_suffix(".onnx")
            if not produced.is_file():
                print(f"실패: {produced} 가 만들어지지 않았습니다.", file=sys.stderr)
                return 1
            shutil.move(str(produced), str(out_path))
        after = sha256(src_path)
        if before != after:
            print(f"치명적: 원본 {src} 의 해시가 변환 중 바뀌었습니다.", file=sys.stderr)
            return 3
        entries.append({"role": role,
                        "source": {"file": f"backend/models/{src}", "bytes": src_path.stat().st_size, "sha256": before,
                                   "sha256_after_export": after, **info},
                        "output": {"file": f"backend/models/onnx/{dst}" if args.out_dir == DEFAULT_OUT else str(out_path),
                                   "bytes": out_path.stat().st_size, "sha256": sha256(out_path), **io_signature(out_path)}})
        print(f"[{role}] 완료: {dst} ({out_path.stat().st_size:,} B)")

    manifest = {"created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "host": {"os": platform.platform(), "machine": platform.machine(), "processor": platform.processor()},
                "yolov5": {"path": "yolov5/ (Git 제외, 저장소 루트)", "commit": commit},
                "tools": tool_versions(), "options": OPTIONS, "models": entries,
                "note": "변환과 정상 실행 확인만 수행. 성능·정확도 비교는 하지 않았다(Stage 3b)."}
    args.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"manifest 저장: {args.manifest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
