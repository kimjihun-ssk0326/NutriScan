# 분석 기록 ("내가 먹은 음식")

사진을 분석할 때마다 실제 AI 결과를 사용자별로 저장하고, 같은 요청의 결과를 나중에 다시 확인할 수 있게 한다.
화면에서는 "내가 먹은 음식" 목록과 오늘 합계(칼로리, 탄수화물, 단백질, 지방)로 보인다.

## 저장 대상

| 분석 결과 | HTTP | 기록 | 오늘 합계 |
|---|---|---|---|
| AI가 음식으로 판단 (`accepted`) | 200 | `status: success`, 영양정보 포함 | 포함 |
| 음식 아님 (`not_food`) | 422 | `status: not_food`, 후보만 | 제외 |
| 확신 부족 (`low_confidence`) | 422 | `status: low_confidence`, 후보만 | 제외 |
| 입력 오류, 권한 오류, 모델 오류·지연 (400/401/403/404/5xx) | 4xx/5xx | 저장 안 함 | 해당 없음 |

- 저장하지 않는 오류는 CloudWatch Logs에 `request_id`, `error_type`과 함께 한 줄씩 남는다.
- 개발용 모의 결과(`?mock=`)와 Endpoint가 없을 때의 `image_validated`는 저장하지 않는다. 실제 모델 결과만 저장한다.
- 기록 저장이 실패해도 분석 결과는 그대로 보여 준다. 이때 응답은 `record_saved: false`이다.

## 테이블 `NutriScan-AnalysisRecords`

| 키 | 값 | 이유 |
|---|---|---|
| PK `user_id` | Cognito `sub` | 사용자별로 나눠 저장하고, 본인 기록만 조회 |
| SK `record_id` | `<13자리 epoch ms>-<8자리 hex>` | 문자열 순서가 곧 시간 순서라 최신순 조회가 쉽다. URL에 그대로 쓸 수 있다 |

- 요금은 요청한 만큼만 낸다 (`PAY_PER_REQUEST`).
- 저장 시 암호화한다 (SSE).
- `DeletionPolicy: Retain`이라 스택을 지워도 사용자 데이터가 함께 사라지지 않는다. 정리 절차는 맨 아래에 있다.

예시 레코드 (`success`):

```json
{
  "user_id": "<cognito sub>",
  "record_id": "1765190400000-3fa2b1c9",
  "created_at": "2026-12-08T10:40:00Z",
  "request_id": "6f1c…",
  "s3_key": "uploads/<cognito sub>/<uuid>.jpg",
  "status": "success",
  "food_id": "kimchi_jjigae",
  "name_ko": "김치찌개",
  "confidence": 0.9694,
  "top_k": [{"food_id": "kimchi_jjigae", "confidence": 0.9694}, …],
  "threshold": 0.35,
  "model_version": "mnv3l-c1-20261204-d7b82b40",
  "classes_version": "v1",
  "nutrition": {"basis": "100g", "kcal": 61, "carbs_g": 2.98, "protein_g": 3.77, "fat_g": 3.75,
                "nutrition_source": "…K-FCDB…", "data_version": "…"}
}
```

`request_id`, `s3_key`, `model_version`을 함께 남긴다. 그래서 한 기록에서 입력 사진, 요청 로그(CloudWatch), 결과를 만든 모델까지 거슬러 올라갈 수 있다.

## API

모든 요청에는 `Authorization: Bearer <Cognito ID 토큰>`이 필요하다. 사용자는 토큰의 `sub`로만 구분하므로 다른 사람의 기록은 조회할 수도, 지울 수도 없다.

| 메서드 | 경로 | 설명 | 성공 | 오류 |
|---|---|---|---|---|
| GET | `/records?limit=1~50&cursor=` | 내 기록을 최신순으로 조회 | 200 `{records, next_cursor}` | 400 `INVALID_REQUEST`, 401, 502 `STORAGE_ERROR` |
| DELETE | `/records/{record_id}` | 기록 1건과 그 사진을 삭제 | 200 `{deleted, image_deleted}` | 400 `INVALID_REQUEST`, 404 `RECORD_NOT_FOUND`, 401, 502 |

- 응답에는 `user_id`와 `s3_key`를 넣지 않는다.
- `next_cursor`가 있으면 그 값을 `cursor`로 넘겨 다음 페이지를 받는다.

`POST /analyze` 응답에는 다음 값이 추가되었다.
- `request_id`, `latency_ms`: 모든 응답에 들어간다.
- `record_id`, `record_saved`: 200·422 응답에 들어간다.

## 권한 (최소 권한)

| 실행 역할 | Action | Resource |
|---|---|---|
| Analyze Lambda | `dynamodb:PutItem` | 기록 테이블 |
| Records Lambda | `dynamodb:Query`, `dynamodb:DeleteItem` | 기록 테이블 |
| Records Lambda | `s3:DeleteObject` | `uploads/*` (코드에서 `uploads/<본인 sub>/`인지 다시 확인) |

## 로그와 지표

Analyze Lambda는 요청마다 JSON 한 줄을 남긴다. 들어가는 값은 `request_id`, `http_status`, `outcome`, `error_type`, `latency_ms`, `model_version`, `record_id`이다.

같은 줄은 CloudWatch Embedded Metric Format으로도 쓰인다. 그래서 `NutriScan` 네임스페이스에 다음 지표가 따로 API를 호출하지 않아도 생긴다.

| 지표 | 단위 |
|---|---|
| `LatencyMs` | 밀리초 |
| `SuccessCount` | 건수 |
| `RejectedCount` | 건수 |
| `ErrorCount` | 건수 |

요청 하나를 추적하는 Logs Insights 쿼리 (`/aws/lambda/NutriScan-Analyze`):

```
fields @timestamp, request_id, http_status, outcome, error_type, latency_ms, food_id, model_version
| filter event = "analysis"
| sort @timestamp desc
| limit 20
```

## 정리 (발표 후)

1. 화면에서 기록을 지우면 사진도 같이 지워진다.
2. 테이블 전체를 지우려면 스택과 별도로 아래 명령을 실행한다 (`Retain`이라 스택을 지워도 남는다):

   ```powershell
   aws dynamodb delete-table --table-name NutriScan-AnalysisRecords --region ap-northeast-2
   ```
