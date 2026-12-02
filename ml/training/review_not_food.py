"""not_food 이미지 중 그릇·식탁 사진을 눈으로 검토하고, 음식이 든 사진을 빼는 도구.

COCO는 음식 라벨이 10종뿐이라 밥·국이 담긴 그릇도 "bowl"로만 라벨이 붙는다.
그런 사진이 not_food로 학습되면 실제 음식 사진을 거부하게 되므로 사람이 골라낸다.

1) 검토 페이지 만들기
    python ml/training/review_not_food.py build
    -> ml/data/review/not-food-review.html 을 브라우저로 열고,
       음식이 든 사진을 클릭해 표시한 뒤 [목록 내려받기]로 exclude 목록(txt)을 받는다.

2) 표시한 사진 빼기
    python ml/training/review_not_food.py apply <내려받은 txt>
    -> 이미지는 ml/data/excluded/not_food/ 로 옮기고 (삭제하지 않음),
       data/manifests/not-food-excluded-v1.csv 에 제외 목록을 남긴다.
"""
import argparse
import csv
import html
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
IMAGE_DIR = ROOT / "ml" / "data" / "raw" / "not_food"
MANIFEST = ROOT / "data" / "manifests" / "not-food-coco-v1.csv"
PAGE = ROOT / "ml" / "data" / "review" / "not-food-review.html"
EXCLUDED_DIR = ROOT / "ml" / "data" / "excluded" / "not_food"
EXCLUDED_LIST = ROOT / "data" / "manifests" / "not-food-excluded-v1.csv"
# 음식이 숨어 있을 수 있는 물건 (extract_coco_not_food.py의 hard negative 기준과 같음)
SUSPECT_NAMES = {"dining table", "bowl", "cup", "fork", "knife", "spoon", "wine glass", "bottle"}

