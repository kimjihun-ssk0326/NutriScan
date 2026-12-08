# SageMaker 모델 배포와 E2E 연결 절차

- 담당: 클라우드·백엔드 (김지훈) / 모델 전달 (이서현)
- 작성일: 2026-12-08
- 관련 문서: `docs/ai-inference-contract.md` (입출력 계약), `docs/ai-rejection-threshold.md` (τ 비교 방법)
- 배포 대상 모델: `mnv3l-c1-20261204-d7b82b40` (run `v2-AB`, τ 0.35 validated)
- 명령은 Windows PowerShell 기준, 저장소 루트(`C:\Users\kimji\Documents\NutriScan`)에서 실행

## 빠른 방법: 스크립트 한 번에

아래 3~7단계(업로드, 수명 주기 확인, 빌드, 배포, Endpoint·Lambda 시험)를 `scripts/deploy-model.ps1`이 차례로 실행한다. 배포 직전에 SAM이 바뀔 자원 목록을 보여 주고 `y`를 입력해야 요금이 생기는 단계로 넘어간다.

```powershell
cd C:\Users\kimji\Documents\NutriScan
git fetch origin
git switch feature/sagemaker-integration
git pull
powershell -ExecutionPolicy Bypass -File scripts\deploy-model.ps1 -ModelZip "C:\경로\nutriscan-model-mnv3l-c1-20261204-d7b82b40.zip"
```

- 배포 없이 시험만 다시: 같은 명령 끝에 `-TestOnly`
- 실패하면 빨간 `실패:` 줄에서 멈춘다. 화면 전체를 복사해 보고한다.
- 9단계는 로그인 없이 Analyze Lambda를 직접 호출한다 (`uploads/e2e-test-<시각>/`에 샘플 사진을 올렸다가 끝나면 지움). 브라우저 로그인 경로는 7단계에서 따로 확인한다.

## 0. 지금 상태

