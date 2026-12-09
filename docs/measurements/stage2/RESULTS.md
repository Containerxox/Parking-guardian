# Stage 2 측정·검증 결과 (CRA → Vite)

측정일: 2026-12-09 · 원본 로그·JSON은 이 폴더(`docs/measurements/stage2/`). 로컬 전용(Git 제외).

## 1. 측정 조건
- PC: Intel i5-10210U, Windows 11, Node v22.15.0, npm 10.9.2, Docker Desktop 29.4.2 (`env.txt`)
- 이 PC 한 대에서 CRA 기준선과 Vite를 같은 순서로 측정(다른 부하를 일부러 걸지 않았으나 통제하지는 않음 → 오차 있음)
- CRA 기준선: 커밋 `0e899e9` 이전의 소스(`redesign/stage1` 소스에 개명만 한 상태와 동일, 개명 후에도 CRA 빌드 통과 확인). 측정 시점의 `node_modules`는 `npm ci`로 새로 설치
- 도구(Git 추적): `integration/frontend/timeit.js`(시간), `sizes.js`(크기), `regress.js`(읽기 회귀), `writes.js`(쓰기), `expiry.js`(실제 토큰 만료)

## 2. 빌드 시간 (같은 PC, 같은 Node)
| 항목 | CRA 5 | Vite 8 | 비고 |
|---|---|---|---|
| `npm ci` (node_modules 삭제 후) | 128.5초 | 45.4초 | Vite는 ESLint 포함. npm 캐시 상태는 통제하지 않음 |
| `npm run build` 1회차 | 109.0초 | 4.6초 / 8.7초 | CRA는 babel-loader 캐시가 비어 있던 첫 빌드. Vite는 Step 2 직후 / ESLint 설치 후 재설치 직후 |
| `npm run build` 2·3회차 | 28.2초 / 25.8초 | 2.1초~2.6초 | 위와 같은 조건의 반복 (Vite 2.08, 2.61, 2.63, 2.25) |
| `docker build --no-cache` (frontend 이미지) | 148.4초 | 17.5초 | `--no-cache`여도 `RUN --mount=type=cache`의 npm 캐시는 유지되므로 두 값 모두 패키지 내려받기 시간이 일부 빠져 있음 |
| `npm run lint` | (스크립트 없음) | 23.0초 | |

## 3. 번들 크기 (`tools/sizes.js`, gzip은 Node zlib 기본값)
| 항목 | CRA | Vite | 변화 |
|---|---|---|---|
| JS (raw / gzip) | 295,964 / 86,334 B | 275,281 / 82,716 B | -7.0% / -4.2% |
| CSS (raw / gzip) | 16,493 / 4,190 B | 15,759 / 4,022 B | -4.5% / -4.0% |
| 소스맵 | 1,507,444 B (운영 빌드에도 생성) | 없음(기본값) | |
| 빌드 폴더 합계 | 2,028 KB (`du`, 컨테이너 안) | 508 KB | |
| 이미지 크기 (`docker image inspect`) | 26,221,160 B | 25,861,452 B | -1.4% |
| `node_modules` 최상위 폴더 수 | 878 | 234 | |
- CRA와 Vite의 번들러·압축기가 달라 JS 크기 차이를 "더 최적화됨"으로 단정하지 않는다. 코드 분할(code splitting)은 둘 다 쓰지 않음(JS 1개).
- 같은 소스를 로컬과 Docker(Linux)에서 빌드해도 해시 파일명이 같음(`index-DWmQAY3s.js`) → 재현 가능. CRA는 로컬(`main.5349cd6f.js`)과 Docker(`main.7a57cea2.js`)가 달랐음.

## 4. npm audit (자동 수정 안 함)
| | CRA | Vite |
|---|---|---|
| 전체 | 94건 (low 6, moderate 46, high 38, critical 4) | **2건 (high 2)** |
| 운영 의존성만 | 94건(react-scripts가 dependencies에 있었음) | 2건 |
- 남은 2건은 `react-router` / `react-router-dom`(설치 7.8.2, high, XSS·외부 리다이렉트·turbo-stream 등 4개 권고). `fixAvailable: true`, 같은 메이저의 최신 7.18.7로 올리면 해소될 것으로 보이나 **적용하지 않았다**(사용자 지시: 강제 업데이트 금지, 기능 버전을 바꾸는 일은 별도 결정). 이 SPA 구성에서 실제로 악용 가능한지는 확인하지 않았다.
- `npm outdated`: react/react-dom 19.1.1(최신 19.3.1), eslint 9.39.5(최신 10.16.0). 변경하지 않음.

