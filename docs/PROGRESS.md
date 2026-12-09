# 재설계 진행 상황 (PROGRESS)

마지막 갱신: 2026-12-09 (Stage 2 구현·검증 완료)

## 현재 위치

- **인증 방식 변경(2026-12-09, 사용자)**: Terraform 실행용 IAM 역할을 만들지 않고 IAM 사용자 + 프로필 `parking-guardian` 하나로 shared·dev·prod 를 실행한다(`DECISIONS.md` R-010). Infra 코드·tfvars·README·시험을 이에 맞게 수정했고 정적 검증과 mock 시험(36개)을 통과했다. AWS 접속·apply·커밋·push 는 하지 않았다.

- **Stage 4 구축 준비(2026-12-09)**: 변수 파일(실제 값은 Git 제외, 모르는 값은 비움), 자동 전달 값, 보안·Git 점검, EKS 접근, ServiceAccount 표, 실행 순서를 `docs/STAGE4_PREP.md`(로컬)에 정리했다. Infra `redesign/stage4` 의 변경은 add 만 된 상태이며 커밋·push·AWS 접속은 승인 대기.

- **Stage 4-A(Terraform 코드 재구성·정적 검증) 완료, Infra 저장소 `redesign/stage4` 에 변경이 add 된 상태(커밋·push 승인 대기).** 아래 "Stage 4-A 결과" 절. AWS 접속·리소스 생성·apply·DNS 변경·Config 변경·병합은 하지 않았다.

- **Stage 3b 승인(2026-12-09)**, 병합은 보류. 승인 시 확정된 사항 7가지는 `DECISIONS.md` R-007, `REDESIGN_PLAN.md` Stage 3c·Stage 9에 반영. **다음: Stage 4 세부 계획(`docs/STAGE4_DETAIL.md`, 로컬) 작성 완료, 승인 대기.** 구현·AWS 변경 없음.

- **Stage 3b (ONNX 어댑터·Worker 연동)**: **구현·검증 완료**, 브랜치 `redesign/stage3b`(`redesign/stage3a`에서 분기). 아래 "Stage 3b 결과" 절. 성능·정확도·리소스 비교와 방식 결정은 Stage 3c(EKS 배포 이후). develop/main 병합·AWS 작업 없음.

- **계획 변경(2026-12-09, 사용자)**: Stage 3b는 "ONNX 어댑터·Worker 연동(로컬·Docker)"로 축소했고, 성능·정확도·리소스 비교와 추론 방식 결정은 **Stage 3c(EKS 배포 이후)** 로 이동했다. 3b 세부 계획은 `docs/STAGE3B_DETAIL.md`(로컬), 구현은 승인 대기.

- **Stage 3a (ONNX 변환)**: **구현·검증 완료**, 브랜치 `redesign/stage3a`(Stage 2 최종 `91d97b4`에서 분기). 아래 "Stage 3a 결과" 절. 성능·정확도 비교는 Stage 3b(EC2). develop/main 병합·AWS 작업 없음.

- **Stage 2 (CRA → Vite)**: **완료(사용자 승인 2026-12-09)**. react-router-dom 7.18.7 적용 포함(아래 "Stage 2 후속" 절), 브랜치 `redesign/stage2`(stage1에서 분기). 아래 "Stage 2 결과" 절 참조. develop/main 병합 안 함. AWS 변경·배포 없음. Stage 3은 시작하지 않음.

- **Stage 0**: 완료.
- **Stage 1 (Phase 2 중심 정리)**: **완료.** 작업 브랜치 `redesign/stage1`(`08f09cf`)을 origin에 push함. 태그 6개 push함. **main·develop 병합은 보류**(사용자 결정).
- **다음**: Stage 2(Vite)는 별도 승인 후 진행. AWS 리소스 생성·배포는 하지 않음.
- AWS / Terraform / 배포: 손대지 않음.

## 완료

| 날짜 | 작업 | 결과·근거 |
|---|---|---|
| 2026-12-09 | 3개 Repo 읽기 전용 분석, AWS 읽기 전용 조회 | `REDESIGN_PLAN.md` §0~1 |
| 2026-12-09 | 재설계 계획 승인, 결정 R-001·R-002, D1·D3·D5 | `DECISIONS.md` |
| 2026-12-09 | Stage 1 구현·검증, 커밋, 태그·브랜치 push | 아래 |

## Git 결과

### 태그 (3개 Repo, 원격에 push 완료)

| 태그 | App | Infra | Config |
|---|---|---|---|
| `phase1-final` | `9ffe18c` | `6ed31da` | `5903f87` |
| `phase2-final` | `0dae7cf` | `ec087e6` | `f0c72c3` |

### 커밋 (App, `redesign/stage1`, `0dae7cf` 이후 6개, 70개 파일 +867 / −4,955줄)

| 해시 | 목적 |
|---|---|
| `02e478e` | Phase 1(HTTP 추론 서비스, 동기 감지 API)과 Prototype 이미지 제거. Dockerfile(api/worker)·Compose·CI 3개 이미지, `INFERENCE_BACKEND=none`, `upload` 픽스처 Phase 2 경로화 |
| `27704fb` | 장비 클라이언트를 비동기 프로토콜 하나로 정리 (`EventModeRunner`·interval·sync·`--zone`·`--interactive` 제거) |
| `b274ede` | `record_verdict`의 `commit=True` 경로와 `zone_name` 인자 제거 + 구역 경계 테스트 5개 |
| `1ed0124` | 삭제한 테스트 감사에서 나온 검증 보강 7개 (readyz DB 장애·none, build_inference, 장비 점유 규칙 4) |
| `4c534cd` | README·코드 주석을 Phase 2 기준으로 정리 |
| `08f09cf` | `effects_race` 초기화 경합 수정, `faults3.py`를 F6 전용으로 축소 |

- 커밋 분리 결과가 분리 전 검증 트리와 **동일**함(트리 해시 `392e0f6` 일치).
- 중간 커밋도 확인: `02e478e`(백엔드 435 통과·30 건너뜀, 장비 97 통과), `b274ede`(백엔드 440 통과·30 건너뜀, 장비 90 통과). 나머지 중간 커밋은 개별 실행하지 않음.
- origin의 `develop`·`main`은 `0dae7cf` 그대로. 현재 로컬 `redesign/stage1`은 origin을 추적함.

### GitHub Actions 확인
- 워크플로는 App 저장소의 `build-push.yml` 하나뿐(Infra·Config에는 없음). 트리거는 `develop`/`main` 브랜치 push(+경로)와 수동 실행. 태그·다른 브랜치·PR은 실행되지 않음.
- push 후 공개 API로 확인: 마지막 실행이 2026-11-05이고 이번 push로 시작된 실행은 없음.
- **병합 주의**: `develop`/`main`에 병합·push하면 이 워크플로가 옛 계정의 `vars.AWS_ROLE_ARN`으로 ECR push를 시도하고 Config 저장소 `main`의 이미지 태그를 갱신한다(Argo CD가 있으면 배포로 이어질 수 있음). 신규 계정 OIDC·변수 정리(Stage 6) 전에는 병합하지 않는다.

