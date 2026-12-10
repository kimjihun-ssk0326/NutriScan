# 모델 추론 입출력 규격

- 담당: AI·데이터 (모델 내부 추론) / 클라우드·백엔드 (Endpoint 배포, HTTP 변환)
- 작성일: 2026-12-02
- 상태: **초안 — 클라우드 담당 확인 필요**
- 관련 진행표: `ai-inference-contract`, `cloud-model-contract`, `cloud-analyze-flow`, `cloud-analyze-errors`
- 관련 문서: `data/classes-v1.json`, `docs/ai-quality-target.md`

## 1. 책임 구분

```
브라우저 ─▶ API Gateway ─▶ Analyze Lambda ─▶ SageMaker Endpoint (이 문서의 대상)
                              │                    └ 이미지 → food_id·confidence·거부 여부
                              ├ 사용자·request_id·S3 객체 검증
                              ├ 모델 응답 → HTTP 상태·오류 형식 변환
                              └ food_id로 FoodNutrition 조회, 기록 저장
```

| 일 | 담당 |
|---|---|
| 이미지 디코딩·전처리·추론·거부 판단 | 모델 (`ml/inference/inference.py`) |
| 모델 응답 필드와 버전 검증 | Lambda |
| HTTP 상태 코드, 한국어 오류 메시지 | Lambda |
| 영양정보 조회 (`food_id` → FoodNutrition) | Lambda |
| 사진에서 섭취량 계산 | **하지 않음** — 기준 제공량 영양정보만 제공 |

모델은 HTTP 상태나 사용자 메시지를 정하지 않는다. "이 사진은 무엇이고, 받아들일 만한가"만 답한다.

## 2. 요청 (Lambda → Endpoint)

`sagemaker-runtime` `InvokeEndpoint`

| 항목 | 값 |
|---|---|
| `ContentType` | `image/jpeg` 또는 `image/png` (presign이 허용하는 형식과 같음) |
| `Body` | S3에서 읽은 이미지 **원본 바이트** (base64·JSON으로 감싸지 않음, 최대 2 MiB) |
| `Accept` | `application/json` |
| `CustomAttributes` (선택) | `threshold=0.70` — 요청별 임계값. 없으면 기본값 사용 |

**threshold 규칙**
- 허용 범위: `0.30` 이상 `0.95` 이하, 소수 둘째 자리까지
- 범위를 벗어나거나 숫자가 아니면 `INVALID_THRESHOLD` 오류 (아래 4절)
- **기본값 τ = `0.35` (최종 모델 `mnv3l-c1-20261204-d7b82b40`, 검증셋으로 확정, `threshold_status: validated`).** 근거는 `docs/ai-model-tuning-v2.md`와 `docs/ai-final-evaluation.md`. 베이스라인 때 임시값 `0.40`의 근거는 `docs/ai-rejection-threshold.md`.

## 3. 정상 응답 (Endpoint → Lambda)

이미지를 읽을 수 있으면 받아들이든 거부하든 **항상 HTTP 200**과 아래 JSON을 돌려준다. 거부도 모델 입장에서는 정상적인 판단 결과다.

### 필드

| 필드 | 타입 | 설명 |
|---|---|---|
| `status` | `"accepted"` \| `"rejected"` | 영양정보를 붙여도 되는지 |
| `food_id` | string \| null | `accepted`일 때 음식 ID, `rejected`이면 `null` |
| `confidence` | number | 1순위 확률 (0~1, 소수 넷째 자리) |
| `reject_reason` | `null` \| `"not_food"` \| `"low_confidence"` | 거부 이유 |
| `top_k` | array | 확률이 높은 순서로 3개, `{food_id, confidence}`. `not_food`도 포함될 수 있음 |
| `threshold` | number | 이번 판단에 쓴 임계값 |
| `model_version` | string | 예: `mnv3l-c1-20261204-d7b82b40` (모델·클래스 버전·날짜·가중치 SHA-256 앞 8자리) |
| `classes_version` | string | `"v1"` — `data/classes-v1.json`의 `version` |
| `inference_ms` | number | 전처리+추론 시간 (모델 로딩·네트워크 제외) |

### 거부 규칙 (순서대로)

1. 1순위가 `not_food` → `rejected`, `reject_reason: "not_food"`
2. 1순위 확률 < `threshold` → `rejected`, `reject_reason: "low_confidence"`
3. 그 밖 → `accepted`, `food_id` = 1순위

