import json
import os
import time
import uuid
import logging
from decimal import Decimal, InvalidOperation

import boto3
from botocore.config import Config
from botocore.exceptions import (
    ClientError,
    BotoCoreError,
    ConnectTimeoutError,
    ReadTimeoutError,
)
from nutrition import get_food_nutrition
from records_store import save_record

# =========================================================
# NutriScan Analyze Lambda
#
# 1. Cognito JWT 사용자 확인
# 2. S3 이미지 경로 검증
# 3. S3 이미지 읽기
# 4. 이미지 크기 / 형식 검증
# 5. SageMaker Endpoint 호출
# 6. AI 결과 검증
# 7. AI 결과를 HTTP 응답으로 변환
# 8. 모델 결과(성공·거부)를 사용자 분석 기록에 저장
#
# SageMaker Endpoint 미설정 시 기존 이미지 검증 기능 유지
# =========================================================

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3 = boto3.client("s3")

# HTTP API는 30초, Lambda는 29초에 끊긴다.
# Serverless Endpoint 콜드 스타트가 이보다 길면 504로 직접 안내한다.
SAGEMAKER_READ_TIMEOUT = int(os.environ.get("SAGEMAKER_READ_TIMEOUT", "24"))

sagemaker = boto3.client(
    "sagemaker-runtime",
    config=Config(
        connect_timeout=3,
        read_timeout=SAGEMAKER_READ_TIMEOUT,
        retries={"max_attempts": 1, "mode": "standard"}
    )
)

MAX_SIZE = 2 * 1024 * 1024

ALLOWED_TYPES = {
    "image/jpeg",
    "image/png",
}

EXPECTED_CLASSES_VERSION = "v1"

# 배포 모델 model-card.json의 default_threshold
# (mnv3l-c1-20261204-d7b82b40: 0.35, threshold_status validated)
# 실제 값은 SAM 파라미터 ModelThreshold → MODEL_THRESHOLD 환경변수로 받는다.
DEFAULT_THRESHOLD = Decimal("0.35")


# =========================================================
# 공통 응답
# =========================================================

def response(status, body):
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json"
        },
        "body": json.dumps(
            body,
            ensure_ascii=False
        )
    }


def error_response(status, error_type, message):
    return response(status, {
        "error": {
            "type": error_type,
            "message": message
        }
    })


# =========================================================
# Threshold 검증
# =========================================================

def get_threshold():

    raw = os.environ.get(
        "MODEL_THRESHOLD",
        str(DEFAULT_THRESHOLD)
    )

    try:
        threshold = Decimal(raw)
    except (InvalidOperation, TypeError):
        raise ValueError("Invalid MODEL_THRESHOLD")

    if not threshold.is_finite():
        raise ValueError("Invalid MODEL_THRESHOLD")

    if not Decimal("0.30") <= threshold <= Decimal("0.95"):
        raise ValueError("MODEL_THRESHOLD out of range")

    if threshold.as_tuple().exponent < -2:
        raise ValueError("MODEL_THRESHOLD precision exceeded")

    return threshold


# =========================================================
# SageMaker 결과 검증
# =========================================================

def validate_model_result(data):

    if not isinstance(data, dict):
        return False

    required = [
        "status",
        "food_id",
        "confidence",
        "reject_reason",
        "top_k",
        "threshold",
        "model_version",
        "classes_version",
        "inference_ms"
    ]

    if any(key not in data for key in required):
        return False

    if data["classes_version"] != EXPECTED_CLASSES_VERSION:
        return False

    if data["status"] not in ("accepted", "rejected"):
        return False

    if not isinstance(data["model_version"], str):
        return False

    if not data["model_version"]:
        return False

    if isinstance(data["confidence"], bool):
        return False

    if not isinstance(data["confidence"], (int, float)):
        return False

    if not 0 <= data["confidence"] <= 1:
        return False

    if not isinstance(data["top_k"], list):
        return False

    if len(data["top_k"]) != 3:
        return False

    for item in data["top_k"]:

        if not isinstance(item, dict):
            return False

        if not isinstance(item.get("food_id"), str):
            return False

        confidence = item.get("confidence")

        if isinstance(confidence, bool):
            return False

        if not isinstance(confidence, (int, float)):
            return False

        if not 0 <= confidence <= 1:
            return False

    if isinstance(data["threshold"], bool):
        return False

    if not isinstance(data["threshold"], (int, float)):
        return False

    if not 0.30 <= data["threshold"] <= 0.95:
        return False

    inference_ms = data["inference_ms"]

    if isinstance(inference_ms, bool):
        return False

    if not isinstance(inference_ms, (int, float)):
        return False

    if inference_ms < 0:
        return False

    if data["status"] == "accepted":

        if not isinstance(data["food_id"], str):
            return False

        if not data["food_id"]:
            return False

        if data["food_id"] == "not_food":
            return False

        if data["reject_reason"] is not None:
            return False

        if data["top_k"][0]["food_id"] != data["food_id"]:
            return False

    else:

        if data["food_id"] is not None:
            return False

        if data["reject_reason"] not in (
            "not_food",
            "low_confidence"
        ):
            return False

    return True


