"""kfood.zip(AI Hub 한국 이미지(음식))에서 지원하지 않는 음식을 골라 not_food 이미지로 복사한다.

모델이 "목록에 없는 음식"을 거부하도록 가르치기 위한 데이터다 (docs/ai-eval-photos-v1.md).
음식 사진과 같은 출처(AI Hub)라서, 사진 출처만 보고 음식/비음식을 가르는 지름길도 막는다.

- foods-v1.json의 20종은 뺀다.
- 지원 음식과 거의 같아서 not_food로 가르치면 지원 음식까지 거부하게 될 수 있는 음식도 뺀다 (EXCLUDE).
- 남은 클래스마다 --per-class장을 시드로 뽑는다.

사용법:
    python ml/training/extract_other_foods.py <kfood.zip> [--per-class 12] [--seed 42]

결과:
    ml/data/raw/not_food/aihub_<대분류>_<클래스>_<원본파일명>
    data/manifests/not-food-aihub-v2.csv
"""
import argparse
import csv
import json
import random
import zipfile
from collections import defaultdict
from pathlib import Path

from extract_classes import IMAGE_EXT, decode_name

ROOT = Path(__file__).resolve().parents[2]

# 지원 음식과 거의 같은 음식 (괄호 안은 닮은 지원 음식)
EXCLUDE = {
    "볶음/라볶이",          # 떡볶이
    "면/비빔냉면",          # 물냉면
    "국/떡국_만두국",       # 만두
    "밥/새우볶음밥",        # 김치볶음밥
    "찜/김치찜",            # 김치찌개
    "전/계란후라이",        # 계란말이
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kfood_zip", type=Path)
    ap.add_argument("--per-class", type=int, default=12)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=ROOT / "ml" / "data" / "raw" / "not_food")
    ap.add_argument("--manifest", type=Path, default=ROOT / "data" / "manifests" / "not-food-aihub-v2.csv")
    args = ap.parse_args()

    foods = json.loads((ROOT / "data" / "foods-v1.json").read_text(encoding="utf-8"))["foods"]
    supported = {f["aihub_class"] for f in foods}
    rng = random.Random(args.seed)
    rows = []

    with zipfile.ZipFile(args.kfood_zip) as outer:
        for info in sorted(outer.infolist(), key=decode_name):
            group = Path(decode_name(info)).stem
            if not decode_name(info).lower().endswith(".zip"):
                continue
            with zipfile.ZipFile(outer.open(info)) as inner:
                by_class = defaultdict(list)
                for item in inner.infolist():
                    if item.is_dir():
                        continue
                    parts = decode_name(item).strip("/").split("/")
                    if len(parts) < 3 or Path(parts[-1]).suffix.lower() not in IMAGE_EXT:
                        continue
                    by_class[parts[1]].append(item)
                for cls in sorted(by_class):
                    key = f"{group}/{cls}"
                    if key in supported or key in EXCLUDE:
                        continue
                    items = sorted(by_class[cls], key=decode_name)
                    for item in rng.sample(items, min(args.per_class, len(items))):
                        original = Path(decode_name(item)).name  # 경로 조작 방지
                        name = f"aihub_{group}_{cls}_{original}"
                        dest = args.out / name
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with inner.open(item) as src, open(dest, "wb") as dst:
                            dst.write(src.read())
                        rows.append({"file": name, "aihub_class": key, "original": original})
            print(f"[{group}] 누적 {len(rows)}장", flush=True)

    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    with open(args.manifest, "w", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=["file", "aihub_class", "original"])
        writer.writeheader()
        writer.writerows(rows)
    classes = {r["aihub_class"] for r in rows}
    print(f"{len(classes)}개 클래스, {len(rows)}장 -> {args.out}")
    print(f"-> {args.manifest}")


if __name__ == "__main__":
    main()
