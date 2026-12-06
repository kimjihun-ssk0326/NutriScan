"""Measure model loading time and per-image preprocessing + inference latency on CPU.

    python ml/evaluation/measure_latency.py <extracted model package> <image> [--runs 100] [--threads 1]

Same code path as the endpoint (inference.predict), model loading excluded from per-image times.
Targets: docs/ai-quality-target.md section 3 (p95 <= 300 ms).
"""

import argparse
import json
import mimetypes
import platform
import statistics
import sys
import time
import warnings
from pathlib import Path

import torch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "ml" / "inference"))
import inference as inf  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model_dir")
    parser.add_argument("image")
    parser.add_argument("--runs", type=int, default=100)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--threads", type=int, help="torch CPU threads (default: torch default)")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    warnings.simplefilter("ignore")
    if args.threads:
        torch.set_num_threads(args.threads)

    start = time.perf_counter()
    bundle = inf.model_fn(args.model_dir)
    load_ms = (time.perf_counter() - start) * 1000

    body = Path(args.image).read_bytes()
    ctype = mimetypes.guess_type(args.image)[0]
    for _ in range(args.warmup):
        inf.predict(bundle, body, ctype)
    times = []
    for _ in range(args.runs):
        t = time.perf_counter()
        inf.predict(bundle, body, ctype)
        times.append((time.perf_counter() - t) * 1000)
    times.sort()

    result = {
        "model_version": bundle["model_version"],
        "image": Path(args.image).name,
        "image_bytes": len(body),
        "runs": args.runs,
        "model_load_ms": round(load_ms, 1),
        "mean_ms": round(statistics.mean(times), 1),
        "p50_ms": round(times[len(times) // 2], 1),
        "p95_ms": round(times[min(len(times) - 1, int(len(times) * 0.95))], 1),
        "max_ms": round(times[-1], 1),
        "environment": {"cpu": platform.processor(), "logical_cpus": __import__("os").cpu_count(),
                        "torch_threads": torch.get_num_threads(), "python": platform.python_version(),
                        "torch": torch.__version__},
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.out:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
