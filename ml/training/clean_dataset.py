"""학습 이미지(ml/data/raw/<food_id>/)에서 쓰면 안 되는 사진을 찾아 뺀다.

검사 항목
    corrupt         열리지 않거나 끝까지 읽히지 않는 파일
    too_small       짧은 변이 --min-side 미만 (기본 128px, 모델 입력은 224px)
    bad_aspect      가로세로 비가 --max-aspect 초과 (배너·띠 이미지)
    duplicate       같은 클래스 안에 바이트까지 똑같은 파일이 또 있음 (첫 파일만 남김)
    label_conflict  똑같은 파일이 서로 다른 클래스에 있음 (어느 쪽이 맞는지 몰라 모두 뺌)

빼지는 않지만 기록하는 것
    거의 같은 사진(크기 조정·재압축본 등)은 dHash로 묶어 data/manifests/near-dup-groups-v1.csv에 남긴다.
    데이터를 나눌 때 같은 묶음이 학습셋과 시험셋에 갈라지지 않게 하는 데 쓴다.

사용법
    python ml/training/clean_dataset.py            # 검사만 하고 보고서 작성
    python ml/training/clean_dataset.py --apply    # 보고서대로 ml/data/excluded/<food_id>/ 로 옮김 (삭제 안 함)

결과
    data/manifests/clean-v1.csv            뺄 사진 목록과 이유
    data/manifests/near-dup-groups-v1.csv  거의 같은 사진 묶음
"""
import argparse
import csv
import hashlib
import json
import shutil
import warnings
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "ml" / "data" / "raw"
EXCLUDED_DIR = ROOT / "ml" / "data" / "excluded"
CLASSES = ROOT / "data" / "classes-v1.json"
REPORT = ROOT / "data" / "manifests" / "clean-v1.csv"
NEAR_DUP = ROOT / "data" / "manifests" / "near-dup-groups-v1.csv"
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"}
HASH_BITS = 64
BANDS = 4  # 64비트를 16비트씩 4조각. 거리 3 이하인 두 해시는 적어도 한 조각이 같다(비둘기집 원리).

Image.MAX_IMAGE_PIXELS = 100_000_000  # 압축 폭탄 방지 (기본값보다 조금 넉넉하게)


def inspect(path: Path) -> dict:
    """파일 하나를 검사한다. 다른 프로세스에서 실행되므로 결과는 단순한 dict로 돌려준다."""
    data = path.read_bytes()
    result = {"path": str(path), "sha256": hashlib.sha256(data).hexdigest(),
              "width": 0, "height": 0, "dhash": None, "error": ""}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            # 투명색이 있는 GIF/PNG에서 나는 경고. 흑백 변환에는 영향이 없다.
            warnings.filterwarnings("ignore", message="Palette images with Transparency")
            with Image.open(path) as img:
                img.load()  # 끝까지 디코딩해야 잘린 파일을 잡는다
                result["width"], result["height"] = img.size
                gray = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    except Exception as exc:  # PIL은 손상 종류마다 다른 예외를 던진다
        message = str(exc).replace(str(path), path.name)  # 보고서에 내 컴퓨터 경로가 남지 않게
        result["error"] = f"{type(exc).__name__}: {message}"[:200]
        return result
    px = gray.tobytes()  # 9x8, 행마다 옆 픽셀보다 밝은지 비교 -> 64비트
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    result["dhash"] = bits
    return result


