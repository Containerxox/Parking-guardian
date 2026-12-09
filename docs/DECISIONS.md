# 기술 결정 기록 (DECISIONS)

재설계 과정의 기술 선정 이유, 대안, Trade-off를 기록한다. 상태: **결정** / **제안(미결)**.
기존 애플리케이션 설계 결정은 `docs/adr/0001~0019`에 있으며 여기서는 재설계 결정만 다룬다.

---

## R-003. Stage 2 프런트엔드 전환 방식 — **결정** (2026-12-09, 사용자 A~H 승인)
- 채택: Vite 8.4.2 + @vitejs/plugin-react 6.3.1, JSX 파일은 `.jsx` 개명(별도 커밋), API 기본값 `/api/v1`, dev 서버 3000 + `/api` proxy(Host 유지), 빌드 결과 `dist`, nginx 캐시 `/assets/`.
- 대안: ① `.js`의 JSX를 loader 설정으로 처리(개명 불필요하지만 비표준 설정이 영구히 남음) ② Vite 7 사용(8이 막힐 때의 후보였으나 불필요했음).
- 보류: Vitest 스모크 테스트(요청 범위 밖), Config nginx 변경(Stage 5 필수 작업).
- ESLint는 9.39.5. 이유: eslint-plugin-react 7.37.5의 peer 범위가 eslint 9까지. 단점: 지원 종료 경고.
- `dist`와 `/assets/` 경로는 Vite 기본값을 따르며 임의로 바꾸지 않았다.
- dev 서버 proxy는 `changeOrigin: false`로 Host를 유지한다. 기본값(true 동작)이면 백엔드가 만드는 이미지 URL이 백엔드 주소로 나와 개발 서버를 우회했다(시험으로 확인).
- 결과: 측정·검증은 `docs/measurements/stage2/RESULTS.md`.

## R-011. Terraform 변수 관리: default 제거, 실제 값은 폴더별 terraform.tfvars — **결정** (2026-12-09, 사용자)
- 채택: 모든 `variables.tf` 에서 `default` 제거(이름·설명·타입·검증만). 실제 설정값은 각 폴더의 `terraform.tfvars`(Git 제외)에 모은다. 모듈 변수는 환경 폴더(`envs/<환경>/*`)가 `var.*` 로 모두 넘긴다(모듈은 값을 정하지 않는다). `*.tfvars.example` 은 전부 주석(입력할 값의 설명만). `terraform_remote_state` 자동 전달은 유지.
- 새로 변수가 된 하드코딩: DB 엔진 버전(파라미터 그룹 계열은 여기서 계산), 백업·점검 시간대, DLQ 가시성 제한, ALB 로그 보존일, EKS Service CIDR, 노드 AMI 종류·구매 방식·동시 교체 수, CloudWatch 애드온 버전·에이전트 리소스, Helm 대기 시간, ECR untagged 보관일. 값은 이전과 동일(동작 변화 없음).
- 고정으로 남긴 것: 환경 이름·State key·`name_prefix`(환경 분리), 모듈 사이 참조, Config 와 맞춰야 하는 ServiceAccount·네임스페이스 이름(`modules/cluster/contracts.tf`), 보안 규칙(ECR 변경 불가, prod OIDC 조건 등), 리소스 구조. 변수가 되면 설정 실수 한 번으로 환경 분리·보안이 깨지기 때문이다.
- 대안과 trade-off: ① default 를 두고 tfvars 로 덮어쓰기 — 값이 두 곳에 있어 어느 값이 적용되는지 헷갈리고, 빠뜨려도 plan 이 통과한다. ② 환경 간 공통 tfvars 하나 — Terraform 이 폴더마다 읽는 파일이 달라 복사 관리가 필요하다. 단점: 폴더가 12개라 같은 값(리전, 프로젝트 이름)이 여러 파일에 있다. 변경 시 전부 고쳐야 한다.
- 안전장치: prod 설계 규칙(AZ별 NAT, RDS Multi-AZ, 삭제 보호)은 값이 tfvars 에 있어도 `envs/prod/*/guards.tf` 의 precondition 이 어기면 plan 을 중단시킨다. `check-static.py` 가 default 존재, 예제의 값 존재, tfvars 값의 추적 파일 유출을 검사한다.