PAGE_TEMPLATE = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>not_food 검토</title>
<style>
  :root { color-scheme: light dark; --bad: #d93025; }
  body { margin: 0; font: 14px/1.5 system-ui, "Malgun Gothic", sans-serif; }
  header { position: sticky; top: 0; z-index: 1; display: flex; flex-wrap: wrap; gap: 12px;
           align-items: center; padding: 12px 20px; background: Canvas;
           border-bottom: 1px solid color-mix(in srgb, CanvasText 15%, transparent); }
  header h1 { font-size: 16px; margin: 0 8px 0 0; }
  header p { margin: 0; flex: 1 1 320px; opacity: .75; }
  #count { font-weight: 600; font-variant-numeric: tabular-nums; }
  button { font: inherit; padding: 6px 12px; border-radius: 6px; cursor: pointer;
           border: 1px solid color-mix(in srgb, CanvasText 25%, transparent); background: Canvas; }
  button.primary { background: var(--bad); border-color: var(--bad); color: white; }
  main { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 12px; padding: 20px; }
  figure { margin: 0; position: relative; cursor: pointer; border-radius: 8px; overflow: hidden;
           outline: 3px solid transparent; outline-offset: -3px; }
  figure img { display: block; width: 100%; aspect-ratio: 4/3; object-fit: cover; background: #8883; }
  figcaption { padding: 4px 8px 8px; font-size: 12px; opacity: .7; overflow-wrap: anywhere; }
  figure.bad { outline-color: var(--bad); }
  figure.bad img { opacity: .55; }
  figure.bad::after { content: "음식 있음 · 제외"; position: absolute; top: 8px; left: 8px;
                      padding: 2px 8px; border-radius: 4px; background: var(--bad); color: white;
                      font-size: 12px; font-weight: 600; }
</style>
</head>
<body>
<header>
  <h1>not_food 검토</h1>
  <p>음식(밥·국·반찬·과일 등)이 보이는 사진을 클릭해 표시하세요. 표시는 이 브라우저에 자동 저장됩니다.</p>
  <span id="count"></span>
  <button id="download" class="primary">목록 내려받기</button>
  <button id="clear">표시 모두 지우기</button>
</header>
<main id="grid"></main>
<script>
const ITEMS = __ITEMS__;
const KEY = "nutriscan-not-food-review";
const marked = new Set(JSON.parse(localStorage.getItem(KEY) || "[]"));
const grid = document.getElementById("grid");
const count = document.getElementById("count");

function save() {
  localStorage.setItem(KEY, JSON.stringify([...marked]));
  count.textContent = `${ITEMS.length}장 중 ${marked.size}장 제외 표시`;
}

for (const item of ITEMS) {
  const fig = document.createElement("figure");
  fig.dataset.file = item.file;
  fig.classList.toggle("bad", marked.has(item.file));
  fig.innerHTML = `<img loading="lazy" src="${item.src}" alt=""><figcaption>${item.objects}</figcaption>`;
  fig.addEventListener("click", () => {
    marked.has(item.file) ? marked.delete(item.file) : marked.add(item.file);
    fig.classList.toggle("bad", marked.has(item.file));
    save();
  });
  grid.append(fig);
}

document.getElementById("download").addEventListener("click", () => {
  const blob = new Blob([[...marked].sort().join("\\n") + "\\n"], { type: "text/plain" });
  const a = Object.assign(document.createElement("a"),
    { href: URL.createObjectURL(blob), download: "not-food-exclude.txt" });
  a.click();
  URL.revokeObjectURL(a.href);
});
document.getElementById("clear").addEventListener("click", () => {
  if (!confirm("표시를 모두 지울까요?")) return;
  marked.clear();
  document.querySelectorAll("figure.bad").forEach(f => f.classList.remove("bad"));
  save();
});
save();
</script>
</body>
</html>
"""


def read_manifest():
    with open(MANIFEST, encoding="utf-8") as fp:
        return list(csv.DictReader(fp))


def build(args) -> None:
    rows = read_manifest()
    items = []
    for row in rows:
        objects = set(filter(None, row["objects"].split(";")))
        if not args.all and not objects & SUSPECT_NAMES:
            continue
        if not (IMAGE_DIR / row["file"]).is_file():
            continue  # 이미 제외된 사진
        src = Path("..", "raw", "not_food", row["file"]).as_posix()
        items.append({"file": row["file"], "src": src,
                      "objects": html.escape(", ".join(sorted(objects)) or "(라벨 없음)")})

    PAGE.parent.mkdir(parents=True, exist_ok=True)
    # </script> 등이 섞여도 스크립트가 깨지지 않게 < 를 이스케이프한다
    data = json.dumps(items, ensure_ascii=False).replace("<", "\\u003c")
    PAGE.write_text(PAGE_TEMPLATE.replace("__ITEMS__", data), encoding="utf-8")
    print(f"검토할 사진 {len(items)}장 -> {PAGE}")


def apply(args) -> None:
    wanted = [line.strip() for line in args.exclude_list.read_text(encoding="utf-8").splitlines() if line.strip()]
    by_file = {row["file"]: row for row in read_manifest()}
    unknown = [f for f in wanted if f not in by_file or Path(f).name != f]
    if unknown:
        raise SystemExit(f"manifest에 없는 파일명이 있습니다: {unknown[:5]}")

    already = set()
    if EXCLUDED_LIST.is_file():
        with open(EXCLUDED_LIST, encoding="utf-8") as fp:
            already = {row["file"] for row in csv.DictReader(fp)}

    EXCLUDED_DIR.mkdir(parents=True, exist_ok=True)
    new_file = not EXCLUDED_LIST.is_file()
    moved = 0
    with open(EXCLUDED_LIST, "a", newline="", encoding="utf-8") as fp:
        writer = csv.writer(fp)
        if new_file:
            writer.writerow(["file", "coco_image_id", "objects", "reason"])
        for name in wanted:
            src = IMAGE_DIR / name
            if src.is_file():
                shutil.move(str(src), EXCLUDED_DIR / name)
                moved += 1
            if name not in already:
                row = by_file[name]
                writer.writerow([name, row["coco_image_id"], row["objects"], "food_visible_unlabeled"])
                already.add(name)

    remaining = sum(1 for _ in IMAGE_DIR.iterdir())
    print(f"{moved}장 이동 -> {EXCLUDED_DIR}")
    print(f"제외 목록 -> {EXCLUDED_LIST}")
    print(f"남은 not_food 이미지: {remaining}장")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="검토 페이지 만들기")
    b.add_argument("--all", action="store_true", help="그릇·식탁 사진뿐 아니라 전부 보기")
    b.set_defaults(func=build)
    a = sub.add_parser("apply", help="표시한 사진 빼기")
    a.add_argument("exclude_list", type=Path, help="검토 페이지에서 내려받은 txt")
    a.set_defaults(func=apply)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
