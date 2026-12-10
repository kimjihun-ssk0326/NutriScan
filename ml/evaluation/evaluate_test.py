"""Final, one-time evaluation of the chosen model on the test split.

    python ml/evaluation/evaluate_test.py <extracted model package> --split data/manifests/split-v2.csv --out <dir>

Run once, after the model and τ are fixed (docs/ai-quality-target.md). Writes:
    predictions.csv   file, label, prediction, top-3, confidence, decision at τ
    metrics.json      Top-1/2/3, Macro F1, per-class F1, rejection rates, confusion matrix
"""

import argparse
import csv
import hashlib
import json
import sys
import warnings
from datetime import datetime
from pathlib import Path

import torch
from sklearn.metrics import confusion_matrix, f1_score

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "ml" / "inference"))
sys.path.insert(0, str(REPO / "ml" / "evaluation"))
import inference as inf  # noqa: E402
from threshold_sweep import load_rgb  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model_dir")
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    warnings.simplefilter("ignore")
    if args.out.exists() and any(args.out.iterdir()):
        sys.exit(f"{args.out} already has results. The test split is evaluated only once.")
    args.out.mkdir(parents=True, exist_ok=True)

    bundle = inf.model_fn(args.model_dir)
    ids, tau = bundle["class_ids"], bundle["default_threshold"]
    nf = ids.index("not_food")
    with open(args.split, encoding="utf-8") as fp:
        rows = [r for r in csv.DictReader(fp) if r["split"] == "test"]

    probs = torch.stack([torch.softmax(bundle["model"](bundle["transform"](
        load_rgb(REPO / "ml" / "data" / "raw" / r["file"])).unsqueeze(0)), 1)[0] for r in rows])
    labels = torch.tensor([ids.index(r["class"]) for r in rows])
    order = probs.argsort(1, descending=True)
    rank = (order == labels[:, None]).float().argmax(1)
    pred = order[:, 0]
    decisions = [inf.decide(p, ids, "not_food", tau) for p in probs]

    with open(args.out / "predictions.csv", "w", newline="", encoding="utf-8") as fp:
        w = csv.writer(fp)
        w.writerow(["file", "label", "prediction", "confidence", "top3", "status", "reject_reason", "food_id"])
        for r, p, d in zip(rows, probs, decisions):
            w.writerow([r["file"], r["class"], d["top_k"][0]["food_id"], d["confidence"],
                        ";".join(t["food_id"] for t in d["top_k"]), d["status"], d["reject_reason"] or "", d["food_id"] or ""])

    def topk(mask, k):
        return float((rank[mask] < k).float().mean())

    every = torch.ones(len(rows), dtype=torch.bool)
    food = labels != nf
    aihub = torch.tensor([r["file"].startswith("not_food/aihub_") for r in rows])
    coco = (~food) & (~aihub)
    rejected = torch.tensor([d["status"] == "rejected" for d in decisions])
    accepted_wrong = torch.tensor([d["status"] == "accepted" and d["food_id"] != r["class"] for d, r in zip(decisions, rows)])
    per_class = f1_score(labels, pred, average=None, labels=list(range(len(ids))))

    metrics = {
        "model_version": bundle["model_version"],
        "weights_sha256": json.loads((Path(args.model_dir) / "model-card.json").read_text(encoding="utf-8"))["weights_sha256"],
        "split_file": args.split.name,
        "split_sha256": hashlib.sha256(args.split.read_bytes()).hexdigest(),
        "evaluated_at": datetime.now().isoformat(timespec="seconds"),
        "threshold": tau,
        "counts": {"total": len(rows), "food": int(food.sum()), "not_food_coco": int(coco.sum()), "not_food_aihub_unsupported": int(aihub.sum())},
        "classification_before_rejection": {
            "all": {"top1": topk(every, 1), "top2": topk(every, 2), "top3": topk(every, 3),
                    "macro_f1": float(f1_score(labels, pred, average="macro"))},
            "food_only": {"top1": topk(food, 1), "top2": topk(food, 2), "top3": topk(food, 3)},
            "per_class_f1": {c: float(f) for c, f in zip(ids, per_class)},
            "min_class_f1": {"class": ids[int(per_class.argmin())], "f1": float(per_class.min())},
        },
        "rejection_at_threshold": {
            "food_rejected_rate": float(rejected[food].float().mean()),
            "coco_not_food_rejected_rate": float(rejected[coco].float().mean()),
            "aihub_unsupported_rejected_rate": float(rejected[aihub].float().mean()),
            "accepted": int((~rejected).sum()),
            "accepted_wrong": int(accepted_wrong.sum()),
            "accepted_precision": float(1 - accepted_wrong.sum() / (~rejected).sum()),
        },
        "confusion_matrix": {"classes": ids, "matrix": confusion_matrix(labels, pred, labels=list(range(len(ids)))).tolist()},
    }
    (args.out / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    c = metrics["classification_before_rejection"]
    print(json.dumps({k: metrics[k] for k in ["model_version", "threshold", "counts", "rejection_at_threshold"]}, ensure_ascii=False, indent=1))
    print(json.dumps({"all": c["all"], "food_only": c["food_only"], "min_class_f1": c["min_class_f1"]}, indent=1))


if __name__ == "__main__":
    main()