## R-010. Terraform 실행용 IAM 역할 제거 — IAM 사용자 하나로 실행 — **결정** (2026-12-09, 사용자) *(R-008 의 인증 항목과 R-009 의 CLI 항목을 대체)*
- 결정: Terraform 실행용 IAM 역할(`pg-terraform-shared/dev/prod`), AssumeRole, 역할별 CLI 프로필, MFA 임시 자격 증명 절차를 쓰지 않는다. `bootstrap`·`shared`·dev·prod 모두 **기존 IAM 사용자와 CLI 프로필 `parking-guardian` 하나**로 실행한다. AWS Organizations 는 만들지 않는다.
- 유지: 환경별 폴더·State 분리(backend key, 이름 `pg-<환경>`, VPC 대역, 태그), EKS Pod Identity(서비스별 IAM 역할), GitHub OIDC(CI 역할 dev/prod), State 버킷 보호 설정.
- 변경: 클러스터 관리자는 **IAM 사용자 이름**(`admin_user_names`)으로 지정하고, 비우면 지금 Terraform 을 실행하는 IAM 사용자가 자동으로 관리자가 된다(루트·역할로 실행하면 이름을 직접 지정해야 하며 안 하면 plan 이 중단). 코드의 검증은 사용자·역할 ARN 을 모두 허용한다(나중에 방식을 바꿔도 구조 불변). `iam-examples/` 삭제, 역할 흔적은 `check-static.py` 가 막는다.
- **보안 영향**: ① 키 유출 = 그 키의 권한 노출(만료·MFA 없음), ② IAM 은 dev 와 prod 를 구분하지 않아 State 접근 격리가 사라지고 코드 고정과 검사 스크립트, 사람의 확인만 남는다, ③ 감사 기록에서 환경 구분 불가. 보완(비용 0): 콘솔 MFA, 키 90일 교체와 안전한 보관, Budget 알림 활용, 필요 시 SSO·역할로 복귀, 진짜 격리는 계정 분리. 상세는 Infra README "자격 증명과 보안 영향".
- 대안(채택 안 함): MFA 역할 3개 + State 격리 Deny 정책(설정 복잡, Terraform 이 MFA 코드를 물을 수 없어 환경변수 내보내기 필요), IAM Identity Center(SSO).

## R-009. Stage 4 구축 준비 결정 — **결정** (2026-12-09, 사용자 승인)
- 구현 중 정한 5가지(클러스터 관리자 명시, 태그 `Stack`, ECR `shared`·prod 읽기 전용, ALB 이름 `pg-<환경>`, ALB 로그 버킷 유지)에 동의. prod 는 실제 리소스를 만들지 않고 `validate`, mock 시험, 가능한 범위의 plan 까지만.
- CLI: 기존 프로필 `parking-guardian`(IAM 사용자 키)을 기본 프로필로 유지하고 그 위에 MFA 역할 프로필 `pg-shared`, `pg-dev`, `pg-prod` 를 추가한다. Terraform 은 MFA 코드를 물을 수 없어 `aws configure export-credentials --format powershell` 로 임시 자격 증명을 환경변수에 넣어 실행한다(이 PC 에서의 동작은 사용자가 확인).
- 변수 파일: 사람이 적는 값은 이메일, 공인 IP/32, 위임 하위 도메인, GitHub 저장소로 한정. State 버킷 이름은 계정 ID 로 자동 계산, 앞 단계 출력은 `terraform_remote_state`, 클러스터 관리자는 역할 **이름**(`pg-terraform-<환경>`)만 받고 ARN 은 자동 조립. 확인되지 않은 값은 비워 두어 plan 이 값을 묻거나 실패하게 한다.
- Git: `.tfvars.example` 에는 값 대신 `<설명>` 자리표시만 둔다(그대로 쓰면 검증이 거부). `.terraform.lock.hcl` 은 추적(모듈 폴더 제외). `scripts/check-static.py` 가 예제의 값 형태와 실제 tfvars 값의 유출을 검사한다.
- 보안 검토: App·Infra 저장소는 비밀과 실제 계정 값이 없고, Config 저장소의 `config.env`(구 계정 식별값)와 `ingress.yaml` 의 하드코딩 계정 ID 는 Stage 5 에서 처리(결정 D6 재검토). 이력 삭제는 권하지 않음. 암호·키·토큰은 세 저장소 이력 어디에도 없음(더미 값 제외).
- ServiceAccount 권한은 EKS Pod Identity 방식(IRSA 아님). 개선 제안 P1~P6(VPC CNI 분리, IMDS hop limit 1 등)은 승인 전까지 적용하지 않는다.

