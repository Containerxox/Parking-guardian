"""PyTorch 와 ONNX 의 판정을 같은 이미지·같은 전처리·같은 임계값(앞유리 0.25, 스티커 0.5, IoU 0.45)으로 비교한다.

    python benchmarks/r6/accuracy_compare.py --images <폴더> [--labels labels.csv] [--augment 6] [--probe-margin 0.05] --out <폴더>

두 가지를 **따로** 보고한다.
  1. 일치도(agreement): PyTorch 와 ONNX 가 같은 판정·같은 박스를 내는가. 정답 라벨이 없어도 계산된다.
  2. 정확도(accuracy): 각 방식의 판정이 **정답 라벨**과 같은가. labels.csv(file,verdict; verdict = violation|permitted|no_vehicle)가 있을 때만 계산한다.
     라벨이 없으면 정확도는 "미평가"로 남기고 0 이나 100 으로 채우지 않는다.
--augment K 는 원본 사진마다 K 개의 변형(좌우 반전, 축소, 밝기, 중앙 자르기, JPEG 재압축)을 만들어 일치도 표본을 늘린다. 변형본은 같은 사진에서
  나온 것이라 독립 표본이 아니다. 일치도의 근거를 보강할 뿐 정확도 근거가 되지 못한다(보고서에 variant 로 표시).
--probe-margin δ 는 임계값을 δ 만큼 낮춰 한 번 더 돌려 "임계값 바로 아래라 판정이 갈릴 수 있는 탐지"를 찾는다(두 방식 중 한쪽만 넘긴 건수).
"""
from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r6lib  # noqa: E402

VERDICTS = ("violation", "permitted", "no_vehicle")


def iou(a, b) -> float | None:
    if not a or not b:
        return None
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    iw, ih = max(0, min(ax2, bx2) - max(ax1, bx1)), max(0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / union if union > 0 else None


def make_variants(data: bytes, k: int) -> list[tuple[str, bytes]]:
    """사진 한 장에서 최대 k 개의 변형(JPEG 바이트)을 만든다. 결정적이다(무작위 없음)."""
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    cands = [
        ("flip", cv2.flip(img, 1)),
        ("scale75", cv2.resize(img, (int(w * 0.75), int(h * 0.75)), interpolation=cv2.INTER_AREA)),
        ("bright+30", cv2.convertScaleAbs(img, alpha=1.0, beta=30)),
        ("dark-30", cv2.convertScaleAbs(img, alpha=1.0, beta=-30)),
        ("center80", img[int(h * 0.1):int(h * 0.9), int(w * 0.1):int(w * 0.9)]),
        ("scale50", cv2.resize(img, (int(w * 0.5), int(h * 0.5)), interpolation=cv2.INTER_AREA)),
    ]
    out = []
    for name, im in cands[:k]:
        ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 92])
        if ok:
            out.append((name, buf.tobytes()))
    return out


def run(inf, data: bytes, name: str) -> dict:
    res = inf.analyze(data, name)
    best = max((s["confidence"] for s in res.stickers), default=None)
    return {"verdict": res.verdict, "window": (res.window or {}).get("coords"), "window_conf": (res.window or {}).get("confidence"),
            "n_stickers": len(res.stickers), "best_sticker_conf": best, "sticker_boxes": [s["coords"] for s in res.stickers]}