class UnionFind:
    def __init__(self):
        self.parent = {}

    def find(self, x):
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def near_duplicate_groups(items: list, max_distance: int) -> list:
    """dHash 거리가 max_distance 이하인 사진을 묶는다. 묶음이 2장 이상인 것만 돌려준다."""
    if max_distance >= BANDS:
        raise SystemExit(f"--near-dup-distance는 {BANDS - 1} 이하여야 합니다.")
    width = HASH_BITS // BANDS
    buckets = defaultdict(list)
    for i, item in enumerate(items):
        for b in range(BANDS):
            buckets[(b, (item["dhash"] >> (b * width)) & ((1 << width) - 1))].append(i)

    uf = UnionFind()
    for members in buckets.values():
        for x in range(len(members)):
            for y in range(x + 1, len(members)):
                i, j = members[x], members[y]
                if bin(items[i]["dhash"] ^ items[j]["dhash"]).count("1") <= max_distance:
                    uf.union(i, j)

    groups = defaultdict(list)
    for i in uf.parent:
        groups[uf.find(i)].append(items[i])
    return [g for g in groups.values() if len(g) > 1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-side", type=int, default=128)
    ap.add_argument("--max-aspect", type=float, default=3.0)
    ap.add_argument("--near-dup-distance", type=int, default=3, help="dHash 비트 차이 (0~3)")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--apply", action="store_true", help="보고서대로 사진을 excluded 폴더로 옮김")
    args = ap.parse_args()

    class_ids = [c["food_id"] for c in json.loads(CLASSES.read_text(encoding="utf-8"))["classes"]]
    missing = [c for c in class_ids if not (RAW_DIR / c).is_dir()]
    if missing:
        raise SystemExit(f"이미지 폴더가 없는 클래스: {missing}")
    files = sorted(p for c in class_ids for p in (RAW_DIR / c).iterdir()
                   if p.is_file() and p.suffix.lower() in IMAGE_EXT)
    print(f"{len(class_ids)}개 클래스, 이미지 {len(files)}장 검사 중...", flush=True)

    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(inspect, files, chunksize=64))

    def rel(item):
        return Path(item["path"]).relative_to(RAW_DIR).as_posix()

    def cls(item):
        return Path(item["path"]).parent.name

    rejected = {}  # rel path -> (reason, detail)
    for item in results:
        w, h = item["width"], item["height"]
        if item["error"]:
            rejected[rel(item)] = ("corrupt", item["error"])
        elif min(w, h) < args.min_side:
            rejected[rel(item)] = ("too_small", f"{w}x{h}")
        elif max(w, h) / min(w, h) > args.max_aspect:
            rejected[rel(item)] = ("bad_aspect", f"{w}x{h}")

    by_sha = defaultdict(list)
    for item in results:
        if rel(item) not in rejected:
            by_sha[item["sha256"]].append(item)
    for same in by_sha.values():
        if len(same) < 2:
            continue
        classes = sorted({cls(i) for i in same})
        if len(classes) > 1:
            for i in same:
                rejected[rel(i)] = ("label_conflict", "same file in " + ",".join(classes))
        else:
            keep = rel(same[0])  # files가 정렬돼 있어 첫 파일이 항상 같다
            for i in same[1:]:
                rejected[rel(i)] = ("duplicate", f"same as {keep}")

    kept = [i for i in results if rel(i) not in rejected]
    groups = near_duplicate_groups(kept, args.near_dup_distance)
    groups.sort(key=lambda g: rel(g[0]))

    # 이전 --apply로 이미 옮긴 사진의 기록은 다시 실행해도 남긴다
    previous = {}
    if REPORT.is_file():
        with open(REPORT, encoding="utf-8") as fp:
            for row in csv.DictReader(fp):
                if (EXCLUDED_DIR / row["file"]).is_file():
                    previous[row["file"]] = (row["reason"], row["detail"])
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    with open(REPORT, "w", newline="", encoding="utf-8") as fp:
        writer = csv.writer(fp)
        writer.writerow(["file", "class", "reason", "detail"])
        for path, (reason, detail) in sorted({**previous, **rejected}.items()):
            writer.writerow([path, path.split("/")[0], reason, detail])
    cross_class = 0
    with open(NEAR_DUP, "w", newline="", encoding="utf-8") as fp:
        writer = csv.writer(fp)
        writer.writerow(["group", "file", "class", "cross_class"])
        for n, group in enumerate(groups):
            mixed = len({cls(i) for i in group}) > 1
            cross_class += mixed
            for i in sorted(group, key=rel):
                writer.writerow([n, rel(i), cls(i), int(mixed)])

    counts = defaultdict(lambda: defaultdict(int))
    for path, (reason, _) in rejected.items():
        counts[path.split("/")[0]][reason] += 1
    reasons = ["corrupt", "too_small", "bad_aspect", "duplicate", "label_conflict"]
    total = defaultdict(int)
    for item in results:
        total[cls(item)] += 1
    print(f"\n{'class':<20}{'전체':>6}" + "".join(f"{r:>15}" for r in reasons) + f"{'남음':>7}")
    for c in class_ids:
        out = sum(counts[c].values())
        print(f"{c:<20}{total[c]:>6}" + "".join(f"{counts[c][r]:>15}" for r in reasons) + f"{total[c] - out:>7}")
    print(f"\n뺄 사진 {len(rejected)}장 -> {REPORT}")
    print(f"거의 같은 사진 묶음 {len(groups)}개 ({sum(map(len, groups))}장), "
          f"그중 클래스가 섞인 묶음 {cross_class}개 -> {NEAR_DUP}")

    if not args.apply:
        print("\n검사만 했습니다. 보고서를 확인한 뒤 --apply 로 다시 실행하면 사진을 옮깁니다.")
        return
    moved = 0
    for path in rejected:
        src = RAW_DIR / path
        dest = EXCLUDED_DIR / path
        if src.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), dest)
            moved += 1
    print(f"\n{moved}장 이동 -> {EXCLUDED_DIR}")


if __name__ == "__main__":
    main()