## R-008. Stage 4 인프라 재설계 결정 — **결정** (2026-12-09, 사용자 승인)
- 구조: `bootstrap`(State 버킷) + `shared`(계정 공통) + `modules` + `envs/dev|prod`(환경 폴더 = State 하나). 새 AWS 계정에서 처음부터 만들며 구 계정의 리소스·State·IAM·OIDC 설정은 재사용하지 않는다.
- dev: NAT 1개(`single`), RDS Single-AZ. prod: AZ마다 NAT(`per_az`), RDS Multi-AZ (R-001 확정).
- 인증: MFA 가 걸린 IAM 사용자 + IAM 역할 맡기(임시 자격 증명). **AWS Organizations 는 만들지 않는다**(Free plan 이 자동으로 유료 플랜이 될 수 있음).
- 도메인: 하위 도메인 위임. prod 는 위임 영역 자체, dev 는 `dev.<위임 영역>`(실제 이름은 Git 에 올리지 않고 `terraform.tfvars` 에만).
- prod: `validate` 와 가능한 범위의 `plan` 까지만. apply 는 하지 않는다.
- Budget: 월 $20, 실제 비용의 50%, 80%, 100% 알림(크레딧 제외 집계).
- State 격리: 환경 폴더의 backend key 와 remote_state key 를 코드에 고정(`scripts/check-static.py` 가 검사), IAM 예시로 환경별 State 접근을 막는다(`iam-examples/`). **한계: 관리자급 역할이면 AWS 리소스 자체는 환경을 넘어 바꿀 수 있다. 진짜 격리는 계정 분리(비용·Free plan 때문에 하지 않음).**
- 구현 중 정한 세부(사용자에게 확인 요청): 클러스터 관리자는 `bootstrap_cluster_creator_admin_permissions=false` + `admin_principal_arns`(access entry)로 명시, 태그 4번째 키는 `Stage` 대신 `Stack`(그 리소스를 관리하는 Terraform 묶음), ECR 은 `shared` 에 두고 prod 역할은 읽기만, GitHub OIDC `thumbprint_list` 제거(검증은 provider 6.75 `validate` 까지, 실제 동작은 Stage 6), ALB 이름을 `pg-<환경>` 으로(Config Ingress 가 환경별로 맞춰야 함).
- 보류(별도 승인): AWS 접속과 `plan`, 모든 apply, DNS(가비아) 변경, 유료 플랜 전환, Config 변경, 병합.

## R-007. Stage 3b 승인 후 확정 사항 — **결정** (2026-12-09, 사용자)
- Config의 `INFERENCE_BACKEND=http`는 실제 AWS 배포 전에 반드시 고친다(API·Relay 등은 `none`, Worker는 `yolo`). 최초 Dev 배포는 PyTorch(`yolo`)로 하고 ONNX는 3c에서 비교한다. → Stage 5 필수 선행.
- 3c 이전에 끝낼 것: ONNX 모델 S3 저장·IAM(Stage 4), initContainer·Worker 배포 분리(Stage 5), CI 이미지 빌드(Stage 6).
- 3c 비교는 CPU·메모리·스레드·테스트 데이터·부하를 통제한 공정 비교로 하고, 정확도는 충분한 데이터로 비교하며 신뢰도 임계값 근처에서 판정이 갈리는 건을 따로 확인한다.
- 장애 테스트 스크립트에 대상 Worker 선택 기능을 추가하는 작업을 검증 계획에 포함한다. 3b에서 재실행하지 않은 시험은 Stage 9 최종 검증에 이월 목록으로 기록했다.
- **성능 비교가 끝나기 전까지 PyTorch 코드와 PyTorch용 Docker 빌드를 제거하지 않는다.**
- Stage 3b 결과 승인. **실제 코드 병합은 보류**(develop·main 병합 금지 유지, Stage 6 이전).

