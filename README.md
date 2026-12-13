# 🍽️ NutriScan
### AI-Powered Food Recognition & Nutrition Analysis

**NutriScan**은 음식 사진 한 장을 AI로 분석해 음식 종류를 판별하고, 1인분 칼로리와 영양정보를 기록하는 AWS 서버리스 서비스입니다.

웹(CloudFront)과 Android 앱에서 사진을 찍거나 고르면 결과가 영양성분표로 나오고, 기록 화면에서 사진 격자와 오늘 합계로 다시 볼 수 있습니다.

> 📌 한 장의 음식 사진으로 시작하는 간편한 영양정보 관리

---

## 📖 01. Project Overview

| 항목 | 내용 |
|---|---|
| 프로젝트명 | NutriScan |
| 프로젝트 유형 | 클라우드 컴퓨팅 기말 팀 프로젝트 |
| 개발 인원 | 2명 |
| 플랫폼 | 웹 (CloudFront) + Android 앱 (같은 코드) |
| AI 모델 | MobileNetV3-Large 전이학습, 21개 클래스 (한국 음식 20종 + 음식 아님) |
| 클라우드 | AWS 서울 리전 (ap-northeast-2) |
| 개발 방식 | AI 모델 개발 + Serverless Architecture |
| 현재 상태 | 구현 완료, AWS에 배포해 운영 중 |

### 🎯 해결하려는 문제와 사용자

- 식단 앱은 음식을 검색하고 양을 입력하는 과정이 번거로워 금방 포기하게 됩니다.
- 해외 칼로리 앱은 한국 음식을 잘 모릅니다.
- 주요 사용자: 식사 전후 휴대폰으로 칼로리와 나트륨을 바로 확인하고 기록하고 싶은 한국 사용자

---

## ✨ 02. Key Features

### 🔐 회원가입과 로그인
Amazon Cognito로 이메일 회원가입·로그인을 합니다. 모든 API 요청은 로그인 토큰(JWT)을 검증한 뒤 처리됩니다.

### 📸 사진 업로드
- 휴대폰 사진(최대 30MB)을 브라우저에서 2MB 이하 JPEG로 줄인 뒤 올립니다.
- 서버가 발급한 5분짜리 서명된 주소(S3 presigned POST)로 S3에 직접 업로드합니다. 크기와 파일 형식은 S3가 조건으로 다시 검사합니다.

### 🤖 AI 음식 판별
- SageMaker Serverless 엔드포인트의 MobileNetV3 모델이 음식을 판별하고 신뢰도와 후보 3개를 돌려줍니다.
- 음식이 아니면 `422 NOT_FOOD`, 신뢰도가 0.35 미만이면 `422 LOW_CONFIDENCE`로 거부하고 영양정보를 붙이지 않습니다.

### 🥗 1인분 영양정보
- 칼로리, 탄수화물, 단백질, 지방, 당류, 나트륨
- 식품의약품안전처 식품영양성분 DB의 값을 음식별 1인분 중량으로 환산합니다.

※ 1인분 기준 참고값이며, 사진으로 실제 먹은 양을 재지는 않습니다.

### 📋 분석 기록
- 분석 결과를 DynamoDB에 사용자별로 저장하고, 사진 격자와 오늘 합계(하루 기준치 대비 %)로 보여 줍니다.
- 기록을 지우면 S3의 사진도 함께 지웁니다.

---

## 🏗️ 03. System Architecture

![NutriScan 구성도](docs/architecture.png)

### 요청 흐름

![로그인부터 기록 보기까지 요청 순서](docs/request-flow.png)

1. **로그인**: Cognito에서 JWT를 받습니다.
2. **업로드**: Presign Lambda가 `uploads/<사용자 ID>/<uuid>` 경로로 서명된 주소를 만들고, 앱은 S3에 사진을 직접 올립니다.
3. **분석**: Analyze Lambda가 경로 소유권 확인 → S3 사진 읽기·형식 확인 → SageMaker 추론 → 모델 버전 확인 → 영양정보 조회 → 기록 저장 순서로 처리합니다.
4. **기록 보기**: Records Lambda가 내 기록만 조회하고, 본인 사진에만 15분짜리 사진 링크를 붙입니다.

### Architecture Components

