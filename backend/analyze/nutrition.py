import os
import re
from decimal import Decimal, ROUND_HALF_UP

import boto3
from botocore.exceptions import ClientError


TABLE_NAME = os.environ.get(
    "FOOD_TABLE_NAME",
    "NutriScan-FoodNutrition"
)

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(TABLE_NAME)


def to_json_number(value):
    """DynamoDB Decimal 값을 JSON 호환 숫자로 변환"""
    if isinstance(value, Decimal):
        return float(value)
    return value


# K-FCDB에 값이 있는 음식만 들어 있는 추가 영양소 (키, 1인분 반올림 자리수)
OPTIONAL_NUTRIENTS = (("sugars_g", 1), ("sodium_mg", 0))

SERVING_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(g|ml)\s*$")
BASIS_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(g|ml)\s*$")


def round_dec(value, places):
    return float(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def per_serving(item):
    """
    1인분 영양값 = basis(100g/100ml)당 값 × (1인분 중량 / basis)

    1인분 중량은 K-FCDB의 식품중량(serving_raw, 예: "400g")을 쓴다.
    단위가 basis와 다르거나 읽을 수 없으면 None (화면은 100g 기준만 보여 줌).
    """

    serving = SERVING_RE.match(str(item.get("serving_raw") or ""))
    basis = BASIS_RE.match(str(item.get("basis") or ""))

    if not serving or not basis or serving.group(2) != basis.group(2):
        return None

    amount = Decimal(serving.group(1))
    basis_amount = Decimal(basis.group(1))

    if amount <= 0 or basis_amount <= 0:
        return None

    ratio = amount / basis_amount

    def scaled(key, places):
        return round_dec(Decimal(str(item[key])) * ratio, places)

    unit = serving.group(2)
    amount_text = f"{amount.normalize():f}"

    result = {
        "amount": float(amount),
        "unit": unit,
        "label": f"1인분 {amount_text}{unit}",
        "kcal": scaled("kcal", 0),
        "carbs_g": scaled("carbs_g", 1),
        "protein_g": scaled("protein_g", 1),
        "fat_g": scaled("fat_g", 1),
    }

    for key, places in OPTIONAL_NUTRIENTS:
        if item.get(key) is not None:
            result[key] = scaled(key, places)

    return result


def get_food_nutrition(food_id):
    """
    food_id로 DynamoDB 영양정보 조회

    반환:
        dict: 음식 영양정보
        None: 등록되지 않은 음식
    """

    if not isinstance(food_id, str) or not food_id:
        raise ValueError("Invalid food_id")

    if food_id == "not_food":
        return None

    try:
        result = table.get_item(
            Key={"food_id": food_id}
        )
    except ClientError:
        raise

    item = result.get("Item")

    if not item:
        return None

    result = {
        "food_id": item["food_id"],
        "name_ko": item["name_ko"],
        "basis": item["basis"],
        "kcal": to_json_number(item["kcal"]),
        "carbs_g": to_json_number(item["carbs_g"]),
        "protein_g": to_json_number(item["protein_g"]),
        "fat_g": to_json_number(item["fat_g"]),
        # 1인분 기준 (K-FCDB 식품중량). 화면과 기록 합계는 이 값을 쓴다.
        "serving": per_serving(item),
        "nutrition_source": item.get("nutrition_source"),
        "source": item.get("source"),
        "data_version": item.get("data_version")
    }

    for key, _ in OPTIONAL_NUTRIENTS:
        if item.get(key) is not None:
            result[key] = to_json_number(item[key])

    return result