`not_food`를 숫자 index(14)로 비교하지 않는다. 항상 `food_id` 문자열로 비교한다.

### 예시 — 받아들임

아래 세 예시는 최종 모델 패키지에 함께 보낸 샘플 이미지(`samples/`)의 예상 응답과 같은 값이다. `inference_ms`만 예시 값이다.

```json
{
  "status": "accepted",
  "food_id": "bibimbap",
  "confidence": 0.9037,
  "reject_reason": null,
  "top_k": [
    {"food_id": "bibimbap", "confidence": 0.9037},
    {"food_id": "not_food", "confidence": 0.0504},
    {"food_id": "naengmyeon", "confidence": 0.0099}
  ],
  "threshold": 0.35,
  "model_version": "mnv3l-c1-20261204-d7b82b40",
  "classes_version": "v1",
  "inference_ms": 48.3
}
```

### 예시 — 음식 아님

```json
{
  "status": "rejected",
  "food_id": null,
  "confidence": 0.9084,
  "reject_reason": "not_food",
  "top_k": [
    {"food_id": "not_food", "confidence": 0.9084},
    {"food_id": "miyeokguk", "confidence": 0.0091},
    {"food_id": "tteokbokki", "confidence": 0.0076}
  ],
  "threshold": 0.35,
  "model_version": "mnv3l-c1-20261204-d7b82b40",
  "classes_version": "v1",
  "inference_ms": 47.9
}
```

### 예시 — 확신 부족

```json
{
  "status": "rejected",
  "food_id": null,
  "confidence": 0.1694,
  "reject_reason": "low_confidence",
  "top_k": [
    {"food_id": "sundae", "confidence": 0.1694},
    {"food_id": "bulgogi", "confidence": 0.1492},
    {"food_id": "bibimbap", "confidence": 0.1015}
  ],
  "threshold": 0.35,
  "model_version": "mnv3l-c1-20261204-d7b82b40",
  "classes_version": "v1",
  "inference_ms": 49.1
}
```

`low_confidence`일 때 `top_k`로 "혹시 순대인가요?" 같은 안내를 할 수는 있지만, **사용자가 고르기 전에는 영양정보를 붙이지 않는다.**

## 4. 오류 응답 (Endpoint → Lambda)

이미지를 판단할 수 없을 때만 오류를 돌려준다. SageMaker는 모델이 2xx가 아닌 응답을 내면 Lambda 쪽 boto3에서 `ModelError`가 나며, 원래 상태는 `OriginalStatusCode`, 본문은 `OriginalMessage`로 볼 수 있다.

```json
{"error": {"type": "INVALID_IMAGE", "message": "image could not be decoded"}}
```

| 모델 상태 | `error.type` | 언제 |
|---|---|---|
| 400 | `INVALID_IMAGE` | 디코딩 실패, 잘린 파일, 빈 본문 |
| 400 | `IMAGE_TOO_LARGE` | 2 MiB 초과 또는 4천만 화소 초과 (압축 폭탄 방지) |
| 400 | `INVALID_THRESHOLD` | `CustomAttributes`의 threshold가 형식·범위 밖 |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | `ContentType`이 jpeg/png가 아님 |
| 500 | `INFERENCE_FAILED` | 그 밖의 모델 내부 오류 |

`message`는 개발자용 영어 문장이다. 사용자에게 보여 줄 한국어 메시지는 Lambda가 정한다.

## 5. Lambda의 HTTP 변환 (백엔드 제안, 확인 필요)

진행표 `cloud-analyze-errors`와 맞춘 제안이다. 최종 결정은 클라우드 담당.

| 모델 결과 | HTTP | API `error.type` |
|---|---|---|
| 200 `accepted` | 200 | — (영양정보 포함 성공) |
| 200 `rejected` + `not_food` | 422 | `NOT_FOOD` |
| 200 `rejected` + `low_confidence` | 422 | `LOW_CONFIDENCE` |
| `ModelError` 400·415 | 400 | `INVALID_FILE` |
| `ModelError` 500, 응답 필드 누락, `classes_version` 불일치 | 502 | `MODEL_ERROR` |
| Endpoint 호출 시간 초과 | 504 | `MODEL_TIMEOUT` |