## R-006. Stage 3b ONNX 추론 어댑터와 Worker 연동 — **결정** (2026-12-09, 사용자 A~I 승인 + 수정)
- 범위 변경: PyTorch와 ONNX의 성능·정확도·리소스 비교와 최종 방식 결정은 **AWS 배포 이후 EKS(Stage 3c)** 로 미룬다. 3b는 선택 가능하게 만드는 구현 준비까지다.
- 구조: `OnnxInference(YoloInference)` + 순수 numpy 모듈 `onnx_yolo.py`. `YoloInference` 본문은 바꾸지 않았다. 이유: 락·상태·`preload`·메트릭·크롭·판정이 모델 종류와 무관해 상속으로 그대로 재사용되고, PyTorch 경로 회귀 위험이 없다. 대안(어댑터 복제, 기존 클래스에 분기)은 판정 규칙이 갈라지거나 PyTorch 경로를 건드려서 채택하지 않았다.
- 환경변수: `INFERENCE_BACKEND=onnx`, `WINDOW_ONNX_PATH`, `STICKER_ONNX_PATH`, `ONNX_NUM_THREADS`(기본 0). 기본 백엔드는 `yolo`. 실행 공급자는 `CPUExecutionProvider` 고정, ORT 세션 튜닝 없음.
- **동작 변경(승인됨)**: `INFERENCE_BACKEND`가 `yolo|onnx|mock|none`이 아니면(빈 문자열, 오타, 예전 `http` 포함) `yolo`로 폴백하지 않고 `ValueError`로 시작을 중단한다(앞뒤 공백·대소문자는 허용). **영향**: Config 저장소의 `backend-config`가 아직 `INFERENCE_BACKEND=http`를 주므로 이 브랜치로 만든 이미지를 현재 Config로 배포하면 해당 Pod가 기동하지 못한다 → Stage 5 필수 선행으로 기록(`REDESIGN_PLAN.md`). 이전 코드는 알 수 없는 값을 조용히 `YoloInference`로 처리했다.
- 의존성: `onnxruntime==1.32.0`은 `backend/requirements.txt`가 아니라 Dockerfile(worker용 `ai-deps`, 새 `worker-onnx` 타깃)에 둔다. `backend/venv`에는 설치 전 `pip install --dry-run`으로 기존 패키지 변경이 없음을 확인했다(추가: onnxruntime, flatbuffers, protobuf만. `pip check`의 기존 경고 2건(ncnn)은 그대로).
- torch 없는 `worker-onnx` 이미지·Compose 프로필을 3b에서 만들었다(3c의 이미지 크기·리소스 비교 대상). CI(`build-push.yml`)에는 아직 넣지 않았다.
- **NMS 시간 제한을 재현하지 않는 이유와 한계**: yolov5는 NMS가 `0.5 + 0.05 × 배치 크기`초를 넘으면 그 이미지를 마친 **뒤** 반복을 멈춘다. 이 검사는 이미지 하나를 완전히 처리한 다음에 실행되고, 배치 1(Worker)에서는 어차피 반복이 끝나므로 결과를 바꿀 수 없다. 그래서 재현하지 않는다. 배치 2 이상이면 yolov5는 느린 기계에서 뒤쪽 이미지를 비워서 돌려줄 수 있으나 이 구현은 그러지 않는다(Worker는 배치 1만 쓴다). 그 밖의 차이: 동점 정렬(yolov5 `argsort`는 안정 정렬이 아님 → 정확히 같은 신뢰도의 겹친 박스에서 남는 쪽이 다를 수 있음), `max_det` 도달 시 조기 종료(결과 동일), 두 런타임의 부동소수점 차이.
- 검증한 후보 수 범위: 후보 0개, 약 5%, 약 50%, 거의 전부(640×640에서 25,200 앵커 중 20,000개 초과), 후보 45,000개(`max_nms` 30,000 초과), 서로 겹치지 않는 4,000개(`max_det` 1,000 절단). 모두 yolov5 원본과 동일한 결과.
- 보류: 성능·정확도·리소스 비교, 기본값 변경, Config·Infra 변경(모델 S3 저장·initContainer는 3c 필수 선행으로 기록).

