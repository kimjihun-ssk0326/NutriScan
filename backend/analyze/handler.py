import json
import os
import uuid

import boto3
from botocore.exceptions import ClientError

s3 = boto3.client("s3")

MAX_SIZE = 2 * 1024 * 1024

ALLOWED_TYPES = {
    "image/jpeg",
    "image/png",
}


def response(status, body):
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json"
        },
        "body": json.dumps(body, ensure_ascii=False)
    }


def lambda_handler(event, context):

    request_id = str(uuid.uuid4())

    # 1. Cognito 인증 사용자 확인
    claims = (
        event.get("requestContext", {})
        .get("authorizer", {})
        .get("jwt", {})
        .get("claims", {})
    )

    user_id = claims.get("sub")

    if not user_id:
        return response(401, {
            "error": {
                "type": "UNAUTHORIZED",
                "message": "로그인이 필요합니다."
            }
        })

    # 2. 요청 데이터 확인
    try:
        body = json.loads(event.get("body") or "{}")
    except (ValueError, TypeError):
        return response(400, {
            "error": {
                "type": "INVALID_REQUEST",
                "message": "잘못된 요청입니다."
            }
        })

    if not isinstance(body, dict):
        return response(400, {
            "error": {
                "type": "INVALID_REQUEST",
                "message": "요청 형식이 올바르지 않습니다."
            }
        })

    s3_key = body.get("s3_key")

    if not isinstance(s3_key, str) or not s3_key:
        return response(400, {
            "error": {
                "type": "INVALID_REQUEST",
                "message": "이미지 경로가 필요합니다."
            }
        })

    # 3. 사용자별 이미지 접근 제한
    expected_prefix = f"uploads/{user_id}/"

    if not s3_key.startswith(expected_prefix):
        return response(403, {
            "error": {
                "type": "FORBIDDEN",
                "message": "해당 이미지에 접근할 권한이 없습니다."
            }
        })

    # 4. S3 버킷 확인
    bucket = os.environ.get("UPLOAD_BUCKET")

    if not bucket:
        return response(500, {
            "error": {
                "type": "CONFIG_ERROR",
                "message": "서버 설정 오류가 발생했습니다."
            }
        })

    # 5. S3 이미지 읽기
    try:
        obj = s3.get_object(
            Bucket=bucket,
            Key=s3_key
        )

        image_bytes = obj["Body"].read(MAX_SIZE + 1)
        content_type = obj.get("ContentType", "")

    except ClientError as error:
        error_code = error.response.get(
            "Error", {}
        ).get("Code", "")

        if error_code in ("NoSuchKey", "404"):
            return response(404, {
                "error": {
                    "type": "IMAGE_NOT_FOUND",
                    "message": "이미지를 찾을 수 없습니다."
                }
            })

        return response(502, {
            "error": {
                "type": "STORAGE_ERROR",
                "message": "이미지를 읽는 중 오류가 발생했습니다."
            }
        })

    # 6. 이미지 크기 검증
    if not image_bytes or len(image_bytes) > MAX_SIZE:
        return response(400, {
            "error": {
                "type": "INVALID_FILE",
                "message": "이미지 크기가 올바르지 않습니다."
            }
        })

    # 7. 이미지 형식 검증
    if content_type not in ALLOWED_TYPES:
        return response(400, {
            "error": {
                "type": "INVALID_FILE",
                "message": "JPEG 또는 PNG 이미지만 지원합니다."
            }
        })

    # 8. 이미지 기본 헤더 검사
    is_jpeg = (
        content_type == "image/jpeg"
        and image_bytes.startswith(b"\xff\xd8\xff")
    )

    is_png = (
        content_type == "image/png"
        and image_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    )

    if not (is_jpeg or is_png):
        return response(400, {
            "error": {
                "type": "INVALID_FILE",
                "message": "이미지 파일 형식이 올바르지 않습니다."
            }
        })

    # 9. SageMaker 연동 전 임시 응답
    return response(200, {
        "status": "image_validated",
        "request_id": request_id,
        "s3_key": s3_key,
        "content_type": content_type,
        "image_size": len(image_bytes),
        "message": "이미지 검증 완료. AI 추론은 아직 연결되지 않았습니다."
    })