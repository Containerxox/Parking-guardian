"""R6 측정 공통 도구: 통계, 실행 조건 기록, 추론 객체 생성, 이미지 읽기, 비용 계산. 표준 라이브러리만 쓴다(여기서는 numpy·torch 를 가져오지 않는다).

원칙
- 측정값은 원본(JSON)으로 남기고, 요약(평균·p50·p95·p99)은 원본에서 계산한다. 측정하지 못한 값은 None 으로 두고 0 으로 바꾸지 않는다.
- 백분위수는 선형 보간(numpy.percentile 기본값과 같은 방식)이다. 표본이 적으면(예: 5회) p95·p99 는 최댓값에 가깝다는 뜻이라 n 을 함께 기록한다.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp"}


def percentile(values, q: float):
    """q(0~100)번째 백분위수(선형 보간). 값이 없으면 None."""
    xs = sorted(v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v)))
    if not xs:
        return None
    if len(xs) == 1:
        return xs[0]
    pos = (len(xs) - 1) * q / 100.0
    lo, hi = math.floor(pos), math.ceil(pos)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def summarize(values) -> dict:
    """n·평균·최소·최대·표준편차(모집단 아님, n-1)·p50·p95·p99. 값이 없으면 n=0 이고 나머지는 None."""
    xs = [v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    n = len(xs)
    if n == 0:
        return {"n": 0, "mean": None, "min": None, "max": None, "std": None, "p50": None, "p95": None, "p99": None}
    mean = sum(xs) / n
    std = math.sqrt(sum((x - mean) ** 2 for x in xs) / (n - 1)) if n > 1 else None
    return {"n": n, "mean": mean, "min": min(xs), "max": max(xs), "std": std,
            "p50": percentile(xs, 50), "p95": percentile(xs, 95), "p99": percentile(xs, 99)}


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def list_images(folder) -> list[Path]:
    return sorted(p for p in Path(folder).rglob("*") if p.suffix.lower() in IMAGE_EXTS)


def read_cpu_model() -> str | None:
    try:
        for line in open("/proc/cpuinfo", encoding="utf-8"):
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or None


def conditions(extra: dict | None = None) -> dict:
    """조건 고정표(R6_PLAN §4-1)의 코드로 알 수 있는 부분. 노드 유형·AZ·이미지 digest·CPU 크레딧은 실행 환경에서 따로 기록한다."""
    info = {
        "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python": sys.version.split()[0], "platform": platform.platform(), "cpu_model": read_cpu_model(),
        "cpu_count": os.cpu_count(),
        "env": {k: os.environ.get(k) for k in ("INFERENCE_BACKEND", "TORCH_NUM_THREADS", "ONNX_NUM_THREADS", "OMP_NUM_THREADS",
                                              "WINDOW_CONF", "STICKER_CONF", "INFERENCE_IMAGE_SIZE", "HOSTNAME", "NODE_NAME")},
    }
    for mod in ("torch", "onnxruntime", "numpy", "cv2"):
        try:
            info[mod] = __import__(mod).__version__
        except Exception:  # 설치돼 있지 않으면 기록하지 않는다(ONNX 이미지에는 torch 가 없다)
            info[mod] = None
    if extra:
        info.update(extra)
    return info


def build_backend(backend: str, threads: int, window_conf: float | None = None, sticker_conf: float | None = None):
    """앱과 같은 방법(build_inference + app.config.Config 의 기본값·환경변수)으로 추론 객체를 만든다. 임계값·전처리·후처리는 앱 코드 그대로다."""
    sys.path.insert(0, os.environ.get("R6_BACKEND_DIR", str(REPO / "backend")))  # 이미지 안에서는 /app
    from app.adapters.inference import build_inference
    from app.config import Config

    cfg = {k: getattr(Config, k) for k in dir(Config) if k.isupper()}
    cfg["INFERENCE_BACKEND"] = backend
    cfg["TORCH_NUM_THREADS"] = threads if backend == "yolo" else 0
    cfg["ONNX_NUM_THREADS"] = threads if backend == "onnx" else 0
    cfg["MODEL_LOAD_ATTEMPTS"] = 1
    if window_conf is not None:
        cfg["WINDOW_CONF"] = window_conf  # 임계값 근처 탐색(accuracy_compare --probe-margin)에서만 쓴다. 기본은 앱 값 그대로
    if sticker_conf is not None:
        cfg["STICKER_CONF"] = sticker_conf
    return build_inference(cfg)


def app_stage_totals() -> dict | None:
    """앱의 pg_inference_stage_seconds 히스토그램의 단계별 (합계 초, 건수). prometheus_client 가 없으면 None."""
    try:
        from prometheus_client import REGISTRY
    except Exception:
        return None
    out: dict = {}
    for fam in REGISTRY.collect():
        if fam.name != "pg_inference_stage_seconds":
            continue
        for sm in fam.samples:
            st = sm.labels.get("stage")
            if st is None:
                continue
            cur = out.setdefault(st, [0.0, 0.0])
            if sm.name.endswith("_sum"):
                cur[0] = sm.value
            elif sm.name.endswith("_count"):
                cur[1] = sm.value
    return {k: tuple(v) for k, v in out.items()}


def runtime_info() -> dict:
    """스레드·라이브러리 상태(하니스와 Worker 의 환경 비교용). 읽지 못하면 None."""
    info: dict = {"sched_cpus": len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
                  "loadavg": os.getloadavg() if hasattr(os, "getloadavg") else None}
    try:
        import cv2
        info["cv2_threads"] = cv2.getNumThreads()
        build = cv2.getBuildInformation()
        info["cv2_parallel_framework"] = next((l.split(":", 1)[1].strip() for l in build.splitlines() if "Parallel framework" in l), None)
    except Exception:
        info["cv2_threads"] = None
    try:
        import torch
        info["torch_threads"] = torch.get_num_threads()
        info["torch_interop_threads"] = torch.get_num_interop_threads()
    except Exception:
        info["torch_threads"] = None
    return info


def process_stats() -> dict:
    """이 프로세스의 CPU 시간(초)과 메모리(MiB). Linux 는 /proc, 그 밖에는 가능한 만큼. 못 읽으면 None."""
    out = {"cpu_seconds": time.process_time(), "rss_mib": None, "peak_rss_mib": None}
    try:
        for line in open("/proc/self/status", encoding="utf-8"):
            if line.startswith("VmRSS:"):
                out["rss_mib"] = int(line.split()[1]) / 1024
            elif line.startswith("VmHWM:"):
                out["peak_rss_mib"] = int(line.split()[1]) / 1024
    except OSError:
        pass
    return out


def cgroup_cpu_stat() -> dict | None:
    """컨테이너 cgroup v2 의 cpu.stat(사용 시간, 스로틀링). 컨테이너가 아니면 None."""
    try:
        text = Path("/sys/fs/cgroup/cpu.stat").read_text(encoding="utf-8")
    except OSError:
        return None
    return {k: int(v) for k, v in (line.split() for line in text.splitlines() if line)}


def write_json(path, data) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")


# --- 비용 ---------------------------------------------------------------------------------------------------------------

def cost_per_1000_jobs(jobs_per_second: float, hourly_price_usd: float, workers_per_node: float = 1.0) -> float | None:
    """노드 1대를 계속 켜 두고 가득 처리할 때의 작업 1,000건당 EC2 비용(USD).

    jobs_per_second 는 Worker 1개의 처리량, workers_per_node 는 노드 하나에서 동시에 도는 Worker 수다.
    노드가 놀면 건당 비용은 더 커진다(가동률 100% 가정의 하한값). 처리량이 없으면 None.
    """
    if not jobs_per_second or jobs_per_second <= 0 or hourly_price_usd is None:
        return None
    node_jobs_per_hour = jobs_per_second * workers_per_node * 3600.0
    return hourly_price_usd / node_jobs_per_hour * 1000.0


def cost_per_1000_jobs_with_cold_start(jobs_per_second: float, hourly_price_usd: float, jobs_per_burst: int,
                                       cold_start_seconds: float, workers_per_node: float = 1.0) -> float | None:
    """작업이 burst 로 올 때(Scale-to-Zero): 노드가 뜨는 시간(콜드 스타트)도 비용으로 센다. burst 한 번에 jobs_per_burst 건."""
    if not jobs_per_second or jobs_per_second <= 0 or jobs_per_burst <= 0:
        return None
    busy = jobs_per_burst / (jobs_per_second * workers_per_node)
    node_seconds = cold_start_seconds + busy
    return hourly_price_usd * node_seconds / 3600.0 / jobs_per_burst * 1000.0