## R-005. Stage 3a ONNX 변환 조건 — **결정** (2026-12-09, 사용자 A~H 승인)
- 채택: 동적 shape(batch·height·width), FP32, opset 17, simplify 끔, CPU. 격리 환경 `benchmarks/onnx/.venv`, 출력 `backend/models/onnx/`(Git 제외), 스크립트·README·manifest·requirements 고정 목록은 Git 추적.
- 이유: 현재 PyTorch 경로(AutoShape)는 32의 배수 직사각형 입력을 쓰므로, 정적 640×640은 전처리와 연산량이 달라 3b 비교가 공정하지 않다. simplify는 변환 결과를 가공하지 않은 기준 파일로 두기 위해 껐다(ORT가 로드 시 자체 최적화를 하며 슬림 효과는 3b에서 별도 변형으로 비교 가능).
- 대안(미채택): 정적 640, simplify 켬, FP16, INT8, NMS 포함 그래프.
- 보류: `onnxruntime`을 `backend/requirements`에 넣는 일은 3b에서 결정.
- 결과: `PROGRESS.md` Stage 3a 결과, `benchmarks/onnx/manifest.json`.

## R-004. 개발 서버 `localhost`와 `127.0.0.1` 접속 차이 — **원인 확인** (2026-12-09)
- 현상: `npm run dev`로 띄운 Vite 개발 서버가 `http://localhost:3000`에서는 열리고 `http://127.0.0.1:3000`에서는 연결이 거부된다(`curl` 종료 코드 7).
- 원인: Vite의 `server.host` 기본값은 `"localhost"`이고, Node.js가 `localhost`를 DNS 조회한 결과의 **첫 주소**(이 PC에서는 IPv6 `::1`)에만 바인딩한다. `netstat`에서 `[::1]:3000`만 LISTENING이고 `127.0.0.1:3000`은 없었다. Node 기본 조회 순서는 `verbatim`(OS가 준 순서 그대로)이며 이 PC의 `localhost`는 `[::1, 127.0.0.1]` 순서로 조회된다.
- 비교: Docker가 게시하는 포트(nginx 8080 등)는 IPv4·IPv6 모두에서 받으므로 `127.0.0.1:8080`도 열린다.
- 조치: 코드는 바꾸지 않았다(개발 편의 설정이며 `server.host: true` 등은 네트워크 노출 위험). 개발 서버에서는 `localhost:3000`을 쓰고, IPv4 주소가 꼭 필요하면 `npm run dev -- --host 127.0.0.1`로 실행한다. README에 기록.
- 한계: 다른 PC에서의 `localhost` 조회 순서는 확인하지 않았다(OS·hosts 설정에 따라 다를 수 있음).

## 기술 부채 (TD)
| ID | 내용 | 영향 | 해소 조건 |
|---|---|---|---|
| TD-001 | **ESLint 9.39.5는 지원이 종료된 버전**(설치 시 npm이 `no longer supported` 경고). ESLint 10은 `eslint-plugin-react` 7.37.5의 peer 범위(eslint ≤9)에 없어 쓰지 못했다 | 개발 도구 전용. 운영 번들·이미지에는 들어가지 않음. 보안 패치를 더 받지 못함 | `eslint-plugin-react`가 ESLint 10을 지원하면 eslint 10 + @eslint/js 10으로 올림. 대안: 사용하는 react 규칙이 3개뿐이므로 플러그인을 빼고 다른 방식(JSX 사용 인식 규칙 대체)으로 구성 — 재평가 시 결정 |
| TD-002 | ~~`react-router-dom` 7.8.2 audit high 2건~~ **해소(2026-12-09, 사용자 승인)**: 7.18.7로 업데이트. `npm audit` 0건, lint·build, 읽기 20/20·쓰기 9/9·실제 토큰 만료 통과 | — | 완료 |
| TD-003 | 브라우저 지원 하한이 Vite 기본값(Chrome·Edge 111, Firefox 114, Safari 16.4)으로 올라감 | 구형 브라우저 미지원 가능 | 필요 시 `build.target` 명시 |

---

## R-001. NAT Gateway 배치: dev 단일, prod AZ별 — **결정** (2026-12-09, 사용자)

