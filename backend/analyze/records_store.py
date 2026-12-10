import os
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import boto3

# =========================================================
# 사용자 분석 기록 저장 (NutriScan-AnalysisRecords)
#
# Analyze Lambda가 실제 모델 결과(성공·거부)마다 1건 저장한다.
# 입력 사진(s3_key), 요청(request_id), 모델(model_version)을 함께 남겨
# 같은 요청의 결과를 나중에 다시 확인할 수 있다.
#
# 키: user_id (Cognito sub) + record_id
# record_id = "<13자리 epoch ms>-<8자리 hex>"
#   - 문자열 정렬 = 시간 순서라서 최신순 조회가 쉽고
#   - URL에 그대로 넣을 수 있다 (DELETE /records/{record_id})
# =========================================================

TABLE_NAME = os.environ.get("RECORDS_TABLE_NAME", "")

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(TABLE_NAME) if TABLE_NAME else None


def to_decimal(value):
    """DynamoDB는 float를 받지 않으므로 Decimal로 바꾼다."""
    if value is None or isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def serving_snapshot(serving):
    """1인분 값 (nutrition.per_serving 결과). 없으면 None."""
    if not serving:
        return None
    return {k: to_decimal(v) if isinstance(v, (int, float)) else v
            for k, v in serving.items()}


def new_record_id(now_ms=None):
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    return f"{now_ms:013d}-{uuid.uuid4().hex[:8]}"


def build_item(user_id, request_id, s3_key, model_result, nutrition=None,
               now=None):
    """
    status:
        success         모델이 받아들였고 영양정보가 있음 (하루 합계에 포함)
        not_food        모델이 음식이 아니라고 판단
        low_confidence  모델이 확신하지 못함 (후보만 저장)
    """

    now = now or datetime.now(timezone.utc)

    accepted = model_result["status"] == "accepted"

    item = {
        "user_id": user_id,
        "record_id": new_record_id(int(now.timestamp() * 1000)),
        "created_at": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "request_id": request_id,
        "s3_key": s3_key,
        "status": "success" if accepted else model_result["reject_reason"],
        "confidence": to_decimal(model_result["confidence"]),
        "top_k": [
            {
                "food_id": item["food_id"],
                "confidence": to_decimal(item["confidence"]),
            }
            for item in model_result["top_k"]
        ],
        "threshold": to_decimal(model_result["threshold"]),
        "model_version": model_result["model_version"],
        "classes_version": model_result["classes_version"],
    }

    if accepted:
        item.update({
            "food_id": model_result["food_id"],
            "name_ko": nutrition["name_ko"],
            "nutrition": {
                "basis": nutrition["basis"],
                "kcal": to_decimal(nutrition["kcal"]),
                "carbs_g": to_decimal(nutrition["carbs_g"]),
                "protein_g": to_decimal(nutrition["protein_g"]),
                "fat_g": to_decimal(nutrition["fat_g"]),
                "serving": serving_snapshot(nutrition.get("serving")),
                "nutrition_source": nutrition.get("nutrition_source"),
                "data_version": nutrition.get("data_version"),
            },
        })
        for key in ("sugars_g", "sodium_mg"):
            if nutrition.get(key) is not None:
                item["nutrition"][key] = to_decimal(nutrition[key])

    return item


def save_record(user_id, request_id, s3_key, model_result, nutrition=None):
    """
    반환:
        str: 저장된 record_id
        None: 기록 테이블이 설정되지 않음 (저장하지 않음)
    """

    if table is None:
        return None

    if model_result["status"] == "accepted" and nutrition is None:
        raise ValueError("accepted result needs nutrition")

    item = build_item(user_id, request_id, s3_key, model_result, nutrition)

    table.put_item(
        Item=item,
        ConditionExpression="attribute_not_exists(record_id)",
    )

    return item["record_id"]
