"""정제한 이미지(ml/data/raw/<food_id>/)를 학습·검증·시험 데이터로 나눈다.

- 클래스마다 같은 비율(기본 70:15:15)로 나눈다 (층화 분할).
- clean_dataset.py가 찾은 "거의 같은 사진" 묶음은 한 덩어리로 같은 쪽에 넣는다.
  같은 사진이 학습셋과 시험셋에 갈라지면 시험 성능이 실제보다 높게 나오기 때문이다.
- 시드가 같으면 몇 번을 실행해도 같은 결과가 나온다.

사용법
    python ml/training/split_dataset.py
    python ml/training/split_dataset.py --copy-to ml/data/split   # Colab에 올릴 폴더도 만듦
    python ml/training/split_dataset.py --zip ml/data/nutriscan-split-v1.zip   # 구글 드라이브에 올릴 zip

결과
    data/manifests/split-v1.csv   file,class,split,group (학습 코드는 이 파일을 기준으로 읽는다)
    --copy-to를 주면 <폴더>/<train|val|test>/<food_id>/ 로 이미지를 복사한다 (ImageFolder 구조)
    --zip을 주면 같은 구조에 classes-v1.json과 split-v1.csv를 더해 zip 하나로 묶는다 (복사본 없이 바로 씀)
"""
import zipfile
import argparse
import csv
import json
import random
import shutil
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "ml" / "data" / "raw"
CLASSES = ROOT / "data" / "classes-v1.json"
NEAR_DUP = ROOT / "data" / "manifests" / "near-dup-groups-v1.csv"
OUT = ROOT / "data" / "manifests" / "split-v1.csv"
SPLITS = ("train", "val", "test")
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"}


def load_units(class_ids):
    """사진을 '함께 움직이는 단위'로 묶는다. 묶음에 없는 사진은 혼자 한 단위다."""
    files = sorted(f"{c}/{p.name}" for c in class_ids for p in (RAW_DIR / c).iterdir()
                   if p.is_file() and p.suffix.lower() in IMAGE_EXT)
    group_of = {}
    if NEAR_DUP.is_file():
        with open(NEAR_DUP, encoding="utf-8") as fp:
            for row in csv.DictReader(fp):
                group_of[row["file"]] = f"dup{int(row['group']):04d}"
    else:
        print(f"경고: {NEAR_DUP} 가 없어 거의 같은 사진을 묶지 않습니다. clean_dataset.py를 먼저 실행하세요.")

    units = defaultdict(list)
    for f in files:
        units[group_of.get(f, f)].append(f)
    stale = len(set(group_of) - set(files))
    if stale:
        print(f"참고: 묶음 목록에 있지만 지금은 없는 사진 {stale}장은 건너뜁니다.")
    return units


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ratios", type=float, nargs=3, default=(0.70, 0.15, 0.15), metavar=("TRAIN", "VAL", "TEST"))
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--copy-to", type=Path, default=None, help="ImageFolder 구조로 복사할 폴더")
    ap.add_argument("--zip", type=Path, default=None, help="ImageFolder 구조로 묶을 zip 파일 경로")
    args = ap.parse_args()
    if abs(sum(args.ratios) - 1) > 1e-6:
        raise SystemExit("--ratios의 합은 1이어야 합니다.")

    class_ids = [c["food_id"] for c in json.loads(CLASSES.read_text(encoding="utf-8"))["classes"]]
    units = load_units(class_ids)

    # 단위의 클래스 = 첫 파일의 클래스. 클래스가 섞인 묶음도 통째로 한쪽에 들어간다.
    by_class = defaultdict(list)
    for key in sorted(units):
        by_class[units[key][0].split("/")[0]].append(key)

    rng = random.Random(args.seed)
    split_of = {}
    for c in class_ids:
        keys = by_class[c]
        rng.shuffle(keys)
        total = sum(len(units[k]) for k in keys)
        bounds = (args.ratios[0] * total, (args.ratios[0] + args.ratios[1]) * total)
        done = 0
        for k in keys:
            # 이 단위를 넣기 전까지 채운 장수로 어느 쪽인지 정한다
            split = SPLITS[0] if done < bounds[0] else SPLITS[1] if done < bounds[1] else SPLITS[2]
            for f in units[k]:
                split_of[f] = (split, k if k.startswith("dup") else "")
            done += len(units[k])

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as fp:
        writer = csv.writer(fp)
        writer.writerow(["file", "class", "split", "group"])
        for f in sorted(split_of):
            writer.writerow([f, f.split("/")[0], *split_of[f]])

    counts = defaultdict(Counter)
    for f, (split, _) in split_of.items():
        counts[f.split("/")[0]][split] += 1
    print(f"{'class':<20}" + "".join(f"{s:>7}" for s in SPLITS) + f"{'합계':>7}")
    for c in class_ids:
        print(f"{c:<20}" + "".join(f"{counts[c][s]:>7}" for s in SPLITS) + f"{sum(counts[c].values()):>7}")
    totals = Counter(s for s, _ in split_of.values())
    print(f"{'전체':<19}" + "".join(f"{totals[s]:>7}" for s in SPLITS) + f"{len(split_of):>7}")
    print(f"\n-> {OUT}")

    if args.copy_to:
        dest_root = args.copy_to if args.copy_to.is_absolute() else ROOT / args.copy_to
        if dest_root.exists() and any(dest_root.iterdir()):
            raise SystemExit(f"{dest_root} 가 비어 있지 않습니다. 이전 결과와 섞이지 않게 비우고 다시 실행하세요.")
        for f, (split, _) in split_of.items():
            dest = dest_root / split / f
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(RAW_DIR / f, dest)
        print(f"이미지 {len(split_of)}장 복사 -> {dest_root}")

    if args.zip:
        zip_path = args.zip if args.zip.is_absolute() else ROOT / args.zip
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = zip_path.with_suffix(".zip.part")  # 중간에 멈춰도 반쪽짜리 zip이 남지 않게
        # JPEG는 이미 압축돼 있어 다시 압축해도 거의 안 줄어든다 -> 저장만 해서 빠르게 만든다
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as zf:
            zf.write(CLASSES, "classes-v1.json")
            zf.write(OUT, "split-v1.csv")
            for f in sorted(split_of):
                zf.write(RAW_DIR / f, f"{split_of[f][0]}/{f}")
        tmp.replace(zip_path)
        print(f"zip {zip_path.stat().st_size / 2**30:.2f} GiB -> {zip_path}")


if __name__ == "__main__":
    main()