# =========================================================
# SageMaker 호출
# =========================================================

def invoke_model(image_bytes, content_type, endpoint_name):

    threshold = get_threshold()

    try:
        result = sagemaker.invoke_endpoint(
            EndpointName=endpoint_name,
            ContentType=content_type,
            Accept="application/json",
            CustomAttributes=f"threshold={threshold:.2f}",
            Body=image_bytes
        )

        raw_body = result["Body"].read()

        model_result = json.loads(
            raw_body.decode("utf-8")
        )

        if not validate_model_result(model_result):
            return error_response(
                502,
                "MODEL_ERROR",
                "AI 모델 응답 형식이 올바르지 않습니다."
            )

        if abs(
            model_result["threshold"] - float(threshold)
        ) > 0.0001:
            return error_response(
                502,
                "MODEL_ERROR",
                "AI 모델의 임계값이 일치하지 않습니다."
            )

        return model_result

    except sagemaker.exceptions.ModelError as error:

        original_status = error.response.get(
            "OriginalStatusCode",
            500
        )

        if original_status in (400, 415):
            return error_response(
                400,
                "INVALID_FILE",
                "AI가 이미지를 처리할 수 없습니다."
            )

        logger.exception("SageMaker model error")

        return error_response(
            502,
            "MODEL_ERROR",
            "AI 모델 처리 중 오류가 발생했습니다."
        )

    except (
        ReadTimeoutError,
        ConnectTimeoutError
    ):
        logger.exception("SageMaker timeout")

        return error_response(
            504,
            "MODEL_TIMEOUT",
            "AI 모델 응답이 늦어지고 있습니다. 잠시 후 다시 시도해 주세요."
        )

    except (
        sagemaker.exceptions.ModelNotReadyException,
        sagemaker.exceptions.ServiceUnavailable
    ):
        logger.exception("SageMaker unavailable")

        return error_response(
            503,
            "MODEL_UNAVAILABLE",
            "AI 모델을 사용할 수 없습니다."
        )

    except (
        ClientError,
        BotoCoreError
    ):
        logger.exception("SageMaker request failed")

        return error_response(
            502,
            "MODEL_ERROR",
            "AI 모델 연결 중 오류가 발생했습니다."
        )

    except (
        ValueError,
        UnicodeDecodeError,
        KeyError,
        TypeError
    ):
        logger.exception("Invalid model response")

        return error_response(
            502,
            "MODEL_ERROR",
            "AI 모델 응답을 확인할 수 없습니다."
        )


# =========================================================
# 구조화 로그 + CloudWatch 사용자 정의 지표 (Embedded Metric Format)
#
# 모든 요청이 한 줄씩 남는다: request_id, http_status, error_type,
# latency_ms, model_version ... → Logs Insights로 요청 추적
# 같은 줄의 _aws 블록이 NutriScan 네임스페이스 지표가 된다
# (PutMetricData 권한·추가 API 호출 없이 로그에서 지표 생성).
# =========================================================

METRIC_NAMESPACE = "NutriScan"


def outcome_of(http_status):
    if http_status == 200:
        return "success"
    if http_status == 422:
        return "rejected"   # 모델이 정상 동작해 거부한 결과
    if http_status < 500:
        return "client_error"
    return "server_error"


def log_analysis(request_id, http_status, latency_ms, model_result=None,
                 error_type=None, record_id=None):

    outcome = outcome_of(http_status)

    record = {
        "event": "analysis",
        "request_id": request_id,
        "http_status": http_status,
        "outcome": outcome,
        "error_type": error_type,
        "latency_ms": latency_ms,
        "record_id": record_id,
    }

    if isinstance(model_result, dict):
        record.update({
            "model_status": model_result.get("status"),
            "food_id": model_result.get("food_id"),
            "confidence": model_result.get("confidence"),
            "reject_reason": model_result.get("reject_reason"),
            "threshold": model_result.get("threshold"),
            "model_version": model_result.get("model_version"),
            "inference_ms": model_result.get("inference_ms"),
        })

    record.update({
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [{
                "Namespace": METRIC_NAMESPACE,
                "Dimensions": [["Service"]],
                "Metrics": [
                    {"Name": "LatencyMs", "Unit": "Milliseconds"},
                    {"Name": "SuccessCount", "Unit": "Count"},
                    {"Name": "RejectedCount", "Unit": "Count"},
                    {"Name": "ErrorCount", "Unit": "Count"},
                ],
            }],
        },
        "Service": "Analyze",
        "LatencyMs": latency_ms,
        "SuccessCount": 1 if outcome == "success" else 0,
        "RejectedCount": 1 if outcome == "rejected" else 0,
        "ErrorCount": 1 if outcome in ("client_error", "server_error") else 0,
    })

    # EMF는 로그 한 줄이 JSON 그 자체여야 하므로 logger 대신 print
    print(json.dumps(record, ensure_ascii=False))


