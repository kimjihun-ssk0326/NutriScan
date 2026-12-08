# 최종 모델 평가 결과

- 담당: AI·데이터
- 작성일: 2026-12-06
- 상태: **확정 — 시험셋 1회 평가 완료**
- 관련 진행표: `ai-model-tuning`, `ai-final-evaluation`, `ai-latency-measurement`
- 관련 문서: `docs/ai-quality-target.md` (목표), `docs/ai-model-tuning-v2.md` (모델 선택 근거)

## 최종 모델

| 항목 | 값 |
|---|---|
| 모델 버전 | `mnv3l-c1-20261204-d7b82b40` (실험명 A+B) |
| 구조 | MobileNetV3-Large, ImageNet 사전학습, 21개 클래스 (음식 20 + not_food) |
| 학습 데이터 | split-v2: AI Hub 음식 20종 + not_food (COCO 500장 + AI Hub 미지원 한식 1,040장) |
| 학습 | 분류기 3 epoch + 전체 미세조정 15 epoch, label smoothing 0.1, 최고점은 미세조정 10 epoch |
| 거부 임계값 τ | **0.35** (검증셋으로 결정, `threshold_status: validated`) |
| 가중치 SHA-256 | `d7b82b40b302a764e697ea17add4bbbcfc4bd1834eff414ed…` (전체 값은 `model-card.json`) |

모델과 τ는 **시험셋을 보기 전에** 검증셋으로 확정했다. 시험셋은 2026-12-06에 한 번만 평가했다. 원시 예측과 지표는 `ml/evaluation/results/mnv3l-c1-20261204-d7b82b40/test/`에 있다.

## 1. 분류 성능 — 시험셋 (거부 적용 전)

품질 목표는 split-v1 시험셋 3,094장을 기준으로 정했다. split-v2 시험셋은 여기에 미지원 한식 223장(not_food)을 더한 것이라 두 범위를 모두 적는다.

| 지표 | 최소 기준 | 목표 | **split-v1 시험셋 (3,094장)** | split-v2 시험셋 (3,317장) |
|---|---|---|---|---|
| Top-1 Accuracy | ≥ 80% | ≥ 90% | **91.9%** ✓ | 89.4% |
| Top-3 Accuracy | ≥ 95% | ≥ 97% | **98.4%** ✓ | 97.1% |
| Macro F1 | ≥ 0.75 | ≥ 0.90 | **0.920** ✓ | 0.901 |
| 클래스별 F1 최솟값 | — | ≥ 0.80 | **0.800** (bulgogi) ✓ 경계 | 0.781 (bulgogi) |

- split-v1 시험셋 기준으로 **모든 분류 목표를 달성**했다. 불고기 F1은 목표선과 같은 값이다 (98/118 맞힘, 오답 29장).
- split-v2 시험셋에서는 Top-1이 90% 아래다. 새로 넣은 미지원 한식 223장을 맞히는 것이 어려워서 not_food F1이 0.83으로 낮다. 이 사진들은 "거부해야 하는 사진"이므로 아래 거부 성능에서 따로 본다.
- 음식 사진만 보면 (2,800장): Top-1 91.2%, Top-2 96.4%, Top-3 98.2%
- 자주 헷갈린 쌍 (split-v1 시험셋): 제육볶음 → 불고기 10, 불고기 → 제육볶음 8, 된장찌개 → 김치찌개 7, 라면 → 짬뽕 7

## 2. 거부 성능 — 시험셋 (τ = 0.35)

| 지표 | 결과 |
|---|---|
| 정상 음식 거부율 | 6.6% (2,800장 중) |
| COCO 비음식 거부율 | 99.7% (294장 중) |
| 미지원 한식 거부율 | 71.3% (223장 중) |
| 받아들인 것의 정확도 | 92.8% (2,679장 중 오답 192장) |

직접 수집 평가셋(206장, `docs/ai-model-tuning-v2.md`): 비음식 거부 100%, 정상 음식 오거부 2.9%, 미지원 음식 거부 70%. 거부 목표(비음식 ≥ 90%, 정상 음식 오거부 ≤ 10%)를 모두 달성했다.

## 3. 추론 지연 — CPU, 모델 단독

| 지표 | 목표 | 결과 |
|---|---|---|
| 전처리 + 추론 p95 | ≤ 300ms | **51.6ms** ✓ |
| 평균 / p50 / 최대 | — | 37.6 / 35.9 / 64.0ms |
| 모델 로딩 (가중치 검증 포함) | 측정·보고 | 107.1ms (PyTorch import 제외) |

- 조건: Intel 64-bit CPU (Family 6 Model 183), **PyTorch 스레드 1개**, Python 3.13.5, torch 2.14.1+cpu, `inference.predict()` 경로, 휴대폰 사진 1장 (1600×1200 JPEG, 688KB), 100회 반복 (워밍업 5회 제외)
- 결과 파일: `ml/evaluation/results/mnv3l-c1-20261204-d7b82b40/latency-cpu-1thread.json`
- SageMaker 인스턴스에서는 클라우드 담당과 함께 다시 잰다.

## 한계

- 평가 사진은 대부분 AI Hub(웹 수집) 사진이다. 휴대폰으로 찍은 지원 음식 사진의 성능은 따로 확인하지 못했다.
- 미지원 음식의 약 30%는 여전히 지원 음식으로 받아들여진다. 고기 요리와 만두류가 특히 그렇다. 화면에 `top_k` 후보를 보여 주는 것으로 보완한다.
- 불고기와 제육볶음은 사진만으로는 구분이 어려운 쌍이다. 불고기 F1이 목표선과 같아서 여유가 없다.

## 재현

```
python ml/inference/package_model.py ml/models/v2-AB-20261204-212642 --threshold 0.35 --threshold-status validated
python ml/evaluation/evaluate_test.py <압축 푼 패키지> --split data/manifests/split-v2.csv --out ml/evaluation/results/<model_version>/test
python ml/evaluation/measure_latency.py <압축 푼 패키지> <이미지> --threads 1
```