| AWS 서비스 | 역할 |
|---|---|
| Amazon Cognito | 회원가입, 이메일 로그인, JWT 발급 |
| Amazon API Gateway (HTTP API) | API 경로 4개, Cognito JWT 검증 |
| AWS Lambda (Python 3.13) | Presign: 업로드 서명 · Analyze: 판별·영양·저장 · Records: 기록 조회·삭제 |
| Amazon S3 | 사용자 사진(`uploads/<사용자 ID>/`), 모델 파일, 웹 파일 |
| Amazon SageMaker (Serverless) | 음식 판별 모델 추론 |
| Amazon DynamoDB | 음식 영양정보 20종, 사용자별 분석 기록 |
| Amazon CloudFront | 웹 화면 배포, 보안 헤더(CSP) |
| Amazon CloudWatch | 구조화 로그, 지표, 대시보드, 알람 3개 |
| AWS IAM | 함수별 최소 권한 역할 |
| AWS SAM | 위 자원 전체를 `infra/template.yaml` 하나로 배포 |

### API

| 메서드 | 경로 | Lambda | 설명 |
|---|---|---|---|
| POST | `/uploads/presign` | Presign | 사진 업로드용 서명된 주소 발급 |
| POST | `/analyze` | Analyze | 업로드한 사진 분석, 결과 저장 |
| GET | `/records` | Records | 내 분석 기록 조회 (최신순, 페이지 단위) |
| DELETE | `/records/{record_id}` | Records | 기록과 사진 삭제 |

모든 응답에 `request_id`가 들어가고, 분석 응답에는 `model_version`과 `latency_ms`도 들어갑니다.

| 코드 | 의미 |
|---|---|
| 400 | 파일 형식·크기 오류, 잘못된 요청 |
| 401 | 로그인 안 됨 |
| 403 | 다른 사용자의 사진 접근 |
| 404 | 사진 또는 기록 없음 |
| 422 | 음식 아님(`NOT_FOOD`), 판별 어려움(`LOW_CONFIDENCE`) |
| 502 · 503 · 504 | AI 모델 오류 · 사용 불가 · 시간 초과 |

---

## 🛠️ 04. Tech Stack

### Frontend
- Vite + JavaScript
- AWS Amplify (Cognito 로그인)
- Capacitor (같은 웹 코드로 Android 앱 빌드)

### Backend
- Python 3.13, AWS Lambda, Boto3
- Amazon API Gateway (HTTP API)

### AI / Machine Learning
- PyTorch, MobileNetV3-Large, Transfer Learning
- Google Colab, 로컬 학습
- Amazon SageMaker (AWS PyTorch 추론 컨테이너)

### Cloud / Infrastructure
- Amazon S3, DynamoDB, Cognito, CloudFront
- AWS IAM, Amazon CloudWatch
- AWS SAM

### Development Tools
- Git / GitHub
- Visual Studio Code
- Claude Code
- Impeccable

---

## 📂 05. Project Structure

```text
NutriScan/
├── frontend/               # 웹 화면 (Vite) + Android 앱 (Capacitor)
├── backend/
│   ├── presign/            # 업로드 서명
│   ├── analyze/            # 판별·영양 조회·기록 저장
│   ├── records/            # 기록 조회·삭제
│   └── tests/              # 단위 테스트
├── ml/
│   ├── training/           # 데이터 정제·분할, 모델 학습
│   ├── inference/          # SageMaker 추론 코드, 모델 패키지
│   └── evaluation/         # 시험셋·직접 촬영 평가, 지연 측정, 임계값 비교
├── data/                   # 클래스 목록, 음식 영양정보, DynamoDB 업로드
├── infra/                  # SAM 템플릿, IAM 정책
├── scripts/                # 배포·운영 스크립트 (PowerShell)
├── docs/                   # 설계·평가 문서, 구성도
├── README.md
└── PRODUCT.md
```

---

## 👥 06. Team & Responsibilities

| 팀원 | 담당 영역 | 주요 업무 |
|---|---|---|
| 김지훈 | Cloud & Backend & App | SAM 인프라(API Gateway, Lambda 3개, DynamoDB, SageMaker Serverless), Cognito 로그인·회원가입, 업로드 서명과 사진 소유권 검사, 분석·기록 API, 웹(CloudFront)과 Android 앱, CloudWatch 대시보드·알람, 배포 스크립트, 영양 데이터(당류·나트륨) |
| 이서현 | AI & Data | AI Hub 음식 20종 + 음식 아님 데이터 정제·분할, MobileNetV3 전이학습·튜닝, 거부 임계값 τ 0.35 결정, 시험셋·직접 촬영 평가와 추론 지연 측정, 추론 코드·모델 패키지, 음식–영양정보 매핑 |
| 공동 | Frontend & Integration | 웹 UI, 통합 테스트, GitHub 관리, 문서화 |