## 5. 호환성 (Vite 8.4.2 + @vitejs/plugin-react 6.3.1)
| 환경 | 방법 | 결과 |
|---|---|---|
| 로컬 Windows (Node 22.15.0) | `npm ci`, `npm run build`, `npm run dev`, `npm run lint` | 통과 |
| Docker (`node:22-alpine` = Node v22.23.5, Linux) | `docker build`(Compose의 frontend 이미지로 사용) | 통과 |
| CI 대리 검증: `git archive HEAD frontend` → 깨끗한 `node:22-alpine`에서 `npm ci && npm run lint && npm run build` | `ci-sim-linux.log` | 통과 |
| **실제 GitHub Actions** | **실행하지 않음** | 워크플로(`build-push.yml`)는 develop/main push에서만 돌고, 옛 AWS 역할로 ECR push·Config 갱신을 시도하므로 의도적으로 돌리지 않았다. 워크플로 파일은 수정하지 않았으며 `./frontend` 컨텍스트를 그대로 Dockerfile로 빌드하는 구조라 위 Docker 빌드와 같은 경로다. 실제 실행은 Stage 6 이후 확인 필요 |
- Vite 8.4.2 요구 Node: `^20.19.0 || >=22.12.0`(레지스트리 메타데이터), plugin-react 6.3.1 peer: `vite ^8.0.0`. 실제 설치·빌드로 위 3개 환경에서 확인.
- ESLint는 eslint-plugin-react 7.37.5의 peer 범위가 eslint 9까지여서 eslint 9.39.5를 사용(최신은 10). 설치 중 `eslint@9.39.5 no longer supported` 경고가 뜬다 → 미해결 사항.

## 6. 회귀 체크리스트 (Playwright + Chromium 159 headless, `tools/regress.js`, 19개 점검)
같은 시나리오·같은 데이터로 3번 실행. 데이터: 회사 관리자 `kim@a.com`, 운영자 `super@pg.local`, 위반 2건(증거 이미지 있음).
| 대상 | 접속 주소 | 결과 |
|---|---|---|
| CRA 빌드 + nginx(Compose) | http://127.0.0.1:8080 | 19/19 통과 (`regress-cra.json`) |
| Vite `npm run dev` + proxy → API | http://localhost:3000 | 19/19 통과 (`regress-vite-dev.json`) |
| Vite 빌드 + nginx(Compose) | http://127.0.0.1:8080 | 19/19 통과 (`regress-vite-nginx.json`) |

점검 항목: 로그인 실패 메시지 / 회사 관리자 로그인 / 새로고침 후 세션 복구(refresh 쿠키) / 위반 목록 / 증거 이미지(`image-url` → 실제 로드) / 위반 상세 모달 / **토큰 만료(401) → `/auth/refresh` → 재시도** / 딥링크 새로고침 3개(`/violations`, `/parking-lots`, `/notifications`) / 권한 없는 경로 → `/403` / 없는 경로 / 로그아웃 / 로그아웃 후 보호 라우트 차단 / 운영자 로그인과 화면 4개 / 예상 밖 콘솔 오류 없음.

