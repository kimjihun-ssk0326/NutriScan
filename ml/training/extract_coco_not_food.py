"""COCO에서 음식이 없는 사진만 골라 not_food 클래스 이미지로 복사한다.

COCO 라벨의 supercategory "food"(banana, apple, sandwich, orange, broccoli,
carrot, hot dog, pizza, donut, cake)가 하나라도 있는 사진은 뺀다.
식탁·그릇·컵만 있고 음식은 없는 사진은 헷갈리기 쉬운 예시(hard negative)라서 남긴다.

준비물 (공식 페이지: https://cocodataset.org/#download):
    라벨 (약 240MB): http://images.cocodataset.org/annotations/annotations_trainval2017.zip
        압축을 풀어 annotations/instances_val2017.json만 쓴다.
    이미지 (약 1GB, 5천 장): http://images.cocodataset.org/zips/val2017.zip
        압축을 푼 폴더도 된다.
    라이선스: 라벨은 CC BY 4.0, 이미지는 Flickr 원저작자 라이선스(사진별로 manifest에 기록)

사용법:
    python ml/training/extract_coco_not_food.py <instances_val2017.json> <val2017.zip 또는 폴더>
        [--limit 1000] [--seed 42] [--out ml/data/raw/not_food]

결과:
    <out>/coco_<원본파일명>  이미지
    data/manifests/not-food-coco-v1.csv  고른 사진 목록과 사진별 라이선스·출처
"""
import argparse
import csv
import json
import random
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# 음식은 아니지만 식사 장면에 자주 나오는 물건. 이 물건이 든 사진 수를 따로 센다.
HARD_NEGATIVE_NAMES = {"dining table", "bowl", "cup", "fork", "knife", "spoon", "wine glass", "bottle"}


def load_annotations(path: Path):
    coco = json.loads(path.read_text(encoding="utf-8"))
    categories = {c["id"]: c for c in coco["categories"]}
    food_ids = {cid for cid, c in categories.items() if c["supercategory"] == "food"}
    if not food_ids:
        raise SystemExit("라벨 파일에 food 카테고리가 없습니다. instances_*.json 파일인지 확인하세요.")

    names_by_image = defaultdict(set)
    for ann in coco["annotations"]:
        names_by_image[ann["image_id"]].add(categories[ann["category_id"]]["name"])
    food_names = {categories[cid]["name"] for cid in food_ids}
    licenses = {lic["id"]: lic for lic in coco.get("licenses", [])}
    return coco["images"], names_by_image, food_names, licenses


class ImageSource:
    """val2017 폴더와 val2017.zip을 같은 방식으로 읽는다."""

    def __init__(self, path: Path):
        self.zip = None
        if path.is_dir():
            self.dir = path
        else:
            self.zip = zipfile.ZipFile(path)
            self.members = {Path(n).name: n for n in self.zip.namelist() if not n.endswith("/")}

    def read(self, file_name: str) -> bytes:
        if self.zip:
            return self.zip.read(self.members[file_name])
        return (self.dir / file_name).read_bytes()

    def has(self, file_name: str) -> bool:
        return file_name in self.members if self.zip else (self.dir / file_name).is_file()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("annotations", type=Path, help="instances_val2017.json")
    ap.add_argument("images", type=Path, help="val2017.zip 또는 val2017 폴더")
    ap.add_argument("--limit", type=int, default=None, help="최대 장수 (기본: 전부)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=ROOT / "ml" / "data" / "raw" / "not_food")
    ap.add_argument("--manifest", type=Path, default=ROOT / "data" / "manifests" / "not-food-coco-v1.csv")
    args = ap.parse_args()

    images, names_by_image, food_names, licenses = load_annotations(args.annotations)
    kept = [img for img in images if not names_by_image[img["id"]] & food_names]
    removed = len(images) - len(kept)

    kept.sort(key=lambda img: img["id"])  # 라벨 파일 순서와 무관하게 같은 결과
    random.Random(args.seed).shuffle(kept)
    if args.limit is not None:
        kept = kept[: args.limit]

    source = ImageSource(args.images)
    missing = [img["file_name"] for img in kept if not source.has(img["file_name"])]
    if missing:
        raise SystemExit(f"이미지 파일을 찾지 못했습니다 ({len(missing)}장, 예: {missing[0]}). "
                         "라벨 파일과 이미지가 같은 세트(val2017 등)인지 확인하세요.")

    args.out.mkdir(parents=True, exist_ok=True)
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    hard = 0
    with open(args.manifest, "w", newline="", encoding="utf-8") as fp:
        writer = csv.writer(fp)
        writer.writerow(["file", "coco_image_id", "objects", "license", "license_url", "flickr_url"])
        for img in kept:
            file_name = Path(img["file_name"]).name  # 경로 조작 방지
            out_name = f"coco_{file_name}"
            (args.out / out_name).write_bytes(source.read(img["file_name"]))
            objects = names_by_image[img["id"]]
            hard += bool(objects & HARD_NEGATIVE_NAMES)
            lic = licenses.get(img.get("license"), {})
            writer.writerow([out_name, img["id"], ";".join(sorted(objects)),
                             lic.get("name", ""), lic.get("url", ""), img.get("flickr_url", "")])

    print(f"전체 {len(images)}장 중 음식이 있는 사진 {removed}장 제외")
    print(f"복사 {len(kept)}장 -> {args.out}")
    print(f"  그중 식탁·그릇·컵 등이 있는 사진(hard negative): {hard}장")
    print(f"목록 -> {args.manifest}")


if __name__ == "__main__":
    main()