# =========================================================
# 분석 기록 저장
# =========================================================

def store_record(user_id, request_id, s3_key, model_result, nutrition=None):
    try:
        return save_record(user_id, request_id, s3_key, model_result, nutrition)
    except (ClientError, BotoCoreError):
        logger.exception("Record save failed")
        return None


# =========================================================
# Lambda Handler
# =========================================================

def lambda_handler(event, context):
    """
    모든 응답에 request_id와 latency_ms를 붙이고, 모든 요청을 로그로 남긴다.
    실제 처리는 handle_request가 한다.
    """

    request_id = str(uuid.uuid4())
    started = time.perf_counter()
    trace = {}

    try:
        result = handle_request(event, request_id, trace)
    except Exception:
        logger.exception("Unhandled error")
        result = error_response(500, "INTERNAL_ERROR", "서버 내부 오류가 발생했습니다.")

    latency_ms = round((time.perf_counter() - started) * 1000, 1)

    body = json.loads(result["body"])
    body["request_id"] = request_id
    body["latency_ms"] = latency_ms
    result["body"] = json.dumps(body, ensure_ascii=False)

    log_analysis(
        request_id,
        result["statusCode"],
        latency_ms,
        model_result=trace.get("model_result"),
        error_type=(body.get("error") or {}).get("type"),
        record_id=trace.get("record_id"),
    )

    return result


