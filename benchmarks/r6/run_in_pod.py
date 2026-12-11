"""bench_inference.py / accuracy_compare.py 를 실행 중인 컨테이너(예: Worker Pod) 안에서 돌리고 결과 JSON 을 로컬로 가져온다. 이미지에 도구를 넣지 않는다.

    python benchmarks/r6/run_in_pod.py --exec "kubectl --context pg-dev -n parking-guardian exec -i <pod> -c inference-worker --" \\
        --images <로컬 사진 폴더> --out <로컬 결과 폴더> --script bench_inference.py -- warm --backends onnx --rounds 3 --n 100 --threads 1

동작: benchmarks/r6/*.py 와 사진을 zip → base64 로 stdin 으로 보내고, 컨테이너의 python 이 /tmp/r6 에 풀어 실행한다(kubectl cp 는 이미지에 tar 가 없어 못 쓴다).
결과 JSON 은 같은 stdout 로 되돌려 받아 --out 에 저장한다. 컨테이너에 남는 것은 /tmp/r6 뿐이고 Pod 가 끝나면 사라진다.
--exec 는 어떤 실행기든 된다(예: "docker run -i --rm <이미지>"). 사진·결과는 개인정보가 아닌 시험 사진만 쓴다.
"""
from __future__ import annotations

import argparse
import base64
import io
import shlex
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent

REMOTE = r'''
import base64, io, json, os, subprocess, sys, zipfile
payload = sys.stdin.read()
zipfile.ZipFile(io.BytesIO(base64.b64decode(payload))).extractall("/tmp/r6")
os.environ.setdefault("R6_BACKEND_DIR", "/app")
args = json.loads(os.environ["R6_ARGS"])
rc = subprocess.call([sys.executable, "/tmp/r6/benchmarks/r6/" + os.environ["R6_SCRIPT"], *args, "--images", "/tmp/r6/images", "--out", "/tmp/r6/out"])
for root, _, files in os.walk("/tmp/r6/out"):
    for f in files:
        print("R6FILE", f, base64.b64encode(open(os.path.join(root, f), "rb").read()).decode(), flush=True)
sys.exit(rc)
'''


def build_payload(images: Path) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(HERE.glob("*.py")):
            z.write(p, f"benchmarks/r6/{p.name}")
        for p in sorted(images.iterdir()):
            if p.is_file():
                z.write(p, f"images/{p.name}")
    return base64.b64encode(buf.getvalue()).decode()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exec", required=True, dest="runner", help="컨테이너에서 stdin 을 받는 실행 명령(끝은 -- 또는 이미지 이름)")
    ap.add_argument("--images", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--script", default="bench_inference.py", choices=["bench_inference.py", "accuracy_compare.py"])
    ap.add_argument("--threads-env", help="컨테이너에 줄 환경변수 K=V,K=V (예: INFERENCE_BACKEND=onnx)")
    ap.add_argument("rest", nargs=argparse.REMAINDER, help="-- 뒤: 스크립트 인자(--images/--out 은 자동)")
    args = ap.parse_args()
    rest = args.rest[1:] if args.rest and args.rest[0] == "--" else args.rest
    import json
    env_pairs = [f"{kv}" for kv in (args.threads_env.split(",") if args.threads_env else [])]
    env_prefix = ["env", f"R6_ARGS={json.dumps(rest)}", f"R6_SCRIPT={args.script}", *env_pairs]
    cmd = [*shlex.split(args.runner), *env_prefix, "python", "-c", REMOTE]
    proc = subprocess.run(cmd, input=build_payload(Path(args.images)), capture_output=True, text=True, encoding="utf-8")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for line in proc.stdout.splitlines():
        if line.startswith("R6FILE "):
            _, name, b64 = line.split(" ", 2)
            (out_dir / name).write_bytes(base64.b64decode(b64))
            saved.append(name)
        else:
            print(line)
    if proc.stderr.strip():
        print(proc.stderr[-1500:], file=sys.stderr)
    print("저장:", saved)
    sys.exit(proc.returncode)


if __name__ == "__main__":
    main()