## 테스트 결과 (정리 후 최종 트리, 커밋 HEAD `08f09cf`)

| 대상 | 기준선 (재설계 전) | 최종 | 차이 |
|---|---|---|---|
| backend SQLite | 584 통과, 30 건너뜀 | **443 통과, 30 건너뜀** | |
| backend PostgreSQL 16 | 614 통과, 0 건너뜀 | **473 통과, 0 건너뜀** | |
| device | 97 통과 | **94 통과** | |

- PostgreSQL 차이: 614 → 473. 삭제한 Phase 1 테스트 149개를 빼고, 구역 5 + readyz 2 + build_inference 1 = 8개를 더한 값과 맞음(614 − 149 + 8 = 473).
- 장비 차이: 97 → 94. 동기 이벤트 모드 테스트 7개 삭제, 설정 테스트 1개는 이동, 비동기 점유 규칙 테스트 4개 추가(97 − 7 + 4 = 94).
- 건너뛴 30개는 기준선과 같은 PostgreSQL 전용·마이그레이션 테스트(SQLite 실행 시).

## 통합 검증 (Docker Compose, 에뮬레이터)

| 시나리오 | 결과 |
|---|---|
| F1 중복 event_id | 통과 |
| F2 API 중단 후 재시도 | 통과 |
| F3 큐 장애 → Relay 재발행 | 통과 |
| F4 Worker 정지 후 재개 | 통과 |
| F5 순서 역전·세션 변경·left | 통과 |
| F6 Worker 강제 종료 (`faults3.py`) | 통과 (62초 뒤 복구, claim_attempt 2, 결과 1건) |
| F7 S3 단절 → DLQ → 재처리 (`faults3b.py`) | 통과 (재처리 160초) |
| F8 장비 Outbox 포화 | 통과 |
| F9 effects 동시 실행 | 통과 (수정 후 36라운드, 모두 UPLOADED·중복 없음) |
| `recovery.py` RA~RF | 통과 (메시지 유실 복구, Worker 사망, DLQ 메시지 소실, inbox 삭제 → rejected, Relay 3개 동시 복구, 임계값 안쪽 유지) |
| `shutdown.py` W1~W7 | 통과 (선로딩, 유휴 종료 0, 처리 중 SIGTERM, SIGKILL 61초 뒤 인계, 로딩 중 종료, 로딩 실패, Relay 종료) |
| `latency.py` | 통과 (정상 중앙값 424ms, SQS 단절 중 202 수락, 복구 후 3건 done) |
| PC 시뮬레이터(async, 실제 YOLO26s) | 통과, 빈 볼륨에서 새로 기동한 스택에서도 통과 |
| 이미지 빌드·기동 | api 343MB(압축 전), worker 2.89GB, frontend 92.8MB. 빈 볼륨 기동 후 api healthy, nginx→API 200, Alembic head `b7d3f1a9c5e2`, 테스트용 DB 2개 생성 |

- 수치는 이 PC·에뮬레이터 기준이며 실제 AWS 값이 아님(SQS FIFO 5분 중복 제거, DLQ 보존, 가시성 등은 AWS에서 확인 필요).

## 조사 결과

### effects_race의 `image=FAILED` (원인 확인, 앱 결함 아님)
- 현상: 첫 실행 0라운드에서 `image=FAILED effects=done`이 한 번 관찰됨(알림·이력·증거 객체 중복 없음).
- 원인: 시험 스크립트가 라운드 초기화를 두 문장으로 나눠 실행(`effects_status='pending'` → `image_status='FAILED'`). Relay는 `updated_at`이 5분 넘은 `pending` 효과를 2초마다 직접 재처리하므로, 두 문장 사이(측정값 약 30ms)에 끼어들어 효과를 `done`으로 끝내면 뒤따르는 `FAILED`를 고칠 주체가 없다.
- 재현: 두 문장 사이를 4초로 넓히면 `FAILED`가 재현되고, 간격 없이 붙이면 `UPLOADED`. 첫 실행에서만 나온 것은 그때만 작업의 `updated_at`이 5분 넘게 오래됐기 때문(처리되면 갱신됨).
- 조치: 초기화 순서를 바꿔 `pending`을 마지막에 쓰도록 수정(`08f09cf`). 오래된 작업 상태로 6회(36라운드) 모두 `UPLOADED`.
- 한계: 앱 쪽에서는 "`pending`이 아닌 효과는 건드리지 않는다"는 의도된 동작이며 바꾸지 않음. 실제 운영에서 사람이 `image_status`를 직접 되돌리는 일은 없음.

### shutdown.py W4 첫 실패 (원인 확인, 시험 상태 오염)
- `recovery.py` RF가 만든 의도된 잔여 작업(`published_at` 23시간 전, `queued`)이 같은 장비의 FIFO 그룹에서 W4의 새 작업 앞에 남아 있어, Worker가 W4 작업을 집지 못해 시간 초과. 잔여 행을 지우고 재실행하면 W1~W7 모두 통과. 코드 변경과 무관.
- 스크립트를 연달아 실행할 때는 `recovery.py` 뒤에 `shutdown.py`를 바로 돌리면 안 됨(별도 정리 필요). 스크립트는 고치지 않음.

### 삭제한 테스트 감사
- 삭제한 8개 파일·개별 테스트를 이름 단위로 대조. 비어 있던 3군데(readyz DB 장애, build_inference 선택, 비동기 장비 점유 규칙)는 `1ed0124`에서 보강. Phase 1 전용(HttpInference, 추론 서비스, 동기 API 응답, 비교 도구)은 해당 없음. 나머지는 이미 Phase 2 테스트가 있음(Worker 추론 실패 재전달·DLQ, 출차 전 확정 취소 `test_leaving_before_the_confirm_drops_and_acks_it`, 허가 차량 무기록).
- `InferenceResult.to_dict`는 호출처가 없어 제거함.

### 구역 변경 확인 (사용자 요청)
- 구역은 사건이 만들어지는 순간(Worker가 확정 사진을 판정할 때)의 장비 등록 상태로 정해진다. 접수 후 판정 전에 구역을 옮기면 판정 시점 구역이 쓰인다.
- 이미 열린 사건은 이후 구역을 옮겨도 원래 구역 유지. 구역 없음/2개 이상이면 구역 없이 기록. 구역 행 삭제 시 `ON DELETE SET NULL`로 사건 유지. 5개 테스트로 고정(`b274ede`).
- 한계(변경하지 않음): 카메라를 다른 구역으로 옮긴 뒤에도 이미 열린 사건의 구역은 갱신되지 않음.

## 미해결 사항 / 한계