| 단계 | 상태 |
|---|---|
| 추론 코드 `ml/inference/inference.py` | 완료 (dev 병합, PR #3) |
| Lambda ↔ 모델 계약 검증 `backend/tests/test_analyze.py` | 완료 (AWS 없이 실행) |
| SAM 템플릿의 SageMaker Model·Endpoint·권한 | 완료 (`ModelDataUrl`을 넘길 때만 생성) |
| 학습된 가중치 `model.tar.gz` | 전달됨 (2026-12-08, 아래 '모델 확인 결과') |
| S3 업로드, 배포, 실제 사진 E2E | 미실행 |

## 모델 확인 결과 — `mnv3l-c1-20261204-d7b82b40` (AWS 미사용, 2026-12-08)

| 항목 | 결과 |
|---|---|
| `model.tar.gz` SHA-256 | `c3d938c026643634f28f99bd582bc33fee4fe4a46066ae3fe4c8201f7e069aac` (`.sha256` 파일과 일치) |
| `model.pt` SHA-256 | `d7b82b40…a89ed` (`model-card.json`과 일치) |
| `code/inference.py` | 저장소 `ml/inference/inference.py`와 동일 |
| `classes-v1.json` | 저장소 `data/classes-v1.json`과 내용 동일 |
| 검증셋 성능 (모델 카드) | Accuracy 90.56%, Macro F1 0.910, 시험셋 미평가 |
| 기본 임계값 | 0.35 (`threshold_status: validated`) |
| `ml/inference/test_inference.py` | 22개 모두 통과 (실제 모델 시험 4개 포함, 샘플 3장 예상값 일치) |
| 사진 → `inference.py` → Analyze handler → 영양정보 | 비빔밥 사진 200 `success` 비빔밥 100g 142kcal (신뢰도 0.9037) · 비음식 사진 422 `NOT_FOOD` · 애매한 사진 422 `LOW_CONFIDENCE` |
| CPU 추론 지연 (4코어, torch 2.15, 100회) | 모델 로딩 95ms, 전처리+추론 p50 17.6ms, p95 22.3ms — SageMaker 인스턴스에서 다시 잴 것 |

`ModelDataUrl`이 비어 있으면 지금과 똑같이 배포된다 (SageMaker 자원 없음, `/analyze`는 `image_validated`).

## 1. 모델 패키지 만들기 (이서현)

Colab `MyDrive/NutriScan/runs/baseline-v1-<날짜-시각>/` 폴더(`model.pt`, `summary.json`, `classes-v1.json`)를 `ml/models/`에 내려받은 뒤:

```powershell
python ml/inference/package_model.py ml/models/<run 폴더> --threshold <검증한 τ> --threshold-status validated
```

`ml/models/package/<model_version>/`에 생기는 세 파일을 김지훈에게 전달한다 (git에 올리지 않음).

- `model.tar.gz`
- `model.tar.gz.sha256`
- `model-card.json`

## 2. 로컬에서 실제 모델 확인 (AWS 비용 없음)

Python에 `torch`, `torchvision`, `Pillow`, `boto3`가 있어야 한다.

```powershell
$v = "mnv3l-c1-20261204-d7b82b40"
$pkg = "ml\models\package\$v"
New-Item -ItemType Directory -Force "$pkg\extracted" | Out-Null
tar -xzf "$pkg\model.tar.gz" -C "$pkg\extracted"

# 패키지 해시 확인: 두 값이 같아야 한다
(Get-FileHash "$pkg\model.tar.gz" -Algorithm SHA256).Hash.ToLower()
Get-Content "$pkg\model.tar.gz.sha256"

# 추론 코드 시험 22개 (실제 모델 시험 4개 포함)
$env:NUTRISCAN_MODEL_DIR = "$pkg\extracted"
python -m unittest ml/inference/test_inference.py

# 음식 사진 한 장을 추론 코드 → Analyze Lambda → 영양정보까지
$env:NUTRISCAN_TEST_IMAGE = "C:\경로\비빔밥.jpg"   # 2MiB 이하 JPG
python -m unittest backend.tests.test_analyze -v
```

`[real model] HTTP 200`과 `nutrition`이 출력되면 통과. 음식이 아닌 사진이면 `422 NOT_FOOD`가 정상이다.

## 3. 모델을 S3에 올리기

```powershell
aws s3 cp "$pkg\model.tar.gz" "s3://nutriscan-uploads-seoul-269ccea90d75/models/$v/model.tar.gz" --region ap-northeast-2
aws s3 ls "s3://nutriscan-uploads-seoul-269ccea90d75/models/$v/" --region ap-northeast-2
```

버킷 수명 주기 규칙이 `uploads/`만 지우는지 확인한다 (`models/`가 지워지면 Endpoint를 다시 만들 수 없다).

```powershell
aws s3api get-bucket-lifecycle-configuration --bucket nutriscan-uploads-seoul-269ccea90d75
```

## 4. 배포 전 점검

```powershell
# Serverless Endpoint 할당량 (0이면 배포 실패)
aws service-quotas list-service-quotas --service-code sagemaker --region ap-northeast-2 `
  --query "Quotas[?contains(QuotaName, 'serverless')].[QuotaName,Value]" --output table

# 추론 컨테이너 이미지 (PyTorch 2.6 CPU, AWS 공개 이미지)
aws ecr describe-images --registry-id 763104351884 --repository-name pytorch-inference `
  --image-ids imageTag=2.6.0-cpu-py312-ubuntu22.04-sagemaker --region ap-northeast-2 --query "imageDetails[0].imagePushedAt"
```

## 5. 배포 — 먼저 변경 내용만 확인

```powershell
sam build -t infra/template.yaml
sam deploy --stack-name NutriScan-Backend --region ap-northeast-2 `
  --capabilities CAPABILITY_IAM CAPABILITY_NAMED_IAM --resolve-s3 `
  --parameter-overrides "ModelDataUrl=s3://nutriscan-uploads-seoul-269ccea90d75/models/$v/model.tar.gz" "ModelVersion=$v" `
  --no-execute-changeset
```

변경 목록에 아래만 있어야 한다.

| 자원 | 변경 |
|---|---|
| `SageMakerExecutionRole` (`nutriscan-sagemaker-execution-role`) | Add |
| `FoodClassifierModel`, `FoodClassifierEndpointConfig`, `ModelEndpoint` | Add |
| `AnalyzeFunction` (환경변수·권한·Timeout 29초), 그 역할 | Modify |

확인 후 같은 명령에서 `--no-execute-changeset`을 빼고 실행한다. Endpoint 생성에 몇 분 걸린다.

```powershell
aws sagemaker describe-endpoint --endpoint-name nutriscan-food-classifier --region ap-northeast-2 --query EndpointStatus
```

`InService`가 되면 다음으로.

## 6. Endpoint 단독 시험

```powershell
aws sagemaker-runtime invoke-endpoint --endpoint-name nutriscan-food-classifier --region ap-northeast-2 `
  --content-type image/jpeg --accept application/json --custom-attributes "threshold=0.35" `
  --body fileb://C:\경로\비빔밥.jpg out.json
Get-Content out.json
```

`threshold`가 `0.35`로 돌아와야 한다 (`CustomAttributes` 전달 확인). 첫 호출은 콜드 스타트라 느리다. 2단계 로컬 결과와 `food_id`·`confidence`가 같은지 대조한다.

## 7. 실제 사진 E2E

```powershell
cd frontend; npm run dev
```

`http://localhost:5173` (주소에 `?mock` 없이) → 로그인 → 음식 사진 업로드 → 결과 카드에 음식 이름·영양정보·출처·모델 버전이 나오면 완료. 로그 확인:

```powershell
aws logs tail /aws/lambda/NutriScan-Analyze --since 15m --region ap-northeast-2 | Select-String '"event": "analysis"'
```

증빙으로 결과 화면, 6단계 `out.json`, 로그 한 줄을 캡처한다.

## 비용과 정리

- **Serverless (기본값)**: 요청을 처리한 시간과 데이터 양만큼 과금되고, 요청이 없을 때는 컴퓨팅 요금이 없다. 대신 한동안 안 쓰면 첫 요청이 느리다. 30초를 넘기면 화면에 "AI 모델 응답이 늦어지고 있습니다"(504)가 나오고, 다시 시도하면 된다.
- **Realtime (발표 당일만)**: `--parameter-overrides`에 `EndpointType=realtime`을 더하면 `ml.m5.large` 1대가 계속 켜져 시간당 과금된다. 발표가 끝나면 바로 serverless로 되돌리거나 삭제한다.
- **삭제**: `ModelDataUrl`을 빈 값으로 다시 배포하면 Endpoint·Model·실행 역할이 지워지고 Lambda는 `image_validated`로 돌아간다.

```powershell
sam deploy --stack-name NutriScan-Backend --region ap-northeast-2 --capabilities CAPABILITY_IAM CAPABILITY_NAMED_IAM --resolve-s3 --parameter-overrides "ModelDataUrl="
```
