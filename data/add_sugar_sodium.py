"""K-FCDB 원본 엑셀에서 당류·나트륨을 찾아 foods-v1.json에 넣는다.

    python -m pip install openpyxl
    python data/add_sugar_sodium.py "C:/경로/K-FCDB 음식DB.xlsx"   (CSV도 됨)

- foods-v1.json의 kfcdb_code(식품코드)로 행을 찾는다.
- 엑셀의 에너지(kcal)가 foods-v1.json의 kcal과 같은지 확인해서, 같은 행·같은 기준량인지 검증한다.
- 값은 basis(100g/100ml)당 값 그대로 넣는다: sugars_g(g), sodium_mg(mg).
- 엑셀에 값이 없거나("-", 빈칸) 숫자가 아니면 그 음식은 넣지 않는다 (화면에서 안 보임).
- 엑셀 파일은 읽기만 한다.
"""

import csv
import json
import re
import sys
from pathlib import Path


JSON_PATH = Path(__file__).parent / "foods-v1.json"


def norm(text):
    return re.sub(r"\s+", "", str(text or ""))


def unit_of(header):
    m = re.search(r"\(([^)]*)\)", header)
    return m.group(1).strip().lower() if m else ""


def number(value):
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError:
        return None


class CsvSheet:
    """CSV를 엑셀 시트처럼 읽는다 (공공데이터포털 CSV는 보통 CP949)."""

    def __init__(self, path):
        self.title = path.name
        for encoding in ("utf-8-sig", "cp949"):
            try:
                with path.open(encoding=encoding, newline="") as f:
                    self.rows = [tuple(r) for r in csv.reader(f)]
                return
            except UnicodeDecodeError:
                continue
        sys.exit("CSV 글자 인코딩을 읽지 못했습니다.")

    def iter_rows(self, min_row=1, max_row=None, values_only=True):
        return iter(self.rows[min_row - 1:max_row])


def open_sheets(path):
    if path.suffix.lower() == ".csv":
        return [CsvSheet(path)]
    try:
        from openpyxl import load_workbook
    except ImportError:
        sys.exit("openpyxl이 없습니다. 먼저 실행: python -m pip install openpyxl")
    return load_workbook(path, read_only=True, data_only=True).worksheets


def find_columns(ws):
    """앞쪽 10행에서 식품코드·에너지·당류·나트륨 열을 찾는다."""
    for row_no, row in enumerate(ws.iter_rows(min_row=1, max_row=10, values_only=True), start=1):
        headers = [norm(c) for c in row]
        cols = {}
        for i, h in enumerate(headers):
            if h.startswith("식품코드") and "code" not in cols:
                cols["code"] = i
            elif h.startswith("에너지") and "kcal" not in cols:
                cols["kcal"] = i
            elif h.startswith("당류") and "sugar" not in cols:
                cols["sugar"] = i
                cols["sugar_unit"] = unit_of(h)
            elif h.startswith("나트륨") and "sodium" not in cols:
                cols["sodium"] = i
                cols["sodium_unit"] = unit_of(h)
        if {"code", "sugar", "sodium"} <= cols.keys():
            return row_no, cols
    return None, None


def main():
    if len(sys.argv) != 2:
        sys.exit('사용법: python data/add_sugar_sodium.py "엑셀 파일 경로"')

    xlsx = Path(sys.argv[1])
    if not xlsx.exists():
        sys.exit(f"엑셀 파일이 없습니다: {xlsx}")

    data = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    wanted = {f["kfcdb_code"]: f for f in data["foods"]}
    found = {}

    for ws in open_sheets(xlsx):
        header_row, cols = find_columns(ws)
        if not cols:
            continue
        print(f"시트 '{ws.title}' {header_row}행에서 열을 찾음 "
              f"(당류 단위 '{cols['sugar_unit']}', 나트륨 단위 '{cols['sodium_unit']}')")

        if cols["sugar_unit"] not in ("g", ""):
            sys.exit(f"당류 단위가 g가 아닙니다: {cols['sugar_unit']}")
        sodium_scale = {"mg": 1, "": 1, "g": 1000}.get(cols["sodium_unit"])
        if sodium_scale is None:
            sys.exit(f"나트륨 단위를 모릅니다: {cols['sodium_unit']}")

        for row in ws.iter_rows(min_row=header_row + 1, values_only=True):
            code = norm(row[cols["code"]] if cols["code"] < len(row) else "")
            if code in wanted and code not in found:
                found[code] = row, cols, sodium_scale

    if not found:
        sys.exit("엑셀에서 식품코드·당류·나트륨 열이나 우리 음식 코드를 찾지 못했습니다. "
                 "K-FCDB 원본(음식 DB) 파일인지 확인하세요.")

    print()
    print(f"{'food_id':<20}{'kcal 확인':<14}{'당류 g':>8}{'나트륨 mg':>11}   (100g/100ml당)")
    problems = 0

    for code, food in wanted.items():
        food.pop("sugars_g", None)
        food.pop("sodium_mg", None)

        if code not in found:
            print(f"{food['food_id']:<20}엑셀에 코드 없음 ({code})")
            problems += 1
            continue

        row, cols, sodium_scale = found[code]
        kcal = number(row[cols["kcal"]]) if "kcal" in cols else None
        if kcal is None:
            check = "에너지 열 없음"
        elif abs(kcal - float(food["kcal"])) <= 0.5:
            check = "일치"
        else:
            check = f"불일치 {kcal}"
            problems += 1

        sugar = number(row[cols["sugar"]])
        sodium = number(row[cols["sodium"]])
        if sugar is not None and check != f"불일치 {kcal}":
            food["sugars_g"] = round(sugar, 2)
        if sodium is not None and check != f"불일치 {kcal}":
            food["sodium_mg"] = round(sodium * sodium_scale, 1)

        print(f"{food['food_id']:<20}{check:<14}"
              f"{food.get('sugars_g', '-')!s:>8}{food.get('sodium_mg', '-')!s:>11}")

    # 파일 모양 유지: 음식 1개당 1줄
    foods = ",\n".join("    " + json.dumps(f, ensure_ascii=False) for f in data["foods"])
    head = {k: v for k, v in data.items() if k not in ("foods", "reject_class")}
    lines = ["{"]
    lines += [f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}," for k, v in head.items()]
    lines.append('  "foods": [')
    lines.append(foods)
    lines.append("  ],")
    lines.append(f'  "reject_class": {json.dumps(data["reject_class"], ensure_ascii=False)}')
    lines.append("}")
    JSON_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print()
    print(f"저장함: {JSON_PATH}")
    if problems:
        print(f"확인 필요 {problems}건 (위 표). 그 음식은 당류·나트륨을 넣지 않았습니다.")


if __name__ == "__main__":
    main()