한계(검증하지 않은 것):
- **토큰 만료는 실제 15분 만료가 아니라 다음 요청 1회를 401로 바꿔서 시험했다**(`page.route`). 클라이언트의 refresh·재시도 코드 경로는 같지만 서버의 JWT 만료 처리는 이 시험이 아니다.
- 메모 작성, 확인·해결·재오픈 버튼, 알림 읽음, 회사·장비·주차장 생성 폼 등 **쓰기 동작은 시험하지 않았다**(화면 코드는 건드리지 않았고 파일 내용은 개명만 했다).
- 모바일 화면·다른 브라우저(Firefox, Safari)는 시험하지 않았다.
- `regress.js` 판정 기준은 URL·HTTP 상태·DOM 존재 위주이며 화면 스크린샷 비교는 하지 않았다.
- 사람이 직접 클릭해 본 것은 없다(전부 자동화).
- 시험 중 로컬 에뮬레이터의 시험 데이터를 손봤다: Compose의 Moto(S3)가 메모리 저장소라 재기동 때 증거 사진이 사라져 있던 위반 #1에 위반 #2의 사진을 복사해 넣었다(로컬 에뮬레이터 한정, AWS 아님). 위반 #2는 PC 시뮬레이터(`device/pc_event_test.py`)가 만들었다.

### 헤더 점검 (`curl -I`, `*-headers.txt`)
| 항목 | CRA | Vite |
|---|---|---|
| 해시 파일 | `/static/js/main.*.js` 200, `max-age=31536000`, `public, immutable` | `/assets/index-*.js` 200, 동일 |
| `index.html` | 200 `no-cache` | 200 `no-cache` |
| `/violations` (SPA fallback) | 200 | 200 |
| `/assets/none.js` | — | 404 (nginx 기본 404 페이지. SPA 화면으로 대체되지 않음) |
| `/api/v1/auth/me` (nginx → API) | 401 | 401 (인증 없음이므로 정상) |
- Vite 번들 안에 `process.env`, `localhost:5000`, `REACT_APP` 문자열 0건. `/api/v1` 상대경로 1건.

## 7. 브라우저 지원 범위 (browserslist 제거 전후)
| | 제거 전 (CRA `browserslist.production` = `>0.2%, not dead, not op_mini all`) | 제거 후 (Vite 8 기본 `build.target = 'baseline-widely-available'`) |
|---|---|---|
| 결정 방식 | caniuse-lite 사용 통계로 계산(설치된 데이터가 **15개월 전 것**이라는 경고가 떴음) | Vite가 정한 고정 하한 |
| Chrome | 109 이상 (실제 목록: 109, 112, 125, 131, 135~138) | 111 이상 |
| Edge | 137 이상 | 111 이상 |
| Firefox | 140 이상 | 114 이상 |
| Safari / iOS Safari | Safari 18.5, iOS 11.0~11.2 포함(11.0, 15.6, 16.6, 17.6, 18.x) | 16.4 이상 |
| 기타 | Samsung 28, Opera Mobile 80, UC 15.5, Android WebView 139 | 목록 없음 |
- 목록 원본: `cra-browserslist-prod.txt`(27개 항목), Vite 값은 `node_modules/vite/dist/node/chunks`의 `ESBUILD_BASELINE_WIDELY_AVAILABLE_TARGET`(chrome111, edge111, firefox114, safari16.4, ios16.4).
- **실질 차이**: Chrome 109~110과 iOS Safari 16.3 이하(11.x, 15.x)는 CRA가 대상에 넣었지만 Vite 기본값은 대상 밖이다. 이 브라우저들에서 실제로 화면이 깨지는지는 **확인하지 못했다**(실기기·구형 브라우저 시험 없음). Firefox 114~139처럼 CRA 목록에 없던 구간은 Vite 쪽이 더 넓다.
- 대응: 현재 사용자는 관리자 웹이라 영향이 작다고 보나 근거는 없으므로 한계로 기록한다. 더 넓혀야 하면 `build.target`을 명시한다(필요시 별도 결정).

## 8. 미해결·주의
1. (해결: §9, 앱 이름을 Parking Guardian으로 변경) `public/manifest.json`에 CRA 샘플 문자열(`"name": "Create React App Sample"`, `"short_name": "React App"`)이 남아 있다. PWA 이름이라 사용자에게 보일 수 있고, 지시("UI 변경 금지") 범위를 고려해 **그대로 두었다**. 바꿀지 결정 필요.
2. Config 저장소 `apps/parking-guardian/nginx.conf`의 `/static/` → `/assets/` 변경은 **Stage 5 필수 작업**(이미지 배포 전).
3. react-router audit high 2건, eslint 9 지원 종료 경고.
4. 실제 GitHub Actions 빌드는 실행하지 않음.
5. 토큰 만료는 주입한 401로 시험, 쓰기 동작·구형 브라우저·모바일 미시험.
6. `docs/` 안의 이 결과 파일들은 Git에 없다(`.gitignore`).


