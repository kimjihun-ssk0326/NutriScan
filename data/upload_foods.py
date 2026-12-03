import json
from decimal import Decimal
from pathlib import Path

import boto3

REGION = "ap-northeast-2"
TABLE_NAME = "NutriScan-FoodNutrition"

# JSON 파일 위치
JSON_PATH = Path(__file__).parent / "foods-v1.json"

# DynamoDB 연결
dynamodb = boto3.resource(
    "dynamodb",
    region_name=REGION
)

table = dynamodb.Table(TABLE_NAME)

# 음식 데이터 읽기
with JSON_PATH.open("r", encoding="utf-8") as f:
    data = json.load(f, parse_float=Decimal)

foods = data["foods"]

print(f"데이터 버전: {data['version']}")
print(f"등록할 음식: {len(foods)}종")

# 음식별 영양정보 등록
with table.batch_writer() as batch:
    for food in foods:

        item = {
            **food,
            "data_version": data["version"],
            "nutrition_source": data["nutrition_source"]
        }

        batch.put_item(Item=item)

        print(
            f"등록: {food['food_id']} "
            f"({food['name_ko']})"
        )

print("\n음식 영양정보 등록 완료!")