주요 산출물: 김지훈 `infra/` `backend/` `frontend/` `scripts/` · 이서현 `ml/` `data/` `docs/ai-*.md`

---

## 📊 07. AI Quality Evaluation

목표는 **시험셋을 보기 전에** 정했고, 모델과 임계값은 검증셋으로만 고른 뒤 시험셋은 한 번만 평가했습니다.
모델: `mnv3l-c1-20261204-d7b82b40`, 거부 임계값 τ = 0.35

| 지표 | 최소 기준 (수행계획서) | 팀 목표 | 결과 | 달성 |
|---|---|---|---|---|
| Top-1 정확도 | ≥ 80% | ≥ 90% | **91.9%** | ✅ |
| Top-3 정확도 | ≥ 95% | ≥ 97% | **98.4%** | ✅ |
| Macro F1 | ≥ 0.75 | ≥ 0.90 | **0.920** | ✅ |
| 클래스별 F1 최솟값 | — | ≥ 0.80 | **0.800** (불고기) | ✅ |
| 비음식 거부율 \* | — | ≥ 90% | **100%** | ✅ |
| 정상 음식 오거부율 \* | — | ≤ 10% | **2.9%** | ✅ |
| 추론 지연 p95 (CPU 1스레드) | — | ≤ 300ms | **51.6ms** | ✅ |
| 분석 API 응답 시간 \*\* | p95 ≤ 5초 | — | **p50 0.53초 · p95 10.2초** | ❌ 미달 |

- 시험셋: AI Hub 3,094장 (학습·검증에 쓰지 않음, 1회 평가)
- \* 직접 촬영 평가셋 206장 (휴대폰으로 찍은 사진)
- \*\* 실제 배포 서비스의 분석 요청 19건 (2026-11-29 ~ 12-13, CloudWatch Logs Insights, Analyze Lambda의 `LatencyMs`). 요청이 적어 p95가 가장 느린 1건과 같습니다. 보통 요청은 0.5초 안팎이고, 느린 요청은 오래 쉰 뒤 첫 요청의 SageMaker Serverless 콜드 스타트(5~11초) 구간입니다. 개선: 실시간 엔드포인트 전환 또는 사용 시간대에 미리 깨우기.
- 한계: 메뉴 밖 한식 223장을 더한 시험셋에서는 Top-1 89.4%, 메뉴 밖 한식 거부율 71.3%입니다.

자세한 결과: [`docs/ai-final-evaluation.md`](docs/ai-final-evaluation.md) · 목표 설정: [`docs/ai-quality-target.md`](docs/ai-quality-target.md) · 임계값: [`docs/ai-rejection-threshold.md`](docs/ai-rejection-threshold.md)

---

## 🚧 08. Development Status

### 완료
- [x] 음식 20종 + 음식 아님 데이터셋 구축 (AI Hub, COCO, 메뉴 밖 한식)
- [x] 음식 클래스와 영양정보 매핑 (식약처 DB, 당류·나트륨 포함)
- [x] MobileNetV3 전이학습과 튜닝, 거부 임계값 결정
- [x] 시험셋·직접 촬영 사진 평가, 추론 지연 측정
- [x] SageMaker Serverless 엔드포인트 배포
- [x] Lambda API 3개, DynamoDB 연동, Cognito 로그인
- [x] 웹(CloudFront)과 Android 앱
- [x] CloudWatch 로그·지표·대시보드·알람, 비용 확인

### 아직 못 만든 기능과 개선 방향
- [ ] 인분 선택 (지금은 1인분 고정) → 0.5~2인분 선택
- [ ] 사진 한 장에 여러 음식 → 객체 탐지로 음식별 분리
- [ ] 메뉴 밖 한식 오인 → 후보 직접 선택 화면, 데이터 추가
- [ ] 오래 쉰 뒤 첫 요청 5~11초 (Serverless 콜드 스타트) → 실시간 엔드포인트 전환 또는 미리 깨우기
- [ ] 사진 자동 삭제 규칙 (S3 수명 주기)

---

## 🔒 09. Security & Operations