- `accepted`인데 FoodNutrition에 `food_id`가 없으면 성공으로 처리하지 않는다 (데이터 누락 오류).
- 기록에는 `model_version`, `confidence`, `threshold`, `reject_reason`을 함께 저장하면 나중에 결과를 재현할 수 있다.

## 6. 전처리 (학습과 반드시 같아야 함)

`ml/training/train_baseline.ipynb`의 평가용 변환과 같다. 다르면 정확도가 떨어진다.

1. 바이트 디코딩 (Pillow)
2. **EXIF 회전 적용** (`ImageOps.exif_transpose`) — 휴대폰 사진은 회전 정보가 EXIF에만 있는 경우가 많다
3. 투명색이 있는 팔레트 이미지는 RGBA를 거쳐, 모든 이미지를 RGB로 변환
4. 짧은 변을 256px로 리사이즈 → 가운데 224×224 자르기
5. 텐서 변환 후 ImageNet 정규화: mean `[0.485, 0.456, 0.406]`, std `[0.229, 0.224, 0.225]`
6. 모델 출력에 softmax → 확률

> 학습 노트북도 2026-12-02부터 같은 순서(EXIF 회전 → RGB 변환)로 읽는다. 베이스라인(`baseline-v1`)은 EXIF 회전 없이 학습했지만, 학습 데이터 20,696장 중 회전 정보가 있는 사진은 10장뿐이라 영향은 무시할 만하다.

## 7. 모델 전달물 (`ai-handoff`)

SageMaker PyTorch 컨테이너 형식의 `model.tar.gz`:

```
model.tar.gz
├── model.pt                 # 가중치 (state_dict)
├── classes-v1.json          # index ↔ food_id
├── model-card.json          # model_version, SHA-256, 전처리, 기본 threshold, 평가 결과 요약
└── code/
    ├── inference.py         # model_fn · transform_fn
    └── requirements.txt     # 비어 있음 (torch·torchvision·Pillow는 컨테이너에 포함)
```

함께 전달: 샘플 이미지 3장(받아들임·음식 아님·확신 부족)과 각각의 예상 응답 JSON, `model.tar.gz`의 SHA-256.

**만드는 법**: Colab `runs/<run>` 폴더를 `ml/models/`에 받은 뒤

```
python ml/inference/package_model.py ml/models/<run> --threshold 0.35 --threshold-status validated
```

최종 모델은 `ml/models/v2-AB-20261204-212642`로 만들었고, 결과는 `ml/models/package/mnv3l-c1-20261204-d7b82b40/`이다 (`model.tar.gz` SHA-256 `c3d938c026643634f28f99bd582bc33fee4fe4a46066ae3fe4c8201f7e069aac`).

`model.pt` SHA-256을 `summary.json`과 대조하고, `classes-v1.json`이 `data/classes-v1.json`과 같은지 확인한 다음 `ml/models/package/<model_version>/`에 만든다. `ml/models/`는 git에 올리지 않는다.

**검증**: `python -m unittest ml/inference/test_inference.py` (`NUTRISCAN_MODEL_DIR`에 압축 푼 패키지 폴더를 주면 실제 모델로 끝까지 시험). 한 장만 돌려 보려면 `python ml/inference/inference.py <패키지 폴더> <이미지>`.

**`transform_fn`을 쓰는 이유**: SageMaker 툴킷은 예외가 나면 응답 본문에 스택 트레이스를 붙인다. 4절의 JSON 오류 본문과 상태 코드를 그대로 돌려주려고 `transform_fn`에서 요청 context로 상태를 직접 정한다. context를 넘겨주지 않는 옛 툴킷에서는 `GenericInferenceToolkitError`로 상태만 맞추고, 본문 끝에 트레이스가 붙을 수 있다. **실제 Endpoint에서 오류 응답 형태와 `CustomAttributes` 전달을 확인해야 한다** (클라우드 담당).

## 8. 확인 요청 (클라우드·백엔드)

- [ ] 요청 형식: 원본 바이트 + `CustomAttributes`의 threshold
- [ ] 응답 필드 이름과 거부 규칙
- [ ] 5절의 HTTP 변환 (특히 거부를 422로 할지)
- [ ] threshold 허용 범위 0.30~0.95, 기본값 0.35 (최종 모델 기준으로 확정)
- [ ] SageMaker PyTorch 컨테이너 버전과 인스턴스 종류 (`docs/ai-quality-target.md`의 지연 측정과 연결)