def load_labels(path) -> dict:
    labels = {}
    for row in csv.DictReader(open(path, encoding="utf-8")):
        v = row["verdict"].strip()
        if v not in VERDICTS:
            raise SystemExit(f"라벨 값이 잘못됐다: {row}")
        labels[row["file"].strip()] = v
    return labels


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--images", required=True)
    ap.add_argument("--labels")
    ap.add_argument("--augment", type=int, default=0)
    ap.add_argument("--probe-margin", type=float, default=0.0)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    labels = load_labels(args.labels) if args.labels else {}
    items = []  # (표시 이름, 원본 이름, 바이트, variant)
    for p in r6lib.list_images(args.images):
        data = p.read_bytes()
        items.append((p.name, p.name, data, None))
        for vname, vdata in make_variants(data, args.augment):
            items.append((f"{p.stem}#{vname}", p.name, vdata, vname))

    backends = {b: r6lib.build_backend(b, args.threads) for b in ("yolo", "onnx")}
    for inf in backends.values():
        inf.preload()
    rows = []
    for shown, orig, data, variant in items:
        r = {"image": shown, "source": orig, "variant": variant, "label": labels.get(orig) if variant is None else labels.get(orig)}
        for b, inf in backends.items():
            r[b] = run(inf, data, shown)
        y, o = r["yolo"], r["onnx"]
        r["agree"] = y["verdict"] == o["verdict"]
        r["window_iou"] = iou(y["window"], o["window"])
        r["window_conf_abs_diff"] = abs(y["window_conf"] - o["window_conf"]) if y["window_conf"] is not None and o["window_conf"] is not None else None
        r["sticker_count_equal"] = y["n_stickers"] == o["n_stickers"]
        rows.append(r)

    n = len(rows)
    originals = [r for r in rows if r["variant"] is None]
    summary = {
        "images_original": len(originals), "images_total": n,
        "agreement_all": sum(r["agree"] for r in rows) / n if n else None,
        "agreement_original_only": sum(r["agree"] for r in originals) / len(originals) if originals else None,
        "disagreements": [{"image": r["image"], "yolo": r["yolo"]["verdict"], "onnx": r["onnx"]["verdict"]} for r in rows if not r["agree"]],
        "window_iou": r6lib.summarize([r["window_iou"] for r in rows]),
        "window_conf_abs_diff": r6lib.summarize([r["window_conf_abs_diff"] for r in rows]),
        "sticker_count_equal_rate": sum(r["sticker_count_equal"] for r in rows) / n if n else None,
        "accuracy": "미평가(정답 라벨 없음)",
    }
    if labels:
        lab = [r for r in originals if r["label"]]  # 정확도는 독립 표본인 원본 사진만으로 계산한다(변형본 제외)
        summary["accuracy"] = {"labeled_images": len(lab),
                               **{b: {"correct": sum(r[b]["verdict"] == r["label"] for r in lab),
                                      "rate": (sum(r[b]["verdict"] == r["label"] for r in lab) / len(lab)) if lab else None} for b in backends}}
        summary["accuracy"]["note"] = "라벨이 붙은 원본 사진만 계산. 표본 수가 적으면 비율의 오차가 크다(95% 신뢰구간은 별도 계산 필요)."

    probe = None
    if args.probe_margin > 0:
        d = args.probe_margin
        low = {b: r6lib.build_backend(b, args.threads, window_conf=0.25 - d, sticker_conf=0.5 - d) for b in backends}
        for inf in low.values():
            inf.preload()
        probe = {"margin": d, "rows": []}
        for (shown, orig, data, variant), r in zip(items, rows):
            lo = {b: run(inf, data, shown) for b, inf in low.items()}
            probe["rows"].append({"image": shown,
                                  "verdict_default": {"yolo": r["yolo"]["verdict"], "onnx": r["onnx"]["verdict"]},
                                  "verdict_lowered": {b: lo[b]["verdict"] for b in lo},
                                  "flips_yolo": lo["yolo"]["verdict"] != r["yolo"]["verdict"],
                                  "flips_onnx": lo["onnx"]["verdict"] != r["onnx"]["verdict"],
                                  "flip_only_one_backend": (lo["yolo"]["verdict"] != r["yolo"]["verdict"]) != (lo["onnx"]["verdict"] != r["onnx"]["verdict"])})
        probe["summary"] = {"images": len(probe["rows"]), "flip_yolo": sum(x["flips_yolo"] for x in probe["rows"]),
                            "flip_onnx": sum(x["flips_onnx"] for x in probe["rows"]),
                            "flip_only_one_backend": sum(x["flip_only_one_backend"] for x in probe["rows"])}
        summary["probe"] = probe["summary"]

    result = {"conditions": r6lib.conditions({"thresholds": {"window": 0.25, "sticker": 0.5, "iou": 0.45}, "augment": args.augment,
                                              "model_sha256": {p.name: r6lib.sha256(p) for p in sorted((r6lib.REPO / "backend" / "models").rglob("*"))
                                                               if p.suffix in (".pt", ".onnx")}}),
              "summary": summary, "rows": rows, "probe": probe}
    path = Path(args.out) / f"accuracy-{time.strftime('%Y%m%dT%H%M%S')}.json"
    r6lib.write_json(path, result)
    import json
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("원본:", path)


if __name__ == "__main__":
    main()