- **Config 저장소**: `kustomization.yaml`의 inference `images:` 항목은 Stage 5에서 정리(사용자 결정). CI는 이제 3줄만 갱신하므로 그 줄은 낡은 값으로 남는다(렌더에는 영향 없음, Phase 1 삭제 패치가 inference를 제거).
- **Infra**: ECR `inference`, inference Pod Identity 역할, `check-phase1-plan.py`, `Phase="1"` 태그는 Stage 4에서 정리.
- **병합 보류**: `redesign/stage1` → `develop`/`main` 병합은 하지 않음(위 "병합 주의").
- **미해결 없음(조사 완료)**: effects_race `FAILED` — 원인 확인됨.
- **남은 Phase 1 흔적**: `AI_FINAL_DESIGN.md`(과거 설계 기록, 의도적으로 유지). `observed_at`·`previous_signal_at`의 기본값 경로는 `test_observed_at`이 쓰므로 유지.
- 코드 변경으로 이 PC에서만 검증한 것: 실제 AWS(SQS FIFO 중복 제거 5분, DLQ 보존 4일, 가시성·리스 타이밍, S3 조건부 PUT)는 Stage 9에서 확인.
- `PG_CONFIRM_DELAY`는 로그에만 쓰이는 설정(재촬영 시각은 서버 명령의 `due_at`). 제거 여부는 미결정.
- Dockerfile api 단계 `CMD`가 셸 형식이라 `JSONArgsRecommended` 경고(원래부터).
- 이전 개발용 Docker 볼륨 `parking-guardian_pgdata`, `parking-guardian_backend_storage`는 **삭제하지 않음**(사용자 지시). 컨테이너 `parking-guardian-db-1`은 정지 상태.

## 실행하지 않은 것

- 중간 커밋 4개(`27704fb`, `1ed0124`, `4c534cd`, `08f09cf`)의 개별 전체 테스트(최종 HEAD와 `02e478e`, `b274ede`만 실행).
- GitHub UI에서의 Actions 목록 확인(공개 API로만 확인).

## 다음 작업

1. Stage 2(CRA → Vite): **별도 승인 후** 세부 계획부터 보고.
2. 미결 결정: D2(Dev/Prod 분리 방식), D4(도메인), D6~D9, 신규 Free plan 계정의 CLI 프로필 구성(D1은 계정 결정만 완료).
3. `redesign/stage1` 병합 시점은 Stage 6(CI/OIDC 재설계) 이후로 사용자와 결정.

## 알려진 문서·코드 불일치

- `docs/PHASE2_HANDOFF.md`의 "미커밋" 서술 → 실제로는 커밋됨.
- Config README "Worker KEDA 2/3" → 실제 패치는 2/2/2 고정.
- 이전 분석의 "Worker는 torch 스레드를 설정하지 않는다" 추정은 일부 틀림: Worker도 `TORCH_NUM_THREADS`(기본 0 = 미설정)를 적용한다. `OMP_NUM_THREADS`는 설정하지 않는다.


---

## Stage 2 결과 (CRA → Vite, 2026-12-09)

상세 측정·원본: `docs/measurements/stage2/RESULTS.md` (계획: `docs/STAGE2_DETAIL.md`)

### 커밋 (App, `redesign/stage2`, `08f09cf` 이후)
| 해시 | 목적 |
|---|---|
| `9a5b231` | JSX 포함 파일 26개 `.js`→`.jsx` 개명(내용 변경 0, 100% rename). 순수 로직 4개는 `.js` 유지 |
| `0e899e9` | react-scripts → Vite 8.4.2 + plugin-react 6.3.1. `index.html` 이동, `import.meta.env.VITE_API_BASE`(기본 `/api/v1`), 개발 서버 3000 + `/api` proxy, eslintConfig·browserslist 제거, web-vitals·testing-library 제거 |
| `13d8ed0` | Dockerfile(`dist`, 빌드 인자 제거), nginx 캐시 `/static/`→`/assets/` |
| `354f3e9` | ESLint 9 flat config + `lint` 스크립트 |
| `50b5025` | README 실행 방법 갱신 |

### 사용자 승인 사항 반영
| 항목 | 결과 |
|---|---|
| A 브랜치 | `redesign/stage2` 분기 |
| B JSX | `.jsx` 개명 (별도 커밋) |
| C API 기본값 | `/api/v1`로 변경, dev proxy 3000→5000 (`DEV_PROXY_TARGET`으로 변경 가능), Host 유지 |
| D Vitest | 보류(테스트 추가 안 함) |
| E 제거 | web-vitals 제거, testing-library 4개 제거(테스트 없음) |
| F Config nginx | **변경 안 함. Stage 5 필수 작업으로 기록** (아래) |
| G browserslist·소스맵 | 제거·미생성. 범위 차이는 RESULTS.md §7 |
| 로직 변경 금지 | `src/api/client.js` 환경변수 한 줄 외 로직 파일 변경 0 (아래 확인) |

### 검증 결과
| 항목 | 결과 |
|---|---|
| 로컬 `npm ci`, `build`, `dev`, `lint` | 통과 (Node 22.15.0) |
| Docker 이미지 빌드 (`node:22-alpine`) | 통과, 빌드 인자 없이 `/api/v1`로 동작 |
| 깨끗한 `node:22-alpine` 컨테이너에서 `git archive`한 트리를 `npm ci && lint && build` | 통과 (CI 대리 검증) |
| 실제 GitHub Actions | **실행 안 함**(옛 AWS 역할로 ECR push·Config 갱신 위험) |
| 회귀 체크리스트 19개 (Playwright, 로그인·실패·세션 복구·401→refresh→재시도·로그아웃·이미지·딥링크 새로고침·권한·운영자 화면) | CRA+nginx 19/19, Vite dev+proxy 19/19, Vite+nginx 19/19 |
| nginx 헤더 | `/assets/*` 1년 immutable, `index.html` no-cache, SPA fallback 200, 없는 asset 404 |
| CRA 잔재 검색 | 소스·설정에 `react-scripts`, `REACT_APP_*`, `PUBLIC_URL`, `process.env` 0건. 예외: `public/manifest.json`의 샘플 이름 |
| 빌드 시간 | 로컬 재빌드 25.8~28.2초 → 2.1~2.6초, `npm ci` 128.5→45.4초, `docker build --no-cache` 148.4→17.5초 |
| 번들 | JS 296.0→275.3 KB(gzip 86.3→82.7 KB), CSS 16.5→15.8 KB, 빌드 폴더 2,028→508 KB(소스맵 제외) |
| npm audit | 94건(critical 4, high 38) → 2건(high 2, react-router). 강제 수정 안 함 |
| backend·device 테스트 | 변경 없음 → 재실행 안 함(범위 밖) |

