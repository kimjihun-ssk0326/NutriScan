"""split-v1에 새 not_food 사진(extract_other_foods.py)을 더해 split-v2를 만든다.

- split-v1에 있는 사진은 원래 split 그대로 둔다. 기존 시험셋을 흔들지 않는다.
- 새 사진만 clean_dataset.py와 같은 기준으로 검사한다.
  손상, 너무 작음, 가로세로 비 초과, 그리고 기존 사진이나 다른 새 사진과 같거나 거의 같은 사진
  (dHash 거리 3 이하)은 ml/data/excluded/not_food/로 옮긴다 (삭제 안 함).
  기존 음식 사진과 거의 같은 사진이 not_food로 들어가면 라벨이 충돌하므로 반드시 뺀다.
- 남은 새 사진을 70:15:15로 나눈다 (시드 고정).

사용법:
    python ml/training/build_split_v2.py                  # 검사·분할 결과만 출력
    python ml/training/build_split_v2.py --apply          # 걸린 사진을 옮기고 split-v2.csv 작성
    python ml/training/build_split_v2.py --apply --zip ml/data/nutriscan-split-v2.zip

결과:
    data/manifests/split-v2.csv               file,class,split,group (v1 행 + 새 행)
    data/manifests/clean-not-food-aihub-v2.csv  새 사진 중 뺀 것과 이유
"""
import argparse
import csv
import random
import shutil
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from clean_dataset import BANDS, HASH_BITS, inspect

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "ml" / "data" / "raw"
EXCLUDED = ROOT / "ml" / "data" / "excluded" / "not_food"
MANIFESTS = ROOT / "data" / "manifests"
SPLIT_V1 = MANIFESTS / "split-v1.csv"
SPLIT_V2 = MANIFESTS / "split-v2.csv"
NEW_LIST = MANIFESTS / "not-food-aihub-v2.csv"
REPORT = MANIFESTS / "clean-not-food-aihub-v2.csv"
CLASSES = ROOT / "data" / "classes-v1.json"
SPLITS = ("train", "val", "test")


def band_keys(h):
    width = HASH_BITS // BANDS
    return [(b, (h >> (b * width)) & ((1 << width) - 1)) for b in range(BANDS)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-side", type=int, default=128)
    ap.add_argument("--max-aspect", type=float, default=3.0)
    ap.add_argument("--near-dup-distance", type=int, default=3)
    ap.add_argument("--ratios", type=float, nargs=3, default=(0.70, 0.15, 0.15))
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--zip", type=Path)
    args = ap.parse_args()

    with open(SPLIT_V1, encoding="utf-8") as fp:
        v1 = list(csv.DictReader(fp))
    with open(NEW_LIST, encoding="utf-8") as fp:
        new = [f"not_food/{r['file']}" for r in csv.DictReader(fp)]
    known = {r["file"] for r in v1}
    if known & set(new):
        raise SystemExit("새 사진 이름이 split-v1과 겹칩니다.")

    paths = [RAW / f for f in [r["file"] for r in v1] + new]
    print(f"기존 {len(v1)}장 + 새 {len(new)}장 해시 계산 중...", flush=True)
    with ProcessPoolExecutor() as pool:
        results = list(pool.map(inspect, paths, chunksize=64))
    by_file = {f: r for f, r in zip([r["file"] for r in v1] + new, results)}

    # 기존 사진의 해시 색인
    sha_old = {by_file[r["file"]]["sha256"]: r["file"] for r in v1}
    buckets = {}
    def add(f):
        for k in band_keys(by_file[f]["dhash"]):
            buckets.setdefault(k, []).append(f)
    def nearest(f):
        h = by_file[f]["dhash"]
        best = None
        for k in band_keys(h):
            for g in buckets.get(k, []):
                d = bin(h ^ by_file[g]["dhash"]).count("1")
                if d <= args.near_dup_distance and (best is None or d < best[0]):
                    best = (d, g)
        return best
    for r in v1:
        if by_file[r["file"]]["dhash"] is not None:
            add(r["file"])

    rejected, kept, sha_new = [], [], {}
    for f in new:
        r = by_file[f]
        w, h = r["width"], r["height"]
        reason = detail = ""
        if r["error"]:
            reason, detail = "corrupt", r["error"]
        elif min(w, h) < args.min_side:
            reason, detail = "too_small", f"{w}x{h}"
        elif max(w, h) / min(w, h) > args.max_aspect:
            reason, detail = "bad_aspect", f"{w}x{h}"
        elif r["sha256"] in sha_old:
            reason, detail = "duplicate_of_existing", sha_old[r["sha256"]]
        elif r["sha256"] in sha_new:
            reason, detail = "duplicate", sha_new[r["sha256"]]
        else:
            hit = nearest(f)
            if hit:
                reason, detail = "near_duplicate", f"{hit[1]} (dHash {hit[0]})"
        if reason:
            rejected.append({"file": f, "reason": reason, "detail": detail})
        else:
            kept.append(f)
            sha_new[r["sha256"]] = f
            add(f)  # 새 사진끼리도 거의 같으면 먼저 들어온 하나만 남긴다

    print(f"새 사진 {len(new)}장 중 {len(kept)}장 사용, {len(rejected)}장 제외:",
          dict(Counter(r["reason"] for r in rejected)))
    for r in rejected:
        if r["reason"] in ("duplicate_of_existing", "near_duplicate") and not r["detail"].startswith("not_food/"):
            print(f"  음식 사진과 겹침: {r['file']} ~ {r['detail']}")

    rng = random.Random(args.seed)
    order = sorted(kept)
    rng.shuffle(order)
    n = len(order)
    cut1, cut2 = round(args.ratios[0] * n), round((args.ratios[0] + args.ratios[1]) * n)
    new_rows = [{"file": f, "class": "not_food", "split": SPLITS[0] if i < cut1 else SPLITS[1] if i < cut2 else SPLITS[2],
                 "group": ""} for i, f in enumerate(order)]
    rows = sorted(v1 + new_rows, key=lambda r: r["file"])
    totals = Counter(r["split"] for r in rows)
    nf = Counter(r["split"] for r in rows if r["class"] == "not_food")
    print(f"split-v2: {dict(totals)} / not_food {dict(nf)}")

    if not args.apply:
        print("(검사만 했습니다. --apply로 실행하면 파일을 옮기고 split-v2.csv를 씁니다.)")
        return

    EXCLUDED.mkdir(parents=True, exist_ok=True)
    for r in rejected:
        shutil.move(str(RAW / r["file"]), EXCLUDED / Path(r["file"]).name)
    with open(REPORT, "w", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=["file", "reason", "detail"])
        writer.writeheader()
        writer.writerows(rejected)
    with open(SPLIT_V2, "w", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=["file", "class", "split", "group"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"-> {SPLIT_V2}\n-> {REPORT}")

    if args.zip:
        zip_path = args.zip if args.zip.is_absolute() else ROOT / args.zip
        tmp = zip_path.with_suffix(".zip.part")
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as zf:
            zf.write(CLASSES, "classes-v1.json")
            zf.write(SPLIT_V2, "split-v2.csv")
            for r in rows:
                zf.write(RAW / r["file"], f"{r['split']}/{r['file']}")
        tmp.replace(zip_path)
        print(f"zip {zip_path.stat().st_size / 2**30:.2f} GiB -> {zip_path}")


if __name__ == "__main__":
    main()