## 9. 후속 검증 (사용자 검토 후, 2026-12-09)

### 9.1 쓰기 기능 (`writes.js`, Vite 빌드 + nginx(Compose), 원본 `writes2-*.json`)
| ID | 점검 | 결과 |
|---|---|---|
| W1 | 위반 확인(acknowledge) → POST 200, 버튼 사라짐 | 5개 환경 통과 |
| W2 | 처리 완료 모달에 메모 입력 → POST resolve 200 | 통과 |
| W3 | 처리 이력 탭에서 메모 문구 표시 | 통과 |
| W6 | 운영자 상태 복구: 사유 없이 제출하면 거부(알림), 입력하면 POST reopen 200 | 통과 |
| W7 | 회사 등록 | 통과 |
| W8 | 회사 관리자 계정 생성 | 통과 |
| W4 | 주차장 등록(운영자의 회사 상세 화면) | 통과 |
| W5 | 구역 추가, 장비 등록 후 API Key(`pgk_...`) 한 번 표시 | 통과 |
| W9 | W8에서 만든 계정으로 로그인 | 통과 |
환경: Chromium, Firefox, WebKit, iPhone 13(WebKit 에뮬레이션), Pixel 7(Chromium 에뮬레이션) 각 9/9 통과, SKIP 0.
시험 전 매번 `violations.status`를 SQL로 `NOTIFIED`로 되돌려 W1을 반복 가능하게 했다(로컬 에뮬레이터 DB).
제외: 알림 읽음 처리, 회사·장비·관리자 **수정**(상태 변경, 비밀번호 변경, 키 재발급), 주차장 배정 등은 시험하지 않음.

### 9.2 실제 토큰 만료 (`expiry.js`, Chromium, `expiry-chromium.json`)
- API를 `ACCESS_TOKEN_MINUTES=1`(compose override)로 재기동 → 로그인(`expires_in=60`) → 70초 대기.
- 화면이 스스로 부르는 알림 조회가 `GET /notifications 401` → `POST /auth/refresh 200` → `GET /notifications 200`, 이후 목록 새로고침 200. 로그인 상태 유지, 로그인 화면으로 가지 않음 → **통과**.
- 처음 시도에서는 대기 중에 알림 조회가 이미 갱신을 끝내 버려 클릭 시점엔 401이 없었다(스크립트 판정 기준을 "로그인 이후 전체 호출 순서"로 바꿈, 판정이 느슨해진 것은 아니며 순서 401 → refresh 200 → 성공을 모두 요구).
- 시험 후 `docker compose up -d api`로 override 없이 복구, `ACCESS_TOKEN_MINUTES` 미설정(기본 15분) 확인.

### 9.3 브라우저·모바일 (`regress.js`, 읽기 20개, 원본 `regress2-*.json`)
| 환경 | 결과 |
|---|---|
| Chromium 159 | 20/20 |
| Firefox | 20/20 |
| WebKit 27.2 | 20/20 |
| iPhone 13 에뮬레이션(WebKit) | 20/20 (가로 넘침 없음) |
| Pixel 7 에뮬레이션(Chromium) | 20/20 |
- 모바일 화면(iPhone 13)을 캡처해 육안으로 확인: 상단 메뉴·탭·카드·이미지가 한 열로 정렬되고 잘리지 않음.
- 한계: 에뮬레이션이며 실기기·실제 Safari 앱이 아님. 구형 브라우저(Chrome 109~110, iOS 16.3 이하)는 시험하지 않음.

### 9.4 react-router (임시 복사본, 적용 안 함)
`git archive`한 트리를 임시 폴더에 풀어 `react-router-dom@7.18.7`로 올린 뒤: `npm audit` 0건, `lint` 통과, `build` 통과(JS 281.57 KB / gzip 85.49 KB), dev 서버 회귀 20/20(`regress2-reactrouter-7.18.7-dev.json`). 저장소에는 적용하지 않았다.
