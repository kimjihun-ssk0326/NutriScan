import base64
import json
import logging
import os
import re
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import BotoCoreError, ClientError

# =========================================================
# NutriScan Records Lambda ("내가 먹은 음식")
#
# GET    /records                 내 기록 최신순 조회 (?limit=1~50, ?cursor=)
# DELETE /records/{record_id}     내 기록 1건 삭제 (+ 업로드한 사진 삭제)
#
# 사용자 구분은 Cognito JWT의 sub만 쓴다. 요청 본문·쿼리로 받은
# user_id는 쓰지 않으므로 다른 사람의 기록은 조회·삭제할 수 없다.
# 기록은 Analyze Lambda가 AI 분류 성공 시에만 저장한다.
# =========================================================

logger = logging.getLogger()
logger.setLevel(logging.INFO)

TABLE_NAME = os.environ.get("RECORDS_TABLE_NAME", "")
UPLOAD_BUCKET = os.environ.get("UPLOAD_BUCKET", "")

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(TABLE_NAME) if TABLE_NAME else None
s3 = boto3.client("s3")

RECORD_ID_RE = re.compile(r"^\d{13}-[0-9a-f]{8}$")
DEFAULT_LIMIT = 20
MAX_LIMIT = 50

# 응답에서 빼는 내부 값 (사용자 sub, S3 경로)
PRIVATE_FIELDS = ("user_id", "s3_key")


def to_json_value(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, list):
        return [to_json_value(v) for v in value]
    if isinstance(value, dict):
        return {k: to_json_value(v) for k, v in value.items()}
    return value


def response(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def error_response(status, error_type, message):
    return response(status, {"error": {"type": error_type, "message": message}})


def public_record(item):
    return to_json_value({k: v for k, v in item.items() if k not in PRIVATE_FIELDS})


# 다음 페이지 위치는 record_id만 담는다. user_id는 항상 JWT에서 다시 넣는다.
def encode_cursor(last_key):
    raw = last_key["record_id"].encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor):
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        record_id = base64.urlsafe_b64decode(padded.encode()).decode()
    except (ValueError, UnicodeDecodeError):
        return None
    return record_id if RECORD_ID_RE.match(record_id) else None


def list_records(user_id, params):

    raw_limit = params.get("limit", str(DEFAULT_LIMIT))

    if not raw_limit.isdigit() or not 1 <= int(raw_limit) <= MAX_LIMIT:
        return error_response(400, "INVALID_REQUEST", f"limit은 1~{MAX_LIMIT} 사이여야 합니다.")

    query = {
        "KeyConditionExpression": Key("user_id").eq(user_id),
        "ScanIndexForward": False,  # 최신순
        "Limit": int(raw_limit),
    }

    cursor = params.get("cursor")

    if cursor:
        record_id = decode_cursor(cursor)
        if record_id is None:
            return error_response(400, "INVALID_REQUEST", "cursor가 올바르지 않습니다.")
        query["ExclusiveStartKey"] = {"user_id": user_id, "record_id": record_id}

    result = table.query(**query)
    last_key = result.get("LastEvaluatedKey")

    return response(200, {
        "records": [public_record(item) for item in result.get("Items", [])],
        "next_cursor": encode_cursor(last_key) if last_key else None,
    })


def delete_record(user_id, record_id):

    if not isinstance(record_id, str) or not RECORD_ID_RE.match(record_id):
        return error_response(400, "INVALID_REQUEST", "기록 ID가 올바르지 않습니다.")

    try:
        result = table.delete_item(
            Key={"user_id": user_id, "record_id": record_id},
            ConditionExpression="attribute_exists(record_id)",
            ReturnValues="ALL_OLD",
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return error_response(404, "RECORD_NOT_FOUND", "기록을 찾을 수 없습니다.")
        raise

    # 기록을 지우면 그 기록의 사진도 지운다 (본인 경로만).
    s3_key = result.get("Attributes", {}).get("s3_key")
    image_deleted = False

    if UPLOAD_BUCKET and isinstance(s3_key, str) and s3_key.startswith(f"uploads/{user_id}/"):
        try:
            s3.delete_object(Bucket=UPLOAD_BUCKET, Key=s3_key)
            image_deleted = True
        except (ClientError, BotoCoreError):
            logger.exception("Image delete failed")

    logger.info(json.dumps({"event": "record_deleted", "record_id": record_id,
                            "image_deleted": image_deleted}))

    return response(200, {"deleted": record_id, "image_deleted": image_deleted})


def lambda_handler(event, context):

    claims = (
        event.get("requestContext", {})
        .get("authorizer", {})
        .get("jwt", {})
        .get("claims", {})
    )

    user_id = claims.get("sub")

    if not user_id:
        return error_response(401, "UNAUTHORIZED", "로그인이 필요합니다.")

    if table is None:
        return error_response(500, "CONFIG_ERROR", "기록 테이블이 설정되지 않았습니다.")

    route = event.get("routeKey", "")

    try:
        if route == "GET /records":
            return list_records(user_id, event.get("queryStringParameters") or {})

        if route == "DELETE /records/{record_id}":
            record_id = (event.get("pathParameters") or {}).get("record_id")
            return delete_record(user_id, record_id)

    except (ClientError, BotoCoreError):
        logger.exception("Records request failed")
        return error_response(502, "STORAGE_ERROR", "기록을 처리하는 중 오류가 발생했습니다.")

    return error_response(404, "NOT_FOUND", "지원하지 않는 요청입니다.")
