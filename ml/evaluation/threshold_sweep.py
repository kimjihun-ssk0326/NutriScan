"""Compare rejection thresholds τ on the validation split (never the test split).

    python ml/evaluation/threshold_sweep.py <extracted model package> [--cache probs.pt]

Runs every val image through the same model and preprocessing as ml/inference/inference.py,
then applies the contract's rejection rules for each τ. Definitions: docs/ai-rejection-threshold.md
"""

import argparse
import csv
import sys
import warnings
from pathlib import Path

import torch
from PIL import Image, ImageOps

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "ml" / "inference"))
import inference as inf  # noqa: E402

TAUS = [0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70]


def load_rgb(path):
    # Same steps as inference.decode_image, without the endpoint's format/size gates
    # (the dataset contains gif/webp and large files the endpoint never receives).
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode == "P" and "transparency" in img.info:
            img = img.convert("RGBA")
        return img.convert("RGB")


def collect(model_dir, split_file):
    bundle = inf.model_fn(model_dir)
    ids = bundle["class_ids"]
    with open(split_file, encoding="utf-8") as fp:
        rows = [r for r in csv.DictReader(fp) if r["split"] == "val"]
    probs, labels = [], []
    for r in rows:
        x = bundle["transform"](load_rgb(REPO / "ml" / "data" / "raw" / r["file"])).unsqueeze(0)
        probs.append(torch.softmax(bundle["model"](x), dim=1)[0])
        labels.append(ids.index(r["class"]))
    return {"probs": torch.stack(probs), "labels": torch.tensor(labels), "ids": ids,
            "model_version": bundle["model_version"]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model_dir")
    parser.add_argument("--split", type=Path, default=REPO / "data" / "manifests" / "split-v1.csv",
                        help="split csv whose val rows are used")
    parser.add_argument("--cache", type=Path, help="save/reuse softmax outputs")
    args = parser.parse_args()
    warnings.simplefilter("ignore")

    if args.cache and args.cache.exists():
        data = torch.load(args.cache)
    else:
        data = collect(args.model_dir, args.split)
        if args.cache:
            torch.save(data, args.cache)

    probs, labels, ids = data["probs"], data["labels"], data["ids"]
    not_food = ids.index("not_food")
    conf, pred = probs.max(dim=1)
    food = labels != not_food
    wrong_food = food & (pred != labels) & (pred != not_food)

    print(f"model {data['model_version']} · val food {int(food.sum())} · val not_food {int((~food).sum())}")
    print("| τ | 정상 음식 거부율 | 받아들인 수 | 받아들였는데 틀림 | 받아들인 것의 정확도 | 비음식 수용 | 오답 걸러냄 |")
    print("|---|---|---|---|---|---|---|")
    for tau in TAUS:
        accepted = (pred != not_food) & (conf >= tau)
        food_rejected = food & ~accepted
        accepted_wrong = accepted & (pred != labels)
        caught = wrong_food & (conf < tau)
        print(f"| {tau:.2f} | {float(food_rejected.sum() / food.sum()):.1%} | {int(accepted.sum())} | "
              f"{int(accepted_wrong.sum())} | {float(1 - accepted_wrong.sum() / accepted.sum()):.1%} | "
              f"{int((accepted & ~food).sum())} | {int(caught.sum())}/{int(wrong_food.sum())} |")


if __name__ == "__main__":
    main()
