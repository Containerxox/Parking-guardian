# Parking Guardian Backend

Multi-Tenant 구조의 Flask API 서버다. 장비가 올린 사진을 AI로 판정하고, 위반이면 사건을 저장한 뒤 해당 주차장의 담당 관리자에게 알린다.

API는 `/api/v1` 아래에 있고 라우트별 구현은 `app/api/` 에 있다. 리팩터링 이전의 단일 파일 서버는 Git 태그 `legacy-capstone` 에서 볼 수 있다.

## 구조

```text
backend/
├─ wsgi.py                 실행 Entry Point
├─ app/
│  ├─ __init__.py          create_app()
│  ├─ config.py            환경변수 기반 설정
│  ├─ models/              Table 11개 (companies, admins, parking_lots, admin_parking_lots, ...)
│  ├─ auth/                JWT, 비밀번호, require_auth / require_device, Tenant 범위 규칙
│  ├─ api/                 /api/v1 라우트
│  ├─ services/            Violation 상태 전이, 알림 대상 결정, Audit Log, 사진 접수(ingest), Worker, Relay
│  ├─ adapters/            추론(YOLOv5 / mock / none), 이미지 저장(로컬, S3), 큐(SQS), 알림 발행
│  └─ cli.py               flask seed, judge-worker, outbox-relay, jobs redrive
├─ migrations/             Alembic. 시작 시 flask db upgrade 로 적용
├─ tests/                  pytest
├─ uploads/                실제 모델 확인용 샘플 사진 3장
└─ models/                 default.pt(앞유리), last.pt(스티커). Git 제외
```

## 처음 한 번

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate
pip install -r requirements.txt

# Worker 의 AI 추론까지 쓰려면 (API 만 쓸 때는 필요 없다. 없으면 INFERENCE_BACKEND=mock)
# 확인된 조합: torch 2.14.1+cpu, torchvision 0.29.1+cpu, yolov5 commit 4add2af
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
git clone https://github.com/ultralytics/yolov5 ..\yolov5
pip install -r ..\yolov5\requirements.txt       # opencv, numpy, pandas 포함
# models\default.pt (앞유리), models\last.pt (스티커) 를 넣는다

# ONNX Runtime 으로 돌리려면 (INFERENCE_BACKEND=onnx, 선택). torch 와 yolov5 는 필요 없다.
# 확인된 조합: onnxruntime 1.32.0 + numpy 2.5.2. models\onnx\default.onnx, last.onnx 는 benchmarks\onnx 의 변환 스크립트로 만든다
pip install onnxruntime==1.32.0