### 보안
- 모든 API는 API Gateway에서 Cognito JWT를 검증합니다.
- 업로드 경로는 서버가 JWT의 사용자 ID로 정하고, 분석할 때 다시 확인합니다. 다른 사용자 경로는 `403`입니다.
- Lambda마다 IAM 역할을 따로 두고 필요한 동작과 자원만 허용합니다 (`infra/template.yaml`).
- 사진 버킷은 퍼블릭 접근을 막고 암호화했습니다. 사진은 15분짜리 서명된 링크로만 볼 수 있습니다.
- 파일 형식은 업로드 조건(Content-Type)과 분석 시 파일 시그니처(매직 바이트)로 두 번 확인합니다.
- 모델 응답의 클래스 버전과 임계값이 서버 설정과 다르면 결과를 쓰지 않습니다.

### 운영 관찰
- 요청마다 `request_id`가 들어간 JSON 로그 한 줄과 지표(LatencyMs, SuccessCount, RejectedCount, ErrorCount)를 CloudWatch에 남깁니다.
- 대시보드 `NutriScan`
- 알람 3개: 분석 오류 5분에 3회 이상, 분석 지연 p95 20초 초과, Lambda 오류

### 비용
- 요청이 있을 때만 과금되는 서버리스 구성입니다 (Lambda, API Gateway, DynamoDB 요청량 과금, SageMaker Serverless).
- 2026-11-30 ~ 12-10 실제 사용액(크레딧 적용 전): 약 **$0.002** (AWS Cost Explorer)
- 비교: 같은 기간 다른 프로젝트에서 작은 EC2 서버(t3.micro) 1대를 계속 켜 둔 비용 약 $4.50
- 평가가 끝나면 [`docs/deploy-sagemaker.md`](docs/deploy-sagemaker.md)의 '비용과 정리' 절차로 자원을 삭제합니다.

---

## 🚀 10. Getting Started

### 필요한 도구
- AWS CLI, AWS SAM CLI (리전 `ap-northeast-2`)
- Node.js (웹 빌드), Python 3.13 (테스트)
- Android Studio (Android 앱 빌드 시)

### 테스트
백엔드 테스트는 `boto3`가 필요하고, 추론 테스트는 `torch`, `torchvision`, `Pillow`가 필요합니다.

```bash
python -m unittest discover backend/tests
python -m unittest ml/inference/test_inference.py
```

### 배포 (Windows PowerShell, 저장소 루트에서)
```powershell
# 1. 모델 업로드 + SAM으로 백엔드 전체 배포 + 실제 호출 시험
powershell -ExecutionPolicy Bypass -File scripts\deploy-model.ps1 -ModelZip "<모델 패키지 zip 경로>"

# 2. 웹 빌드 후 S3·CloudFront에 배포
powershell -ExecutionPolicy Bypass -File scripts\deploy-web.ps1
```

자세한 절차: [`docs/deploy-sagemaker.md`](docs/deploy-sagemaker.md)

### 화면 개발
```bash
cd frontend
npm install
npm run dev            # 개발 서버
npm run android:sync   # Android 프로젝트에 반영 후 Android Studio에서 빌드
```

개발 서버에서만 `?mock=true` 같은 모의 결과를 쓸 수 있습니다. 모의 결과는 실제 AI 결과가 아니며 기록에 저장되지 않습니다.

---

## 📝 11. Project Documentation

| 문서 | 내용 |
|---|---|
| [`docs/architecture.png`](docs/architecture.png) | 최종 시스템 구성도 |
| [`docs/request-flow.png`](docs/request-flow.png) | 요청 순서도 |
| [`docs/ai-final-evaluation.md`](docs/ai-final-evaluation.md) | AI 최종 평가 결과 |
| [`docs/ai-quality-target.md`](docs/ai-quality-target.md) | AI 품질 목표와 근거 |
| [`docs/ai-rejection-threshold.md`](docs/ai-rejection-threshold.md) | 거부 임계값 비교 |
| [`docs/ai-inference-contract.md`](docs/ai-inference-contract.md) | 모델 입출력 규격 |
| [`docs/records.md`](docs/records.md) | 분석 기록 저장 규칙 |
| [`docs/deploy-sagemaker.md`](docs/deploy-sagemaker.md) | 배포와 자원 정리 절차 |
| [`PRODUCT.md`](PRODUCT.md) | 제품 요구사항 |

---

**NutriScan — Making Food Recognition Simple with AI & Cloud.**
