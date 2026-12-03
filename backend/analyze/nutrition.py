import os
from decimal import Decimal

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

    return {
        "food_id": item["food_id"],
        "name_ko": item["name_ko"],
        "basis": item["basis"],
        "kcal": to_json_number(item["kcal"]),
        "carbs_g": to_json_number(item["carbs_g"]),
        "protein_g": to_json_number(item["protein_g"]),
        "fat_g": to_json_number(item["fat_g"]),
        "nutrition_source": item.get("nutrition_source"),
        "source": item.get("source"),
        "data_version": item.get("data_version")
    }