flask --app wsgi db upgrade     # Table 생성
flask --app wsgi seed           # 데모 데이터 입력, 계정과 장비 키가 출력된다
```

## 실행

```powershell
cd backend
.\venv\Scripts\Activate
python wsgi.py                  # http://127.0.0.1:5000
```

API 는 모델을 읽지 않는다(`INFERENCE_BACKEND=none`). 사진 판정은 큐를 읽는 Worker(`flask judge-worker`)가 한다. 사진 접수부터 판정까지 보려면 아래 "Docker Compose로 전체 실행"을 쓴다.

### 추론 방식 선택 (`INFERENCE_BACKEND`)

Worker 가 두 YOLOv5 모델을 어떻게 돌릴지 환경변수로 고른다. 기본은 `yolo`(PyTorch)이고 판정 규칙은 어느 쪽이든 같다.

| 값 | 동작 | 필요한 것 |
|---|---|---|
| `yolo` (미설정 시 기본) | PyTorch (`torch.hub`, yolov5 AutoShape) | torch, torchvision, `../yolov5`, `models/*.pt` |
| `onnx` | ONNX Runtime CPU. 같은 전처리·NMS·판정을 numpy로 구현(`app/adapters/onnx_yolo.py`) | onnxruntime, numpy, opencv, `models/onnx/*.onnx`. **torch·yolov5 불필요** |
| `mock` | 파일 이름으로 판정(테스트) | 없음 |
| `none` | 추론하지 않음(API, Relay) | 없음 |

- 위 네 값이 아니면(오타, 빈 문자열, 예전 `http` 포함) **시작할 때 오류**로 멈춘다. 다른 방식으로 조용히 돌지 않는다. 앞뒤 공백과 대소문자는 무시한다.
- ONNX 전용 변수: `WINDOW_ONNX_PATH`, `STICKER_ONNX_PATH`(기본 `models/onnx/default.onnx`, `last.onnx`), `ONNX_NUM_THREADS`(ONNX Runtime 스레드 수, 0 = ORT 기본값). 신뢰도 기준 `WINDOW_CONF`·`STICKER_CONF`, `WINDOW_CLASS_NAME`, `INFERENCE_IMAGE_SIZE`는 두 방식이 같은 값을 쓴다.
- Docker Compose: `WORKER_INFERENCE_BACKEND=onnx docker compose up -d inference-worker` 는 같은 Worker 이미지를 ONNX 로 돌린다(기본은 yolo). torch 없는 이미지는 `docker compose --profile onnx up -d --build inference-worker-onnx`(먼저 `docker compose stop inference-worker`).
- 이 선택은 **구현 준비 단계**다. PyTorch 와 ONNX 의 속도·정확도·자원 사용량 비교와 어느 쪽을 쓸지의 결정은 AWS 에 배포한 뒤(REDESIGN_PLAN Stage 3c)에 한다. 두 방식의 수치가 같다는 보장도 없다(런타임 간 부동소수점 차이로 임계값 근처 판정이 달라질 수 있음).
- 같은 입력에서 두 방식의 결과가 같은지는 `tests/test_onnx_equivalence.py`(yolov5 원본과 비교), `integration/phase2/judgement.py yolo|onnx`(Compose 판정)로 확인한다.

설정은 `backend/.env` 로 바꾼다. 항목은 `.env.example` 참고. 기본 DB는 `instance/parking_guardian.db` (SQLite) 이고, `DATABASE_URL` 을 주면 PostgreSQL을 쓴다.

## Docker Compose로 전체 실행

Python, Node.js, torch를 설치하지 않고 PostgreSQL, S3·SQS 에뮬레이터, API, Relay, Worker, Frontend를 한 번에 띄운다. Docker Desktop이 켜져 있어야 한다. AWS에는 연결되지 않는다.

```powershell
cd C:\parking_guardian\capston
docker compose up -d --build     # 처음 빌드는 Worker 의 torch 때문에 몇 분 걸린다
docker compose ps                # api 가 healthy 가 되면 준비 완료
docker compose logs -f api       # 데모 계정이 여기에 출력된다
docker compose down              # 정지. 데이터까지 지우려면 down -v
```

| 주소 | 내용 |
|---|---|
| http://127.0.0.1:8080 | 화면. `/api/` 로 시작하는 요청은 nginx가 API로 넘긴다 |
| http://127.0.0.1:15000 | API 직접 접근 |
| 127.0.0.1:15432 | PostgreSQL (사용자 `parking`, DB `pg_phase2`) |

- 준비물: `backend\models\default.pt`, `backend\models\last.pt`(Worker 가 읽는다), 저장소 루트의 `yolov5\` 폴더.
- 시작할 때 DB 마이그레이션과 데모 데이터 입력이 자동으로 된다(`MIGRATE_ON_START=0` 이면 건너뛴다. Kubernetes 에서는 배포 전 Job 이 한 번만 실행한다).
- Worker 는 시작할 때 모델을 먼저 읽고(약 30초) 그 뒤에 메시지를 받는다.
- 프로젝트 이름이 `pg-phase2` 인 것은 `integration/phase2/` 시험 스크립트가 컨테이너와 네트워크를 이 이름으로 찾기 때문이다.

## PostgreSQL로 실행

운영 환경과 같은 DB로 돌려 보려면 저장소 루트의 `docker-compose.yml` 로 PostgreSQL 16만 띄운다.

```powershell
cd C:\parking_guardian\capston
docker compose up -d db          # 127.0.0.1:15432. 개발용 DB(pg_phase2)와 테스트용 DB 두 개가 함께 만들어진다

cd backend
$env:DATABASE_URL = "postgresql+psycopg://parking:phase2_local_only@127.0.0.1:15432/pg_phase2"
flask --app wsgi db upgrade
flask --app wsgi seed
python wsgi.py
```

테스트를 PostgreSQL로 돌릴 때(개발용 DB는 건드리지 않는다):

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://parking:phase2_local_only@127.0.0.1:15432/parking_guardian_test"
$env:TEST_MIGRATION_DATABASE_URL = "postgresql+psycopg://parking:phase2_local_only@127.0.0.1:15432/parking_guardian_migtest"
python -m pytest tests -q
```

- 주소는 `localhost` 가 아니라 `127.0.0.1` 로 쓴다. 이 PC에서 `localhost` 는 연결 한 번에 1분 넘게 걸렸다 (IPv6 주소를 먼저 시도하는데 컨테이너 포트는 IPv4에만 열려 있다).
- PostgreSQL 사용자 이름은 `pg_` 로 시작할 수 없다. 그래서 기본 사용자는 `parking` 이다.
- 테스트용 DB 두 개는 데이터 볼륨을 처음 만들 때만 생긴다(`docker/postgres/init/`).
- 정지는 `docker compose down`, 데이터까지 지우려면 `docker compose down -v`.

## 데모 계정

비밀번호는 모두 `Passw0rd!` 다(로컬 기본값). 인터넷에 열린 서버에서는 `flask seed` 전에 `SEED_ADMIN_PASSWORD` 와 `SEED_DEVICE_KEY_SECRET` 을 주어 초기 비밀번호와 데모 장비 키를 바꾼다. 시드는 없는 것만 만들기 때문에 다시 실행해도 기존 계정의 비밀번호와 기존 장비의 키는 그대로다. 데모 장비 키는 `flask --app wsgi device-key RPI-A-GANGNAM-01` 로 확인한다.

| Role | 이메일 | 회사 | 담당 주차장 |
|---|---|---|---|
| SUPER_ADMIN | super@pg.local | 없음 | 전체 조회 |
| COMPANY_ADMIN | kim@a.com | A회사 | 강남, 판교 |
| COMPANY_ADMIN | lee@a.com | A회사 | 판교 |
| COMPANY_ADMIN | park@a.com | A회사 | 수원 |
| COMPANY_ADMIN | choi@b.com | B회사 | 본사, 물류센터 |

## 장비 업로드 흉내

실제 장비용 스크립트는 `device/pi_client.py` 에 있다. PC에서는 `device/pc_event_test.py` 로 사진 타임라인을 장비처럼 보낼 수 있다(`device/README.md`). 서버는 사진을 받으면 202만 돌려주고, 판정은 Worker 가 한다.

데모 장비 시리얼: `RPI-A-GANGNAM-01`, `RPI-A-PANGYO-01`, `RPI-A-SUWON-01`, `RPI-B-HQ-01`, `RPI-B-LOGIS-01`. 로컬 고정 키는 `pgk_dev_<serial>` 이다. 서버가 `SEED_DEVICE_KEY_SECRET` 으로 시드됐다면 `flask device-key <serial>` 결과를 `--key` 로 준다.

장비는 1분마다 사진을 올리므로, 서버는 같은 장비의 연속된 판정을 하나의 사건으로 묶는다 (주차 한 번 = 위반 한 건). 규칙은 `app/services/detections.py` 에 있다.

| result | 의미 | 저장 |
|---|---|---|
| `no_vehicle` | 앞유리가 탐지되지 않음 | 없음. 진행 중인 사건이 있으면 3회 연속일 때 "차량 이탈"로 종료 |
| `permitted` | 앞유리 안에서 스티커가 탐지됨 | 위와 같음 |
| `violation_pending` | 위반 판정 1회째. 확인 중 | 없음 |
| `violation` | 2회 연속 위반으로 확정 | Violation, 이미지, 알림 1회 |
| `violation_ongoing` | 이미 기록된 차량이 계속 있음 | 기존 Violation의 마지막 확인 시각과 탐지 횟수만 갱신 |

횟수는 `.env` 의 `VIOLATION_CONFIRM_COUNT`, `VEHICLE_CLEAR_COUNT`, `EPISODE_GAP_MINUTES` 로 바꾼다.

샘플 3장 기준 실제 모델의 판정: `sample_a` 와 `sample_c` 는 스티커 있음, `sample_b` 는 스티커 없음(위반).

## 테스트

```powershell
python -m pytest tests -q
```

테스트는 기본으로 메모리 SQLite와 mock 추론을 쓰므로 torch도 Docker도 없이 돈다. 같은 테스트를 PostgreSQL에서 돌리려면 `TEST_DATABASE_URL` 을 준다.

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://parking:parking_dev_password@127.0.0.1:5432/parking_guardian_test"
python -m pytest tests -q
```

SQLite는 일부 구문을 무시하므로 DB 제약이나 잠금에 관련된 변경은 PostgreSQL에서도 돌려야 한다. 실제로 장비 업로드의 행 잠금 구문이 SQLite에서는 통과하고 PostgreSQL에서만 실패했다.

회사 간 접근 차단, 담당자에게만 알림 전송, 상태 전이, 부분 실패(이미지 저장 실패, 알림 실패, 추론 실패)를 검증한다.

## DB Schema 변경

```powershell
flask --app wsgi db migrate -m "설명"
flask --app wsgi db upgrade
```

## 배포

이미지는 GitHub Actions 가 빌드해 ECR 에 올리고, `Parking-guardian-config` 리포의 이미지 태그를 갱신한다. 클러스터 반영은 Argo CD 가 자동으로 한다(GitOps). 자세한 절차는 config 리포 README.