def handle_request(event, request_id, trace):

    # -----------------------------------------------------
    # 1. Cognito 인증 사용자 확인
    # -----------------------------------------------------

    claims = (
        event.get("requestContext", {})
        .get("authorizer", {})
        .get("jwt", {})
        .get("claims", {})
    )

    user_id = claims.get("sub")

    if not user_id:
        return error_response(
            401,
            "UNAUTHORIZED",
            "로그인이 필요합니다."
        )

    # -----------------------------------------------------
    # 2. 요청 데이터 확인
    # -----------------------------------------------------

    try:
        body = json.loads(
            event.get("body") or "{}"
        )

    except (ValueError, TypeError):
        return error_response(
            400,
            "INVALID_REQUEST",
            "잘못된 JSON 요청입니다."
        )

    if not isinstance(body, dict):
        return error_response(
            400,
            "INVALID_REQUEST",
            "요청 형식이 올바르지 않습니다."
        )

    s3_key = body.get("s3_key")

    if not isinstance(s3_key, str) or not s3_key:
        return error_response(
            400,
            "INVALID_REQUEST",
            "이미지 경로가 필요합니다."
        )

    # -----------------------------------------------------
    # 3. 사용자별 S3 접근 제한
    # -----------------------------------------------------

    expected_prefix = f"uploads/{user_id}/"

    if not s3_key.startswith(expected_prefix):
        return error_response(
            403,
            "FORBIDDEN",
            "해당 이미지에 접근할 권한이 없습니다."
        )

    # -----------------------------------------------------
    # 4. S3 버킷 설정
    # -----------------------------------------------------

    bucket = os.environ.get("UPLOAD_BUCKET")

    if not bucket:
        return error_response(
            500,
            "CONFIG_ERROR",
            "S3 버킷이 설정되지 않았습니다."
        )

    # -----------------------------------------------------
    # 5. S3 이미지 읽기
    # -----------------------------------------------------

    try:

        obj = s3.get_object(
            Bucket=bucket,
            Key=s3_key
        )

        image_bytes = obj["Body"].read(
            MAX_SIZE + 1
        )

        content_type = obj.get(
            "ContentType",
            ""
        )

    except ClientError as error:

        error_code = error.response.get(
            "Error", {}
        ).get("Code", "")

        if error_code in (
            "NoSuchKey",
            "404",
            "NotFound"
        ):
            return error_response(
                404,
                "IMAGE_NOT_FOUND",
                "이미지를 찾을 수 없습니다."
            )

        logger.exception("S3 read failed")

        return error_response(
            502,
            "STORAGE_ERROR",
            "이미지를 읽는 중 오류가 발생했습니다."
        )

    # -----------------------------------------------------
    # 6. 이미지 크기 검증
    # -----------------------------------------------------

    if not image_bytes or len(image_bytes) > MAX_SIZE:
        return error_response(
            400,
            "INVALID_FILE",
            "이미지 크기가 올바르지 않습니다."
        )

    # -----------------------------------------------------
    # 7. Content-Type 검증
    # -----------------------------------------------------

    if content_type not in ALLOWED_TYPES:
        return error_response(
            400,
            "INVALID_FILE",
            "JPEG 또는 PNG 이미지만 지원합니다."
        )

    # -----------------------------------------------------
    # 8. 실제 파일 헤더 검증
    # -----------------------------------------------------

    is_jpeg = (
        content_type == "image/jpeg"
        and image_bytes.startswith(
            b"\xff\xd8\xff"
        )
    )

    is_png = (
        content_type == "image/png"
        and image_bytes.startswith(
            b"\x89PNG\r\n\x1a\n"
        )
    )

    if not (is_jpeg or is_png):
        return error_response(
            400,
            "INVALID_FILE",
            "이미지 파일 형식이 올바르지 않습니다."
        )

    # -----------------------------------------------------
    # 9. SageMaker Endpoint 확인
    # -----------------------------------------------------

    endpoint_name = os.environ.get(
        "SAGEMAKER_ENDPOINT_NAME",
        ""
    ).strip()

    # Endpoint가 준비되지 않은 경우
    # 기존 이미지 검증 기능 유지

    if not endpoint_name:

        return response(200, {
            "status": "image_validated",
            "s3_key": s3_key,
            "content_type": content_type,
            "image_size": len(image_bytes),
            "message": (
                "이미지 검증 완료. "
                "AI 추론은 아직 연결되지 않았습니다."
            )
        })

    # -----------------------------------------------------
    # 10. SageMaker AI 추론
    # -----------------------------------------------------

    try:
        model_result = invoke_model(
            image_bytes,
            content_type,
            endpoint_name
        )

    except ValueError:
        logger.exception("Invalid threshold configuration")

        return error_response(
            500,
            "CONFIG_ERROR",
            "AI 임계값 설정이 올바르지 않습니다."
        )

    # 오류 발생 시 이미 HTTP 응답 형식으로 반환됨

    if "statusCode" in model_result:
        return model_result

    trace["model_result"] = model_result

    # -----------------------------------------------------
    # 11. AI 거부 결과 처리
    # -----------------------------------------------------

    if model_result["status"] == "rejected":

        reject_reason = model_result["reject_reason"]

        # 거부도 모델이 낸 결과이므로 상태와 함께 기록한다 (합계에는 넣지 않음)
        record_id = store_record(user_id, request_id, s3_key, model_result)
        trace["record_id"] = record_id

        messages = {
            "not_food": ("NOT_FOOD", "음식 사진이 아닙니다."),
            "low_confidence": ("LOW_CONFIDENCE", "음식을 정확하게 판단하기 어렵습니다."),
        }
        error_type, message = messages[reject_reason]

        return response(422, {
            "error": {
                "type": error_type,
                "message": message
            },
            "record_id": record_id,
            "record_saved": record_id is not None,
            "model_result": model_result
        })

    # -----------------------------------------------------
    # 12. AI 분류 성공
    # -----------------------------------------------------

    # DynamoDB에서 음식 영양정보 조회
    food_id = model_result["food_id"]

    try:
        nutrition = get_food_nutrition(food_id)

    except ClientError:
        logger.exception("DynamoDB lookup failed")

        return error_response(
            502,
            "NUTRITION_ERROR",
            "영양정보 조회 중 오류가 발생했습니다."
        )

    if nutrition is None:
        return error_response(
            502,
            "NUTRITION_NOT_FOUND",
            "해당 음식의 영양정보가 등록되지 않았습니다."
        )

    # -----------------------------------------------------
    # 13. 분석 기록 저장
    # 실제 모델 결과만 저장한다 (모의·image_validated는 저장하지 않음).
    # 저장에 실패해도 분석 결과는 그대로 돌려주고 record_saved로 알린다.
    # -----------------------------------------------------

    record_id = store_record(user_id, request_id, s3_key, model_result, nutrition)
    trace["record_id"] = record_id

    # 최종 분석 결과
    return response(200, {
        "status": "success",
        "record_id": record_id,
        "record_saved": record_id is not None,
        "food_id": food_id,
        "confidence": model_result["confidence"],
        "top_k": model_result["top_k"],
        "model_version": model_result["model_version"],
        "classes_version": model_result["classes_version"],
        "threshold": model_result["threshold"],
        "nutrition": nutrition
    })