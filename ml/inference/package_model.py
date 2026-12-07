"""Build the SageMaker model.tar.gz from a Colab training run folder.

    python ml/inference/package_model.py ml/models/baseline-v1-20261201-162518 \
        --threshold 0.60 --threshold-status provisional

Input run folder (downloaded from Drive runs/): model.pt, summary.json, classes-v1.json
Output (default ml/models/package/<model_version>/):
    model.tar.gz            model.pt, classes-v1.json, model-card.json, code/inference.py, code/requirements.txt
    model.tar.gz.sha256
    model-card.json         copy, for reading without extracting

Layout and fields: docs/ai-inference-contract.md section 7.
"""

import argparse
import hashlib
import json
import re
import shutil
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
MODEL_CODES = {"mobilenet_v3_large": "mnv3l"}

REQUIREMENTS = """\
# torch, torchvision and Pillow come with the SageMaker PyTorch container.
# Nothing extra is needed; keep this file so the container does not try to fetch anything.
"""


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--threshold", type=float, required=True, help="default τ written to the model card")
    parser.add_argument("--threshold-status", choices=["provisional", "validated"], required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    run = args.run_dir
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    weights = run / summary["weights_file"]
    sha = sha256_of(weights)
    if sha != summary["weights_sha256"]:
        sys.exit(f"{weights} SHA-256 {sha} != summary.json {summary['weights_sha256']}")

    # The run's class list must be the one the app uses, or food_id lookups break.
    run_classes = json.loads((run / "classes-v1.json").read_text(encoding="utf-8"))
    repo_classes = json.loads((REPO / "data" / "classes-v1.json").read_text(encoding="utf-8"))
    if run_classes != repo_classes:
        sys.exit("run classes-v1.json differs from data/classes-v1.json")

    match = re.search(r"(\d{8})-\d{6}$", run.name)
    if not match:
        sys.exit(f"run folder name {run.name} has no -YYYYMMDD-HHMMSS suffix")
    model_version = f"{MODEL_CODES[summary['model']]}-c{summary['classes_version'].lstrip('v')}-{match.group(1)}-{sha[:8]}"

    card = {
        "model_version": model_version,
        "run_name": summary["run_name"],
        "run_folder": run.name,
        "model": summary["model"],
        "weights_file": "model.pt",
        "weights_sha256": sha,
        "classes_version": summary["classes_version"],
        "num_classes": summary["num_classes"],
        "preprocess": {**summary["preprocess"], "exif_transpose": True, "softmax": True},
        "default_threshold": args.threshold,
        "threshold_status": args.threshold_status,
        "threshold_range": [0.30, 0.95],
        "evaluation": {
            "split": "val",
            "accuracy": round(summary["best"]["val_acc"], 4),
            "macro_f1": round(summary["best"]["val_macro_f1"], 4),
            "test_evaluated": False,
        },
        "training_environment": summary["environment"],
        "contract": "docs/ai-inference-contract.md",
    }

    out = args.out or REPO / "ml" / "models" / "package" / model_version
    stage = out / "staging"
    if stage.exists():
        shutil.rmtree(stage)
    (stage / "code").mkdir(parents=True)
    shutil.copy2(weights, stage / "model.pt")
    shutil.copy2(run / "classes-v1.json", stage / "classes-v1.json")
    (stage / "model-card.json").write_text(json.dumps(card, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    shutil.copy2(HERE / "inference.py", stage / "code" / "inference.py")
    (stage / "code" / "requirements.txt").write_text(REQUIREMENTS, encoding="utf-8")

    tar_path = out / "model.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tar:
        for path in sorted(stage.rglob("*")):
            if path.is_file():
                tar.add(path, arcname=path.relative_to(stage).as_posix())
    shutil.copy2(stage / "model-card.json", out / "model-card.json")
    tar_sha = sha256_of(tar_path)
    (out / "model.tar.gz.sha256").write_text(f"{tar_sha}  model.tar.gz\n", encoding="utf-8")
    shutil.rmtree(stage)

    print(f"model_version  {model_version}")
    print(f"package        {tar_path}")
    print(f"sha256         {tar_sha}")


if __name__ == "__main__":
    main()
