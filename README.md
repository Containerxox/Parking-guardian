# Parking Guardian

장애인 전용 주차구역의 위반 의심 차량을 AI로 탐지하고 관리하는 Multi-Tenant 웹 서비스입니다.

## 프로젝트 소개

대학 캡스톤 프로젝트를 기반으로 여러 고객사가 이용할 수 있는 클라우드 서비스로 재구성했습니다. 장비에서 전송한 사진을 AI로 판정하고, 위반으로 확정되면 담당 관리자에게 알립니다.

| 단계 | 구조 | Git Tag |
|---|---|---|
| Prototype | API와 AI 추론이 한 프로세스에서 동작 | `prototype-v1` |
| Phase 1 | API와 AI 추론 분리, HTTP 동기 처리 | `phase1-final` |
| Phase 2 (현재) | S3와 SQS FIFO 기반 비동기 처리 | `phase2-final` (재설계 이전) |

## 주요 기능

| 구분 | 기능 |
|---|---|
| 인증 및 권한 | JWT 인증, SUPER_ADMIN / COMPANY_ADMIN 권한 분리 |
| Multi-Tenant | 고객사별 데이터 접근 범위 분리 |
| 운영자 | 회사, 주차장, 장비, 관리자 관리 |
| 장비 연동 | 장비 키 인증, 사진 전송, Heartbeat |
| AI 판정 | 앞유리 및 장애인 주차 스티커 탐지 |
| 위반 관리 | 위반 사건 기록, 증거 이미지 조회, 처리 이력 관리 |
| 알림 | 담당 관리자에게 앱 내 알림 제공 |

이메일 알림은 현재 로그 출력 방식으로 구현되어 있으며 실제 메일 발송은 지원하지 않습니다.

## 서비스 화면

### 로그인

![로그인 화면](img/login.png)

### 운영자: 회사 목록과 운영 현황

![운영자 회사 목록](img/admin_page1.png)

### 운영자: 회사 상세, 전체 위반 내역, 장비, 감사 로그

![회사 상세](img/admin_page4.png)

![전체 위반 내역](img/admin_page2.png)

![장비 목록](img/admin_page3.png)

![감사 로그](img/admin_page5.png)

### 회사 관리자: 위반 내역

![위반 목록](img/company_admin_violation_page1.png)

![위반 상세](img/company_admin_violation_page2.png)

### 회사 관리자: 주차장과 알림

![주차장 목록](img/parking-lots.png)

![주차장 상세](img/parking-lots-detail.png)

<!-- 알림 화면: img/notifications.png 가 아직 없습니다. 파일을 추가한 뒤 아래 줄의 주석을 풀어 주세요.
![알림 목록](img/notifications.png) -->

## 기술 스택

| 구분 | 기술 |
|---|---|
| Frontend | React, Vite, React Router, nginx |
| Backend | Python, Flask, SQLAlchemy, Alembic, JWT |
| AI | YOLOv5, ONNX Runtime (CPU) |
| Database | PostgreSQL |
| Storage / Queue | Amazon S3, Amazon SQS FIFO, DLQ |
| Device | Raspberry Pi 클라이언트, PC 시뮬레이터 |
| Observability | Prometheus 메트릭, JSON 구조화 로그 |
| CI/CD | Docker, GitHub Actions, Amazon ECR, Argo CD |
| Test | pytest |

## 시스템 아키텍처

| 구성 요소 | 역할 |
|---|---|
| Frontend | 관리자 웹 화면 |
| Backend API | 인증, 사진 접수, 위반 관리 |
| Outbox Relay | 큐 전송 실패 작업 재전송, DLQ 상태 관리 |
| Judge Worker | AI 추론, 위반 판정 및 결과 저장 |
| PostgreSQL | 서비스 데이터 및 작업 상태 저장 |
| S3 / SQS | 사진 저장 / 작업 전달 |

### 비동기 처리 흐름

```text
Device → Backend API → S3 (사진 저장)
                    → PostgreSQL (작업 기록) → SQS FIFO
                    ← HTTP 202 Accepted

Outbox Relay → 미전송 작업 재발행 → SQS FIFO
SQS FIFO → Judge Worker → AI 판정 → PostgreSQL / S3 / 알림
반복 실패 작업 → DLQ
```

- 사진 접수와 AI 추론을 분리해 추론 완료를 기다리지 않고 응답합니다.
- 장비별 FIFO 순서와 `event_id`를 이용해 순서를 관리하고 중복 접수를 방지합니다.
- `job_id` 등 식별자를 구조화 로그에 기록해 작업을 추적합니다.

## 프로젝트 구조

```text
backend/              Flask API, Relay, Worker, 테스트
frontend/             React 웹 애플리케이션
device/               Raspberry Pi 클라이언트, PC 시뮬레이터
docker/               로컬 서비스 설정
integration/phase2/   비동기 처리 통합 테스트
benchmarks/           ONNX 변환 및 성능 비교
docker-compose.yml    로컬 실행 환경
```

## 로컬 실행 방법

### Docker Compose

PostgreSQL, S3/SQS 에뮬레이터, API, Relay, Worker, Frontend를 실행합니다. 실제 AWS에는 연결하지 않습니다.

- Docker 설치
- ONNX 모델 준비: `backend/models/onnx/default.onnx`, `last.onnx` ([변환 도구](benchmarks/onnx/))
- 환경변수 참고: [`backend/.env.example`](backend/.env.example)

```powershell
docker compose up -d --build
docker compose ps
```

- Frontend: http://127.0.0.1:8080
- API: http://127.0.0.1:15000/api/v1

종료: `docker compose down` (`-v`를 추가하면 로컬 데이터도 삭제됩니다.)

### Backend / Frontend 개별 실행

관리자 화면과 API만 확인하는 방법입니다. AI 비동기 처리 전체를 확인하려면 Docker Compose를 사용합니다.

```powershell
# Backend (저장소 루트에서)
cd backend
python -m venv venv
.\venv\Scripts\Activate
pip install -r requirements.txt
$env:INFERENCE_BACKEND = "mock"
flask --app wsgi db upgrade
flask --app wsgi seed
python wsgi.py
```

```powershell
# Frontend (별도 터미널, 저장소 루트에서)
cd frontend
npm install
npm run dev
```

개발 화면: http://localhost:3000. 데모 계정 및 모델 설정은 [Backend README](backend/README.md)와 환경변수 예제를 참고합니다.

## 관련 레포지토리

| Repository | 역할 |
|---|---|
| [App](https://github.com/Containerxox/Parking-guardian) | 애플리케이션 및 AI 추론 |
| [Infra](https://github.com/Containerxox/parking-guardian-infra) | Terraform 기반 AWS 인프라 |
| [Config](https://github.com/Containerxox/Parking-guardian-config) | Kubernetes 및 GitOps 배포 |