### 미해결·한계
1. (해결: 후속 절) **`public/manifest.json`에 CRA 샘플 이름**(`Create React App Sample`, `React App`)이 남음. 사용자에게 보이는 PWA 이름이라 임의로 바꾸지 않음 → 결정 필요.
2. **Config `apps/parking-guardian/nginx.conf`의 `/static/` → `/assets/` 변경은 Stage 5 필수.** 이미지 배포(Stage 5~6) **전에** 반드시 반영. 안 하면 쿠버네티스에서 해시 파일의 장기 캐시가 빠짐(기능은 정상). `REDESIGN_PLAN.md` Stage 5에도 추가함.
3. react-router/react-router-dom audit high 2건(7.8.2). `npm update`로 7.18.7까지 올라가면 해소 예상이나 미적용. SPA에서 실제 영향 여부 미확인.
4. ESLint 9.39.5는 npm이 "지원 종료" 경고를 냄(eslint-plugin-react peer 때문에 10 미사용). 플러그인이 10을 지원하면 올림.
5. 토큰 만료는 서버 JWT 만료가 아니라 클라이언트에 401을 주입해서 시험. 쓰기 동작(메모·확인·해결·생성 폼), 모바일, Firefox/Safari 미시험. 사람 직접 클릭 검증 없음.
6. browserslist 제거로 Chrome 109~110, iOS Safari 16.3 이하는 지원 대상에서 빠짐. 구형 브라우저 동작은 확인하지 못함.
7. 로컬 에뮬레이터(Moto)가 메모리 저장소여서 Compose 재기동 때 증거 사진이 사라짐 → 시험 전 위반 #1 사진을 복사해 복구함(AWS 아님).
8. Compose 스택(`pg-phase2`)을 켜 둔 상태로 남김(정리 필요 시 `docker compose down`). 이전 개발용 볼륨은 건드리지 않음.
9. `vite.config.js` 개발 서버는 `localhost`(IPv6 `::1`)에만 바인딩되어 `127.0.0.1:3000`으로는 접속되지 않음(`localhost:3000` 사용).

### 다음
- 사용자 검토 후 `redesign/stage2` 병합 여부 결정(**Stage 6 전에는 develop/main 병합·push 금지**).
- Stage 3a(ONNX 변환)는 승인 후 시작.


---

## Stage 2 후속 (2026-12-09, 사용자 검토 후 마무리)

상세: `docs/measurements/stage2/RESULTS.md` §9. 스크립트: `integration/frontend/`(Git 추적).

| 요청 | 결과 |
|---|---|
| manifest.json 이름 | `name`, `short_name`을 `Parking Guardian`으로 변경. 소스에서 CRA 샘플 문자열 0건 |
| 실제 토큰 만료·갱신 | 서버를 `ACCESS_TOKEN_MINUTES=1`로 띄우고 70초 대기: 화면이 스스로 부르는 알림 조회가 401 → `POST /auth/refresh` 200 → 재시도 200, 로그아웃 없이 유지 (`expiry.js`, Chromium). 시험 뒤 API를 원래 설정으로 복구 |
| 쓰기 기능 | 위반 확인(acknowledge), 처리 완료+메모, 처리 이력에서 메모 표시, 운영자 상태 복구(사유 없으면 거부 → 입력하면 성공), 회사·관리자·주차장·구역·장비 등록(API Key 한 번 표시), 새 관리자 로그인: **9개 항목 × 5개 환경 모두 통과** (`writes.js`) |
| 브라우저·모바일 | 읽기 회귀 20개(`regress.js`) 5개 환경 통과: Chromium, Firefox, WebKit(Safari 엔진), iPhone 13 에뮬레이션(WebKit), Pixel 7 에뮬레이션(Chromium). 모바일 가로 넘침 없음, 화면 캡처 육안 확인 |
| react-router 취약점 | 영향 분석 완료(아래). 업데이트는 **적용하지 않음**, 7.18.7로 올리는 방법과 임시 복사본 검증 결과만 기록 |
| ESLint | 기술 부채 TD-001로 기록(`DECISIONS.md`) |
| localhost vs 127.0.0.1 | 원인 확인: Vite가 `::1`에만 바인딩(`DECISIONS.md` R-004) |
| Git 관리 | `PROGRESS.md`, `DECISIONS.md`, `STAGE2_DETAIL.md`, `RESULTS.md`, `integration/frontend/` 스크립트를 추적. 민감정보 검사 후 커밋 (D5 갱신) |
| Compose 종료 | `docker compose down`(볼륨 유지) |

### react-router 영향 범위 (npm audit high 2건 = react-router, react-router-dom)
- 설치 7.8.2. audit 권고 18개 중 앱에 해당 가능한 것과 아닌 것을 GitHub Advisory 본문과 코드 사용처로 분류했다(권고 본문은 2026-12-09에 GitHub 공개 API로 확인).
- 이 앱은 **Declarative Mode**만 쓴다: `BrowserRouter`, `Routes`, `Route`, `Navigate`, `Link`, `NavLink`, `useNavigate`, `useParams`, `useLocation`. `createBrowserRouter`·loader·action·`redirect()`·SSR·RSC·`ScrollRestoration`은 쓰지 않는다(`grep` 확인).
- **해당 없음(Framework/Data/SSR/RSC 전용)**: turbo-stream 역직렬화·RCE, `__manifest`·single-fetch DoS, Action CSRF, SSR hydration, `meta()`/`<Meta>` XSS, prerender redirect, RSC redirect, 로더/액션의 `redirect()` 열린 리다이렉트·XSS 등. 해당 권고 본문에 "Declarative Mode에는 영향 없음"이라 명시된 것도 있다.
- **이론상 해당(Declarative에도 영향)**: ① `matchPath`/`matchRoutes` 후행 슬래시 ReDoS(7.18.3에서 수정): 특수하게 만든 URL 경로가 방문자 브라우저 탭의 CPU를 소모. 서버 영향 없음. ② `navigate()`/`<Link>`/`<Navigate>`에 **신뢰할 수 없는 경로**를 넘길 때의 열린 리다이렉트. 이 앱의 모든 이동 대상은 고정 문자열이거나 서버가 준 숫자 ID(`/parking-lots/${id}` 등)이고 URL 쿼리·사용자 입력에서 만든 경로는 없다(코드 확인) → 현재 코드에서 악용 경로를 찾지 못했다.
- **한계**: 위 분류는 권고 본문과 코드 검색에 근거한 것이며 실제 공격 시험은 하지 않았다.
- **해결 방법**: `react-router-dom`을 같은 메이저의 7.18.7로 올린다(`npm install react-router-dom@7.18.7`, `npm audit fix --force`는 필요 없음). **적용하지 않고** 임시 복사본(`git archive`한 트리)에서만 시험: `npm ci` 후 설치, `npm audit` 0건, `lint` 통과, `build` 통과(JS 281.6 KB, gzip 85.5 KB, 현재 275.3 KB/82.7 KB), 회귀 20/20 통과. 번들이 약 6 KB 커진다.
- 결정 대기: 적용 여부(TD-002).