- **결정**: dev는 한 AZ에 NAT Gateway 1개, prod는 AZ마다 1개(2 AZ → 2개).
- **배경**: 기존 구성은 NAT 1개(public 서브넷 a)를 모든 private 서브넷이 공유했다. 이 경우 a AZ에 장애가 나면 c AZ의 Pod도 ECR 이미지 Pull, SQS, Secrets Manager, STS 호출이 끊긴다.
- **동작 원리**: private 서브넷은 공인 IP가 없어 외부로 나갈 때 라우트 테이블의 `0.0.0.0/0 → NAT` 경로를 쓴다. NAT는 특정 AZ의 public 서브넷에 존재하는 AZ 단위 리소스다. prod는 AZ별 private 라우트 테이블을 만들어 각 AZ가 **자기 AZ의 NAT**로 나가게 한다.
- **대안**
  - 모든 환경 단일 NAT: 비용 최저, AZ 장애 시 전체 외부 통신 중단.
  - 모든 환경 AZ별 NAT: 가용성 최고, dev 비용 증가.
  - VPC Endpoint(SQS, ECR, STS, Secrets Manager 등)로 NAT 의존 축소: Interface Endpoint는 AZ·개수마다 시간당 과금되어 소규모에선 NAT보다 비쌀 수 있음(미계산).
- **Trade-off**: prod는 NAT 시간당 비용이 2배(≈ $0.059/h × 2, EIP 포함 추정)지만 AZ 간 데이터 전송이 줄고 AZ 독립성이 생긴다. dev는 비용 우선.
- **구현 방향**: Terraform 변수 `nat_gateway_mode = "single" | "per_az"`, AZ별 private 라우트 테이블.
- **한계**: NAT를 AZ별로 둬도 RDS Single-AZ 등 다른 단일 장애점이 남으면 시스템 전체 고가용성은 아니다.

## R-002. PyTorch vs ONNX Runtime 비교 방식 — **결정** (2026-12-09, 사용자)

- **결정**: 로컬에서는 `.onnx` 변환만 한다(Stage 3a). 성능·정확도 비교는 AWS 인프라 구축 후 실제 EC2(Worker 노드 타입)에서 한다(Stage 3b).
- **이유**: 로컬 PC와 EC2의 CPU(아키텍처, 코어 수, 터보·버스트 특성)가 달라 로컬 수치를 운영 의사결정 근거로 쓸 수 없다.
- **유의**: ONNX가 더 빠르다고 가정하지 않는다. burstable 인스턴스(예: m7i-flex)면 CPU 기준선이 변할 수 있어 측정 조건에 기록한다.

---

## 미결 결정 (REDESIGN_PLAN.md §6)

| ID | 내용 | 제안 | 상태 |
|---|---|---|---|
| D1 | 신규 AWS 계정 | 새로 만든 **Free plan 계정** 사용. 기존 `default` 프로필 계정은 **사용하지 않음** | **결정** 2026-12-09 (CLI 프로필 미구성) |
| D2 | Dev/Prod 계정·클러스터 분리 방식 | 같은 계정, 환경별 독립 스택, 동시 기동 안 함 | 미결 |
| D3 | Phase 2에서 쓰지 않고 Phase 2 동작에 영향 없는 기능 제거(동기 API, Prototype·Phase 1 포함) | 태그 보존 후 제거, 삭제 목록은 Stage 1 세부 계획에서 보고 | **결정** 2026-12-09 |
| D4 | 가비아 도메인 재사용·NS 변경 | 재사용 | 미결 |
| D5 | 계획 문서 위치·Git 추적 | 기본은 App `docs/`에 두고 Git에 올리지 않음. **예외(사용자 결정 2026-12-09)**: 민감정보가 없는 `docs/PROGRESS.md`, `docs/DECISIONS.md`, `docs/STAGE2_DETAIL.md`, `docs/measurements/stage2/RESULTS.md`와 회귀 스크립트(`integration/frontend/`)는 Git으로 관리. `REDESIGN_PLAN.md`, `AWS_SETUP_CHECKLIST.md`, `HANDOFF.md` 등은 계정 식별 정보가 섞여 있어 로컬에 둔다. 새 내용을 추가할 때마다 계정 ID·ARN·도메인·토큰·개인정보 검사 후 커밋 | **결정** 2026-12-09 (갱신) |
| D6 | Public Config repo 식별자 노출 | 신규 계정부터 분리 | 미결 |
| D7 | CloudWatch Container Insights 유지 여부 | Loki 도입 후 제거 | 미결 |
| D8 | Karpenter Spot 허용 | Worker NodePool만 검토 | 미결 |
| D9 | Phase 1 최종 커밋 확정 | 후보 diff 검토 후 태그 | 미결 |
