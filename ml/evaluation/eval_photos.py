"""직접 수집한 평가셋(ml/data/eval-photos-v1/)으로 모델의 거부 성능을 잰다.

    python ml/evaluation/eval_photos.py <압축 푼 모델 패키지> [--threshold 0.40]

평가셋은 학습·검증·시험에 쓰지 않는다. τ는 검증셋으로 정하고, 여기서는 재기만 한다.
그룹: not_food(비음식), supported(지원 음식, label=food_id), unsupported(미지원 음식)
"""

import argparse
import csv
import sys
import warnings
from collections import Counter
from pathlib import Path

import torch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "ml" / "inference"))
sys.path.insert(0, str(REPO / "ml" / "evaluation"))
import inference as inf  # noqa: E402
from threshold_sweep import load_rgb  # noqa: E402

EVAL_DIR = REPO / "ml" / "data" / "eval-photos-v1"
TAUS = [0.30, 0.40, 0.50, 0.60]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model_dir")
    parser.add_argument("--threshold", type=float, help="main threshold (default: model card)")
    args = parser.parse_args()
    warnings.simplefilter("ignore")

    bundle = inf.model_fn(args.model_dir)
    ids = bundle["class_ids"]
    tau = args.threshold or bundle["default_threshold"]
    with open(EVAL_DIR / "manifest.csv", encoding="utf-8") as fp:
        rows = list(csv.DictReader(fp))
    probs = [torch.softmax(bundle["model"](bundle["transform"](load_rgb(EVAL_DIR / r["file"])).unsqueeze(0)), 1)[0]
             for r in rows]

    def rejected(group, t):
        items = [(r, p) for r, p in zip(rows, probs) if r["group"] == group]
        return sum(inf.decide(p, ids, "not_food", t)["status"] == "rejected" for _, p in items), len(items)

    print(f"model {bundle['model_version']} · τ {tau}")
    nf, nf_n = rejected("not_food", tau)
    su, su_n = rejected("supported", tau)
    un, un_n = rejected("unsupported", tau)
    sup = [(r, p) for r, p in zip(rows, probs) if r["group"] == "supported"]
    top1 = sum(ids[int(p.argmax())] == r["label"] for r, p in sup)
    top3 = sum(r["label"] in [ids[i] for i in p.topk(3).indices.tolist()] for r, p in sup)
    print(f"| 비음식 거부율 | {nf}/{nf_n} = {nf / nf_n:.1%} |")
    print(f"| 정상 음식 오거부율 | {su}/{su_n} = {su / su_n:.1%} |")
    print(f"| 지원 음식 Top-1 / Top-3 | {top1 / su_n:.1%} / {top3 / su_n:.1%} |")
    print(f"| 미지원 음식 거부율 | {un}/{un_n} = {un / un_n:.1%} |")

    print("\n| τ | 비음식 거부 | 지원 음식 거부 | 미지원 음식 거부 |\n|---|---|---|---|")
    for t in TAUS:
        cells = [f"{a}/{b}" for a, b in (rejected(g, t) for g in ("not_food", "supported", "unsupported"))]
        print(f"| {t:.2f} | " + " | ".join(cells) + " |")

    wrong = [(r["label"], ids[int(p.argmax())], round(float(p.max()), 3)) for r, p in sup
             if inf.decide(p, ids, "not_food", tau)["status"] == "accepted" and ids[int(p.argmax())] != r["label"]]
    print("\n지원 음식 오답 (받아들임):", wrong)
    passed = Counter(inf.decide(p, ids, "not_food", tau)["food_id"] for r, p in zip(rows, probs)
                     if r["group"] == "unsupported" and inf.decide(p, ids, "not_food", tau)["status"] == "accepted")
    print("받아들여진 미지원 음식의 예측:", dict(passed.most_common()))
    confident = sorted(((round(float(p.max()), 3), ids[int(p.argmax())], r["file"]) for r, p in zip(rows, probs)
                        if r["group"] == "unsupported" and ids[int(p.argmax())] != "not_food"), reverse=True)[:5]
    print("확신이 가장 높은 미지원 음식 오답:", confident)


if __name__ == "__main__":
    main()