### 미해결·한계 (후속 후)
1. react-router 7.18.7 적용 여부 미결정(TD-002).
2. ESLint 9 지원 종료(TD-001), 브라우저 지원 하한(TD-003).
3. 실제 GitHub Actions 빌드는 실행하지 않음.
4. 실기기 모바일·실제 Safari는 검증하지 못함: Playwright의 WebKit과 기기 에뮬레이션만 사용(렌더링 엔진은 같지만 iOS 실기기의 브라우저 UI·터치·소프트 키보드 동작은 아님).
5. 토큰 만료는 Chromium에서만 실제 만료를 시험. refresh 쿠키 자체가 만료되는 경우는 시험하지 않음.
6. 시험 데이터: 위반 #1·#2의 상태를 시험 전마다 SQL로 `NOTIFIED`로 되돌려 확인 시험을 반복했고(로컬 에뮬레이터 DB), 시험이 만든 회사·관리자·주차장·구역·장비는 지우지 않았다. 볼륨은 유지.
7. `writes.js`와 `regress.js`는 DOM 구조(클래스 이름)에 의존하므로 화면을 바꾸면 고쳐야 할 수 있다.


---

## Stage 2 최종: react-router-dom 7.18.7 적용 (2026-12-09)
- 커밋 `91d97b4`: `react-router-dom` 7.8.2 → 7.18.7(같은 메이저, `react-router` 동반). `npm audit fix --force`는 쓰지 않고 `npm install react-router-dom@7.18.7`만 실행.
- 결과: `npm audit` **0건**(이전 high 2건), `npm run lint` 통과, `npm run build` 통과(JS 281.57 KB / gzip 85.49 KB, 이전 275.3 / 82.7 KB).
- 새 이미지로 Compose 기동 후: 읽기 회귀 Chromium 20/20, WebKit 20/20, Firefox 20/20, 쓰기 9/9(Chromium), 실제 토큰 만료(401 → refresh 200 → 재시도 200) 통과. 시험 후 API 설정 복구.
- 주의: Firefox 읽기 회귀가 **첫 실행에서 로그인 단계부터 실패**(로그인 후 `/`에 머무름, refresh 401)했고 **재실행에서 20/20 통과**. API를 방금 재기동한 직후였으나 원인은 확인하지 못했다(실패 당시 서버 로그가 재기동으로 사라짐). 재현되면 조사 필요.
- 시험 준비: Compose 재기동 시 Moto(S3 에뮬레이터)가 비어 위반 사진이 사라져 있어 위반 #1·#2 사진을 샘플로 다시 넣고 위반 상태를 SQL로 `NOTIFIED`로 되돌렸다(로컬 에뮬레이터 DB).


---

## Stage 3a 결과 (ONNX 변환, 2026-12-09)

상세: `benchmarks/onnx/README.md`, 원본 기록 `benchmarks/onnx/manifest.json`(Git 추적). 계획: `docs/STAGE3A_DETAIL.md`(로컬).

### 변환 조건 (사용자 승인 A~H)
동적 shape(batch·height·width), FP32, opset 17, simplify 끔, CPU. YOLOv5 소스 `yolov5/` 커밋 `4add2af`(스크립트가 불일치 시 중단). 기존 `.pt`를 그대로 사용, 재학습·교체 없음.

### 결과
| 모델 | 원본 | 변환 |
|---|---|---|
| 앞유리 (YOLOv5m, 클래스 `windshield`) | `default.pt` 42,223,828 B, SHA-256 `49037f79…2342f1a` | `default.onnx` 83,500,977 B, SHA-256 `073fb64a…`, 노드 597 |
| 스티커 (YOLOv5l, 클래스 `Sticker`) | `last.pt` 370,118,202 B, SHA-256 `08ce8bdc…0ee52a`(옵티마이저 포함 체크포인트, `ema` 가중치로 변환) | `last.onnx` 184,537,176 B, SHA-256 `f5224a9c…`, 노드 670 |
- 전체 해시는 manifest. 두 `.onnx`는 `backend/models/onnx/`(Git 제외).
- 입력 `images [batch,3,height,width]`(동적), 출력 `output0 [batch,anchors,6]`(마지막 축은 그래프에 내부 이름으로 남고 실행 결과는 6). 메타데이터 stride=32, 클래스 이름 일치.
- 원본 `.pt` 해시와 수정 시각은 변환 전후 동일(스크립트가 변환 전후 해시 대조, 임시 폴더에 복사해 변환).
- **검증(`verify_onnx.py`, ONNX Runtime 1.32.0 `CPUExecutionProvider`만)**: 모델당 16개 점검 모두 통과: checker, opset, 입출력, 메타데이터, 해시, 정사각형 640×640, 직사각형 480×640·640×384, 작은 크롭 128×192, 배치 2(320×320), 실제 사진 letterbox 정사각형·직사각형. 각 출력 shape = `(batch, 기대 anchors, 6)`, 값은 유한(NaN/Inf 없음), float32.
- 재현성: 같은 명령으로 다시 변환한 결과가 **바이트 단위로 동일**(SHA-256 같음, 노드 수·shape 같음). 이 환경에 한정.
- 변환 환경(격리 venv `benchmarks/onnx/.venv`, Git 제외): Python 3.12.2, torch 2.14.1+cpu, torchvision 0.29.1+cpu, ultralytics 8.4.171, onnx 1.23.2, onnxruntime 1.32.0, numpy 2.5.2, opencv-python 5.0.0.93, protobuf 7.36.2. 전체 `pip freeze`는 `requirements.lock.txt`. 변환·검증 소요: 변환 약 36초.
- 변경하지 않은 것: `backend/` 코드·`requirements.txt`·Dockerfile·Config·Infra, `backend/venv`.

### 미해결·한계
1. **성능·정확도·판정 일치율은 측정하지 않았다**(Stage 3b). 출력이 "실행되고 shape가 맞다"는 것이 PyTorch와 같은 결과라는 뜻은 아니다.
2. 출력은 NMS 전의 원시 예측이다. NMS·letterbox·좌표 복원은 Stage 3b의 어댑터에서 현재 규칙과 같게 구현해야 한다.
3. onnxruntime 1.32.0 + numpy 2.5.2 조합은 이 PC에서만 확인했다. 운영 Worker 이미지(Linux, 다른 CPU)에서는 3b에서 다시 확인해야 한다.
4. 변환 결과가 이 환경에서만 바이트 동일하다(다른 OS·패키지 버전에서 해시가 같다는 보장 없음).
5. 모델 파일·가상환경은 Git에 없다(`.gitignore`): 다른 PC에서는 `.pt`를 준비해야 한다.


---

## Stage 3b 결과 (ONNX 추론 어댑터와 Worker 연동, 2026-12-09)

계획: `docs/STAGE3B_DETAIL.md`(로컬), 결정: `DECISIONS.md` R-006. **성능·정확도·리소스 사용량·이미지 크기 비교는 하지 않았다(Stage 3c).** 실행 중 로그·스크립트에 찍힌 시간 값은 비교 자료로 쓰지 않는다.

### 구현
| 파일 | 내용 |
|---|---|
| `backend/app/adapters/onnx_yolo.py` (신규) | yolov5 AutoShape의 전처리(letterbox, 32 배수 올림, AutoShape의 높이 5 미만 CHW 해석까지), NMS(`non_max_suppression` 규칙), `scale_boxes`+clip을 numpy로 복제. `OnnxYoloModel`(ORT `CPUExecutionProvider`, 메타데이터에서 클래스·stride). torch·yolov5·pandas import 없음 |
| `backend/app/adapters/inference.py` | `OnnxInference(YoloInference)`: `_ensure_loaded`, `_detect`만 교체(락·상태·preload·메트릭·크롭·판정은 상속). `build_inference`: `yolo|onnx|mock|none`, **그 밖의 값은 `ValueError`**(승인된 동작 변경). `YoloInference` 본문은 변경 없음 |
| `backend/app/config.py` | `WINDOW_ONNX_PATH`, `STICKER_ONNX_PATH`, `ONNX_NUM_THREADS` |
| `backend/Dockerfile` | worker용 `ai-deps`에 `onnxruntime==1.32.0`, 새 `worker-onnx` 타깃(numpy 2.5.2, opencv-python-headless 5.0.0.93, onnxruntime 1.32.0, torch·yolov5 없음). `api`는 계속 마지막 단계 |
| `docker-compose.yml` | worker `INFERENCE_BACKEND: ${WORKER_INFERENCE_BACKEND:-yolo}`, 프로필 `onnx`의 `worker-onnx` 서비스 |
| 테스트 | `test_onnx_equivalence.py`(36), `test_onnx_real.py`(16), `test_onnx_inference.py`(28), `test_docker_layout.py`(+3, 기존 compose 문자열 검사를 새 변수 형식으로 수정) |
| 통합 | `integration/phase2/judgement.py`(yolo\|onnx 판정 확인), `lifecycle_onnx_image.py`(worker-onnx 이미지 종료·강제 종료), `shutdown.py` W6이 사용 중인 백엔드의 모델 경로를 모두 깨도록 수정 |
| 문서 | `backend/README.md`, `README.md`, `.env.example` |
- `backend/requirements.txt`는 **변경 없음**. `backend/venv`에는 `onnxruntime==1.32.0`을 설치했다(설치 전 `pip install --dry-run`으로 기존 패키지 변경 없음 확인. 추가 3개: onnxruntime, flatbuffers, protobuf. `pip check`의 기존 경고 2건(ncnn)은 그대로).

### 테스트 결과
| 대상 | 결과 | 이전 |
|---|---|---|
| backend SQLite | **526 통과, 30 건너뜀** | 443 / 30 (+83 신규) |
| backend PostgreSQL 16 | **556 통과, 0 건너뜀** | 473 / 0 (+83 신규) |
| device | 94 통과 | 94 |
- 동등성(yolov5 원본 AutoShape에 forward hook을 걸어 네트워크 출력만 같은 값으로 바꾼 뒤 비교): 입력 텐서와 최종 검출 목록이 **모든 경우 동일**: 15개 이미지 크기(가로·세로·정사각형·작은 크롭·높이 3~4 픽셀 크롭) × conf 0.25·0.5, 후보 수 0개~거의 전부(25,200 앵커 중 20,000개 초과), 서로 겹치지 않는 4,000개(→ `max_det` 1,000으로 절단), 후보 45,000개(`max_nms` 30,000 초과), 클래스 오프셋. 1×1 이미지는 yolov5 자체가 예외를 내며 ONNX 경로도 같이 예외(어댑터는 `InferenceError`로 바꿈, 동작 불변).
- 실제 ONNX 모델(ORT CPU): 정사각형 640×640, 직사각형 480×640·640×384, 크롭 128×192·37×41·9×200·5×5에서 실행. 샘플 사진 4장의 판정이 PyTorch와 같고(위반 2, 허가 1, 차량 없음 1) 박스·신뢰도(소수 4자리)도 같다. 원시 네트워크 출력의 최대 절대 오차: 좌표 1.3e-3 이하(픽셀 단위), objectness 3e-6 이하(변환 정상 확인용, 비교 지표 아님).
- **torch 없이 동작**: ① 별도 프로세스에서 torch·torchvision·ultralytics·yolov5·pandas·seaborn import를 막고 실행 → 판정 4건 동일, 그 모듈 로드 0. ② 실제 `worker-onnx` Linux 이미지(해당 패키지 미설치)에서 동일 결과.

### Docker 검증
| 항목 | 결과 |
|---|---|
| 이미지 빌드(`worker`, `worker-onnx`) | 성공. Python 3.12.16, numpy 2.5.2(`worker`는 yolov5 요구사항으로 2.5.4), onnxruntime 1.32.0, 비루트 uid 10001, 공급자는 `CPUExecutionProvider`만 사용 |
| 두 이미지에서 모델 로드(`/models` 읽기 전용 마운트) | `state=ready`, 샘플 4장 판정·박스가 로컬(Windows)과 동일 |
| 기본 경로(yolo) | `judgement.py yolo` 통과(작업 전과 후 두 번). 환경변수 없이 `yolo`로 기동 |
| `WORKER_INFERENCE_BACKEND=onnx`(torch 이미지) | `judgement.py onnx` 통과: no_vehicle, permitted, violation(위반 사건 생성·증거 사진·알림 정상, `detection_results.model_version=onnx`) |
| `worker-onnx`(torch 없는 이미지) | `judgement.py onnx` 통과, 이미지에 torch·torchvision·pandas·ultralytics 없음 |
| 종료 처리 | `shutdown.py` W1~W7 통과(ONNX, W6은 `.onnx` 경로 오류로 오류 종료·큐 불변), `faults3.py`(F6 강제 종료 → 인계, 결과 1건) 통과(ONNX, torch 이미지). `worker-onnx` 이미지는 별도 `lifecycle_onnx_image.py`로 유휴 종료(exit 0)·처리 중 강제 종료 후 인계(결과 1건) 통과 |
| 잘못된 값 | `INFERENCE_BACKEND=onnxx`, `torch`, 빈 문자열 → 컨테이너가 `ValueError: unknown INFERENCE_BACKEND ...`로 종료(exit 1) |
| 메트릭 | `pg_inference_model_state`가 ONNX 경로에서도 기록됨(`ready`) |
- `faults3.py`를 `worker-onnx`에 대해 돌린 결과는 **무효**(스크립트가 `worker` 서비스를 이름으로 지정해 다른 컨테이너를 건드림). 그 결과는 사용하지 않았고 위 별도 스크립트로 대체했다.
- 재실행하지 않은 것: `faults1/2/3b/4`, `recovery.py`, `effects_race.py`, `latency.py`(추론 방식과 무관한 경로로 판단, 사용자 승인 E).

### 미해결·한계·주의
1. **Config 저장소가 `INFERENCE_BACKEND=http`를 준다(Phase 1 잔재).** 새 규칙(알 수 없는 값은 시작 오류) 때문에 **이 브랜치로 만든 이미지를 현재 Config로 배포하면 API·Relay Pod가 기동하지 못한다.** Config는 수정하지 않았고 `REDESIGN_PLAN.md` Stage 5 필수 선행으로 기록했다. 병합 금지가 유지되는 한 영향 없음.
2. **ONNX 모델의 S3 저장과 worker initContainer 다운로드 설정은 Stage 3c 실행 전 필수 작업**으로 `REDESIGN_PLAN.md`에 기록(Infra models 버킷·IAM, Config initContainer, PyTorch/ONNX Worker 분리, CI의 `worker-onnx` 빌드 여부).
3. Stage 3c에서 PyTorch Worker(`worker`)와 ONNX 전용 Worker(`worker-onnx`)의 **이미지 크기와 리소스 사용량도 비교**하도록 `REDESIGN_PLAN.md` 3c에 반영. 이번에는 측정·비교하지 않았다.
4. 샘플 사진 4장은 정확도 근거가 아니다. 두 런타임의 부동소수점 차이로 conf 임계값(0.25/0.5) 근처 판정이 달라질 수 있으며 빈도는 3c에서 평가한다.
5. NMS 시간 제한은 재현하지 않는다(이유와 한계는 `DECISIONS.md` R-006, `onnx_yolo.py` 머리말). 동점 정렬 차이 가능성이 남는다(동일 신뢰도의 겹친 박스).
6. ORT 스레드 기본값(`ONNX_NUM_THREADS=0`)은 컨테이너 CPU 제한을 인식하지 못할 수 있다(`cpus_seen`이 호스트 코어 8을 보고함). 3c 비교 조건에서 고정해야 한다.
7. `worker-onnx` 타깃은 CI(`build-push.yml`)에 넣지 않았다. 워크플로 파일은 수정하지 않았다.
8. `docker-compose.yml`의 `worker`는 `WORKER_INFERENCE_BACKEND`가 셸에 남아 있으면 그 값으로 컨테이너가 생성된다(이번 작업 중 확인). 통합 스크립트(`shutdown.py` 등)는 `worker` 서비스를 이름으로 지정하므로 ONNX 시험에는 그 변수를 지정해야 한다.
9. 시험이 `pg-phase2` 스택의 DB에 위반·작업 기록을 추가했다(위반 #3~#7 등). 볼륨은 유지했다.


---

## Stage 4-A 결과 (Terraform 코드 재구성·정적 검증, 2026-12-09)

계획: `docs/STAGE4_DETAIL.md`(로컬), 결정: `DECISIONS.md` R-008. 대상 저장소: Infra `parking-guardian-infra` 브랜치 `redesign/stage4`(`main` `ec087e6` 에서 분기, **add 만 하고 커밋하지 않음**). **AWS 에는 접속하지 않았다.**

### 변경 요약
| 항목 | 내용 |
|---|---|
| 구조 | `terraform/{bootstrap, shared, modules/{network,data,cluster,platform,dns-record}, envs/{dev,prod}/{network,data,cluster,platform,dns-record}}`. 기존 코드는 `git mv` 로 옮기고 변수화(이력 유지) |
| 환경 분리 | 폴더 = State 하나. backend key `<환경>/<묶음>/terraform.tfstate`, 이름 `pg-<환경>`, VPC 10.10/16(dev)·10.20/16(prod), 태그 `Project, Environment, ManagedBy, Stack` |
| NAT·경로 | 경로표를 AZ 마다 하나로(network). `nat_gateway_mode` = dev `single`(1개), prod `per_az`(AZ마다, 같은 AZ 경로표만 연결) |
| RDS | `db_multi_az` 변수(dev false, prod true), prod 삭제 보호 true·백업 7일 기본, dev 삭제 보호 false·백업 1일 기본(Free plan 제한 확인 후 조정) |
| shared | OIDC Provider(thumbprint 제거), GitHub 역할 dev(ECR 푸시)·prod(ECR 읽기만), ECR(backend, frontend, worker), Hosted Zone(`prevent_destroy`, 하위 도메인), Budget(월 $20, 50/80/100%) |
| 도메인 | `data` 의 ACM 인증서는 환경 호스트(dev=`dev.<영역>`, prod=`<영역>`), 검증 레코드는 shared Zone. ACM 검증 레코드의 반복 키를 "아는 값"으로 바꿈(plan 단계 오류 방지) |
| 클러스터 관리자 | `admin_principal_arns` 로 access entry 명시(만든 사람 자동 관리자 비활성) |
| 제거 | `inference` ECR·Pod Identity 역할·정책·변수·출력, `Phase="1"` 태그, `check-phase1-plan.py`, 구 계정 값, 모델 권한 중복 |
| 추가 | Karpenter 서브넷 태그 자리, `scripts/check-static.py`, `scripts/check-plan.py`, `iam-examples/`(MFA 신뢰 정책, State 격리), README 전면 재작성(구축·삭제 순서, 남기는 것/지우는 것) |
| 구 계정 로컬 파일 | 작업 폴더에 남아 있던 구 계정의 State·tfvars·plan·로그·`.terraform` 을 저장소 밖 `C:\parking_guardian\old-account-infra-local\` 로 **이동**(삭제 안 함, 신규 계정 작업에 쓰이지 않게 분리) |

### 검증 결과 (모두 AWS 접속 없이)
| 검증 | 결과 |
|---|---|
| `terraform fmt -check -recursive` | 통과 |
| `terraform init -backend=false` + `validate` | **12개 폴더 모두 통과**(bootstrap, shared, dev×5, prod×5). provider: aws 6.75.0, helm 3.x. 잠금 파일에 windows_amd64·linux_amd64 해시 |
| `terraform test`(mock provider) | network 6, cluster 7, data 4, shared 5 = **22개 통과**: 서브넷 대역, AZ별 경로표, /16 아닌 VPC·AZ 1개·잘못된 CIDR 거부, **dev NAT 1개·prod NAT 2개**, AZ 불일치 거부, 관리자 목록 비면 거부·세션 ARN 거부, dev Single-AZ·prod Multi-AZ, 큐 이름 접두어·FIFO, 예산 $20과 알림 50/80/100, ECR 3개(inference 없음)·태그 불변, prod 역할은 Environment prod 만 신뢰, 하위 도메인이 아닌 Zone 이름 거부 |
| `scripts/check-static.py` | 통과(추적 파일 141개, 환경 폴더 10개): 12자리 ID·실제 형식 리소스 ID·구 계정 조각·`Phase` 태그·inference 0건, tfvars/backend.hcl/State/plan 미추적, 폴더 이름·backend key·`env`·`name_prefix`·태그·remote_state key 일치, 다른 환경 이름 혼입 없음, 모듈에 backend/provider 없음. 일부러 넣은 위반 5종은 모두 잡힘 |
| `scripts/check-plan.py --self-test` | 통과(가짜 plan 으로 논리만 시험. **실제 plan 으로는 아직 실행하지 않음**) |

### 한계·주의 (실제로 확인하지 못한 것)
1. **`plan`/`apply` 는 실행하지 않았다.** mock provider 는 AWS 의 응답을 흉내 낼 뿐이라 실제 권한, 서비스 한도, Free plan 제한, provider 의 실제 동작(예: OIDC 에서 thumbprint 생략, access entry, Multi-AZ)은 확인하지 못했다.
2. **신규 계정의 Free plan 자격, 크레딧, EKS·NAT 사용 가능 여부, 노드 인스턴스 타입 제한, RDS 백업 상한은 리소스 생성 전에 확인해야 한다.** 코드의 기본값(`m7i-flex.large`, prod 백업 7일 등)은 구 계정 경험과 설계값이며 검증되지 않았다.
3. 구 계정에서 쓰던 Terraform State 는 신규 계정에 쓰지 않는다. 구조가 바뀌어서 `import`/State 이전도 필요 없다(새로 만든다).
4. prod `cluster`·`platform` 은 `validate` 까지만 가능(앞 단계 State 가 있어야 plan 가능). 결정 대기: prod network/data 를 짧게 apply 해서 plan 을 확인할지.
5. `data` 모듈에 `storage_alb_logs`(ALB 접근 로그 버킷)가 남아 있다. Config 의 Ingress 가 이 버킷 이름을 쓰는지 Stage 5 에서 확인하고 필요 없으면 제거한다.
6. OIDC `sub` 형식(신형식 포함)은 Stage 6 에서 실제 토큰으로 확인해야 한다. prod 역할은 현재 ECR 읽기만 갖는다(승격 방식 확정 시 조정).
7. ECR 수명 주기가 태그 있는 이미지를 10개만 유지하므로 prod 가 옛 이미지를 쓰는 동안 dev 가 많이 올리면 prod 이미지가 지워질 수 있다(Stage 6 에서 보호 규칙).
8. Config 저장소는 수정하지 않았다. Config 의 `config.env`·`INFERENCE_BACKEND=http`·ALB 이름(`pg-<환경>` 필요)·ECR/도메인 값 정리는 Stage 5 필수 선행이다.
9. AWS 접속, 모든 apply, DNS 변경, 유료 플랜 전환, Config 변경, main·develop 병합은 승인 없이 하지 않았다.

### 남은 결정 / 사용자 준비
`docs/STAGE4_DETAIL.md` §9 의 Q1~Q14 중 승인으로 정해진 것 외에, 다음이 남았다: ① 커밋·push 승인(Infra `redesign/stage4`), ② 관리자 access entry 방식 확인, ③ 태그 `Stack` 사용 확인, ④ prod plan 확장 여부, ⑤ ALB 로그 버킷 유지 여부, ⑥ 사용자 준비물(루트 MFA, IAM 사용자·역할 3개 생성, `pg-*` 프로필, Budget 이메일, 가비아 레코드 확인) 후 4-B(읽기 전용 확인) 승인.

### 변수 관리 방식 변경 (R-011, 2026-12-09) — 코드·정적 검증까지, AWS 접속 없음
- 모든 `variables.tf` 의 `default` 제거, 값은 폴더별 `terraform.tfvars`(Git 제외), 예제는 주석만. 하드코딩 13개 항목 변수화(값 동일). 환경 폴더가 모든 모듈 변수를 넘기도록 재생성. prod 설계 규칙 보호용 `guards.tf` 추가.
- 검증: `fmt` 통과 / `validate` 12개 폴더 통과 / `terraform test` network 6, data 4, cluster 9, shared 5, dev/cluster 6, prod/cluster 7, prod/data 3 = 40개 통과 / `check-static.py` 통과(default 금지·예제 주석만·tfvars 값 유출 검사 추가) / `check-plan.py --self-test` 통과. `plan`/`apply` 는 실행하지 않았다(실제 AWS 응답 확인 안 됨).
- 사용자가 직접 입력할 값: `shared` 의 `budget_alert_emails`, `envs/*/network` 의 `alb_ingress_cidrs`, `envs/*/cluster` 의 `eks_public_access_cidrs`(공인 IP/32), 선택: `admin_user_names`, `make-backend-hcl.py` 의 계정 ID.
- 이후 `tests/` 폴더(mock 시험, 7개)는 사용자 요청으로 삭제했다. 위 `terraform test` 결과는 삭제 전 기록이며 더는 재현하지 않는다. 설계 규칙 보호는 `guards.tf`(prod precondition)와 `check-static.py` 가 맡는다.

### Stage 4-A 마무리: 미해결 사항과 향후 개선 (2026-12-09)
Stage 4-A(코드·정적 검증)는 여기서 마무리한다. 구조(폴더별 `terraform.tfvars`, default 없음)는 유지하며 공통 변수 파일 분리 등 추가 리팩터링은 하지 않는다.

**미해결(Stage 4-B 이후, 별도 승인 필요)**
1. 실제 AWS 확인 전부: `parking-guardian` 프로필이 신규 계정인지, Free plan/크레딧, EKS·NAT 사용 가능 여부, 노드 인스턴스 타입·RDS 백업 상한 제한. `plan`/`apply` 는 한 번도 실행하지 않았다.
2. 사용자 입력 대기: `eks_public_access_cidrs`(dev/prod cluster, 비어 있음). `budget_alert_emails`, `alb_ingress_cidrs` 는 입력되어 있으나 의도한 값인지 확인 필요. 새 계정 ID(`make-backend-hcl.py`).
3. 자동 관리자 선택(실행 중인 IAM 사용자 ARN 에서 이름 추출)은 시험 파일 삭제로 `plan` 에서 처음 확인된다. 루트·역할로 실행하면 `admin_user_names` 를 직접 적어야 한다.
4. Config 저장소의 구 계정 값(`config.env`, `ingress.yaml` 의 ID), ALB 이름(`pg-<환경>`), ECR/도메인 값, ALB 로그 버킷 사용 여부는 Stage 5 에서 정리한다. Config 는 수정하지 않았다.
5. GitHub OIDC `sub` 형식과 prod 역할 권한(현재 ECR 읽기만)은 Stage 6 에서 실제 토큰으로 확인한다.
6. prod `cluster`·`platform` 은 앞 단계 State 가 있어야 `plan` 이 된다. prod 는 apply 하지 않는 방침.
7. 이 문서의 이전 검증 수치(`terraform test` 등)는 `tests/` 삭제 전 기록이다.

**향후 개선 후보(필요해질 때 검토)**
- 같은 값(리전, 프로젝트 이름 등)이 폴더 12개의 tfvars 에 중복된다: 변경 시 전부 수정해야 한다(R-011 의 단점). 공통 변수 파일 분리는 하지 않기로 했다.
- 단일 IAM 사용자 장기 키 방식의 보안 한계(R-010): 환경별 State 권한 분리 없음. 필요하면 MFA·역할 방식을 다시 검토한다.
- ECR 수명 주기와 prod 이미지 보호(승격 방식), 개선 제안 P1~P6(로컬 `STAGE4_PREP.md`).
- 설계 규칙 시험(mock 테스트)이 필요해지면 다시 작성한다.
