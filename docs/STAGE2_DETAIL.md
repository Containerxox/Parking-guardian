# Stage 2 세부 계획: CRA → Vite (승인 대기)

작성: 2026-12-09 · 로컬 전용(`docs/`는 Git 제외) · 상태: **계획만 작성, 구현 시작 안 함**

## 1. 목표와 범위
- 목표: `react-scripts` 제거, Vite로 빌드·개발 서버 전환. **UI·라우팅·인증·API 호출 로직은 바꾸지 않는다.**
- 범위 밖: 새 기능, 디자인 변경, 코드 리팩터링, Config·Infra 저장소 변경(Config는 §6에 별도 승인 항목으로만 기록).

## 2. 현재 상태 (코드로 확인한 사실)
| 항목 | 현재 |
|---|---|
| 소스 | `src/` 36개 파일 약 4,500줄. **JSX가 모두 `.js`**(진입점 `src/index.js`, `App.js` 포함) |
| 환경변수 | `process.env.REACT_APP_API_BASE` — `src/api/client.js:6` 한 곳. 그 외 `process.`/`PUBLIC_URL` 사용 없음(src) |
| 정적 자원 | `src/logo.png`(Login.js에서 import), `public/`에 favicon, logo192/512, manifest.json, robots.txt |
| `public/index.html` | `%PUBLIC_URL%` 3곳 + CRA 안내 주석 |
| 테스트 | **0개.** testing-library 4개, web-vitals는 설치만 됨(web-vitals는 코드에서 안 씀) |
| ESLint | `package.json`의 `eslintConfig`(`react-app`, `react-app/jest`)뿐. lint 스크립트 없음 |
| Dockerfile | `node:22-alpine` 빌드 → `ARG REACT_APP_API_BASE=/api/v1` → `/app/build` 복사 → nginx-unprivileged(8080) |
| nginx(App) | `/static/` 1년 immutable 캐시(CRA 경로), `/api/`→`http://backend:5000`, SPA `try_files` |
| nginx(Config) | `apps/parking-guardian/nginx.conf`(ConfigMap)에 `/static/` 규칙 있음. `/api` 프록시 없음(ALB가 라우팅) |
| 기준 빌드 | `frontend/build/`는 **10-25 산출물로 오래됨**(JS 296 KB, CSS 16 KB, 소스맵 별도). 기준선은 현재 소스로 **다시 빌드해서** 잰다 |
| 백엔드 CORS | `CORS_ORIGINS` 기본 `http://localhost:3000` |

## 3. 버전 선택 (npm 레지스트리 조회, 2026-12-09)
Node 로컬 v22.15.0, 컨테이너 `node:22-alpine`.
| 패키지 | 최신 | Node 요구 / 호환 | 판단 |
|---|---|---|---|
| vite | 8.4.2 | `^20.19 \|\| >=22.12` → 22.15 충족 | 채택 |
| @vitejs/plugin-react | 6.3.1 | peer `vite ^8` | vite 8과 짝 |
| vitest(선택) | 5.1.2 | `^22.12 …`, peer vite 6~8 | 테스트 승인 시 |
| eslint | 10.16.0 | — | flat config. 아래 위험 참고 |
| eslint-plugin-react-hooks | 7.1.1 | peer eslint ≤10 | 사용 가능 |

주의: 위는 레지스트리 메타데이터 확인이지 **설치·빌드로 검증한 것이 아니다.** 설치 후 `npm run build`가 통과해야 확정한다. Vite 8은 Rolldown 기반이라 6/7과 내부가 다르다. 막히면 Vite 7로 한 단계 낮추는 대안을 쓴다(그때 이유 기록). `react-scripts` 5의 Node 22 `node:22-alpine` 태그는 부동이므로 Dockerfile의 Node 버전 고정 여부도 §8 질문에 포함.

## 4. 설계 결정 (제안)
1. **JSX 확장자**: `.js` → `.jsx` 개명 후 Vite 기본 동작 사용(대안: esbuild/oxc loader로 `.js`를 JSX 처리 — diff는 작지만 비표준 설정이 영구히 남음). **제안: 개명, 단 개명만 하는 별도 커밋**(git mv라 이력 추적 유지, import 경로는 확장자 없이 쓰는지 확인 필요 — `./App`은 해석되지만 `.js` 명시 import가 있으면 수정).
   - 개명 대상: JSX를 포함한 파일만(순수 로직 `api/client.js`, `utils/*`, `hooks/useLoad.js`는 `.js` 유지)해서 diff·위험 최소화. 이 분류는 구현 시 파일별로 확인.
2. **환경변수**: `REACT_APP_API_BASE` → `VITE_API_BASE`, `client.js:6`을 `import.meta.env.VITE_API_BASE`로. **기본값은 `/api/v1`**(상대경로)로 바꿔 Dev/Prod 동일 이미지 목표에 맞춘다. 현재 코드 기본값은 `http://localhost:5000/api/v1`이므로 **동작 변경**이다(로컬에서 Vite 서버를 쓸 때 proxy가 필요해짐) → 승인 항목.
3. **개발 서버**: `server.port: 3000`(백엔드 CORS 기본값 유지) + `server.proxy['/api'] → http://localhost:5000`. 상대경로+proxy면 CORS도 우회되지만 기존 CORS 설정은 건드리지 않는다.
4. **출력**: `dist/`, 해시 파일은 `/assets/`. 소스맵은 CRA 기본(운영 빌드에도 생성)과 다르게 Vite 기본(생성 안 함)을 따른다 → 운영 이미지 크기 감소, 별도 항목으로 기록.
5. **정적 자원**: `public/`은 그대로 두면 `dist/` 루트로 복사됨. `index.html`은 `frontend/` 루트로 이동, `%PUBLIC_URL%/` 제거(`/favicon.ico` 등 절대경로), `<script type="module" src="/src/index.jsx">` 추가, CRA 안내 주석 삭제. `manifest.json`의 "Create React App Sample" 이름은 **그대로 두고** 언급만(요청 범위 밖, 필요시 별도).
6. **nginx(App)**: `/static/` → `/assets/`. 나머지(`/api/`, resolver, SPA fallback, 8080) 불변. Compose의 `backend` 별칭 유지.
7. **ESLint**: `eslintConfig` 제거, `eslint.config.js`(flat) + `@eslint/js`, `eslint-plugin-react-hooks`, `globals`. 현 `react-app` 프리셋과 규칙이 똑같지는 않으므로 **전후 경고 수를 비교해 기록**(규칙을 느슨하게 맞추려 하지 않음). `npm run lint` 추가.
8. **제거**: `react-scripts`, `web-vitals`(미사용 확인 후, 승인 항목), `@testing-library/*`는 테스트 승인 여부에 따라 유지/제거.
9. **package.json**: `scripts`: `dev`, `build`, `preview`, `lint`(+ 승인 시 `test`). `browserslist`는 Vite가 읽지 않으므로 제거하고 대신 `build.target` 기본값 사용(지원 브라우저 하한이 달라짐 → 한계로 기록).

## 5. 작업 순서와 커밋 분할
브랜치: **`redesign/stage2`를 `redesign/stage1`에서 분기**(제안. Stage 1이 병합 보류라 stage1 위에 쌓는다). 모든 push는 `git push origin <브랜치>:<브랜치>` 명시형. develop/main 병합 금지(CI가 옛 AWS 역할로 실행됨).

| # | 작업 | 커밋 | 검증 |
|---|---|---|---|
| 0 | **기준선 측정**(CRA, 코드 변경 없음): 클린 `npm ci` + `npm run build` 시간 3회, 번들 크기(raw/gzip), 이미지 크기, `npm audit` 요약, 수동 회귀 체크리스트 | 없음(문서만) | 결과를 `docs/measurements/`에 원본과 함께 보존 |
| 1 | JSX 파일 `.js`→`.jsx` 개명(내용 변경 없음) | 1 | CRA 빌드가 여전히 통과(개명만으로 깨지지 않음 확인) |
| 2 | Vite 도입: package.json, 의존성, `vite.config.js`, `index.html` 이동, `import.meta.env`, `.env.example`, `.gitignore`·`.dockerignore` | 2 | `npm run build`, `npm run dev` 기동, 브라우저 동작 |
| 3 | Dockerfile(`dist`, ARG 이름), nginx `/assets/` | 3 | 이미지 빌드, Compose 회귀, SPA 새로고침 |
| 4 | ESLint flat config, `lint` 스크립트 | 4 | `npm run lint` |
| 5 | (승인 시) Vitest 스모크 테스트 | 5 | `npm test` |
| 6 | 전후 비교 기록, `PROGRESS.md`·`DECISIONS.md` 갱신 | 문서만 | — |

CI(`build-push.yml`) frontend 매트릭스는 `context: ./frontend`, target 없음이라 **변경 불필요**로 보이나, Dockerfile이 빌드 결과를 내는지 확인해야 한다(워크플로 파일은 수정하지 않는 것이 목표).

## 6. 영향 파일
**App(`frontend/`)**: `package.json`, `package-lock.json`(대규모), `index.html`(신규), `public/index.html`(삭제), `vite.config.js`(신규), `eslint.config.js`(신규), `src/**` 개명(JSX 파일), `src/index.jsx`, `src/api/client.js`(1줄), `Dockerfile`, `nginx.conf`, `.env.example`, `.gitignore`, `.dockerignore`.
**App 루트**: `docker-compose.yml` — 변경 없을 가능성이 높음(빌드 ARG를 안 넘김). 확인 후 판단. `README.md`의 프런트엔드 실행 설명이 있으면 수정.
**Config**: `apps/parking-guardian/nginx.conf`의 `/static/` → `/assets/`(Config `main`은 Argo CD 대상). **이번 Stage에서 수정하지 않는 것을 제안**: 클러스터가 없고, Config 변경은 별도 승인 대상이며, 이미지 배포 시점(Stage 5/6)에 함께 바꾸는 게 일관적이다. 대신 `PROGRESS.md`에 "프런트 이미지를 배포하기 전에 반드시 Config nginx도 변경" 선행조건으로 기록. (바꾸지 않고 이미지만 배포하면 해시 파일의 장기 캐시가 빠지는 성능 저하가 생길 뿐 기능은 깨지지 않는다.)
**Infra**: 없음.

## 7. 회귀 체크리스트 (Step 0에서 CRA로 먼저 실행해 기준 기록 → Step 2·3에서 Vite로 동일 실행)
Compose 스택(`docker compose up -d --build`, 화면 8080)에서 브라우저로:
1. 로그인 성공/실패 메시지 · 2. 새로고침 후 로그인 유지(refresh 쿠키) · 3. Access Token 만료 후 401 → refresh → 재시도(만료는 JWT 수명 설정을 줄이거나 토큰 폐기로 유발) · 4. 로그아웃 후 보호 라우트 접근 차단 · 5. 권한별 화면(운영자 `super@pg.local`, 회사 관리자 `kim@a.com`) · 6. 위반 목록·상세·메모 · 7. 증거 이미지 표시(이미지 URL이 8080 기준으로 만들어지는지) · 8. 딥링크 새로고침(예: `/violations`) 200 · 9. 존재하지 않는 경로 · 10. 403 화면 · 11. 알림 · 12. 해시 파일의 캐시 헤더(`curl -I`).
이 체크리스트는 사람 눈으로 하는 부분이 있다. 브라우저 자동화 도구(claude-in-chrome)로 가능한지 시작 시 확인하고, 불가하면 **사용자가 직접 클릭**하는 항목을 구분해 요청한다. 실행하지 않은 항목을 통과로 기록하지 않는다.
시드 데이터가 비어 있으면 위반 화면 검증용 데이터가 필요하다(`integration/phase2` 시나리오 또는 PC 시뮬레이터로 생성 — 개발 DB가 아닌 `pg-phase2` 스택에서만).

## 8. 위험과 대응
| 위험 | 대응 |
|---|---|
| Vite 8(Rolldown)·플러그인 6의 신생 버전 이슈 | 설치 후 빌드로 검증, 실패 시 Vite 7 + plugin-react 5로 하향하고 이유 기록 |
| 개명 diff 비대 | 개명 전용 커밋, `git mv`, 내용 변경 금지 |
| `process.env` 잔존 → 런타임 `process is not defined` | 전체 grep으로 1곳 확인됨, 빌드 후 번들에서도 `process.env` 검색 |
| 환경변수 치환이 빌드 시점 → 이미지 하나로 Dev/Prod 불가 | 기본값 `/api/v1` 상대경로 + 같은 도메인 라우팅이므로 빌드 인자 없이 동일 이미지. 도메인이 다른 배치는 이 설계 밖(한계) |
| SPA 새로고침 404 | nginx `try_files` 유지, 체크리스트 8번 |
| `/static/`→`/assets/` 변경 누락 시 캐시 규칙 소실 | 체크리스트 12번, Config 선행조건 기록 |
| eslint 10 + 플러그인 호환 | 설치 시 peer 경고 확인, 실패하면 eslint 9로 |
| 소스맵·browserslist 제거로 인한 동작 차이 | 한계로 기록 |
| 이미지 빌드가 느리거나 `npm ci`의 캐시 마운트 | 기존 `--mount=type=cache` 유지 |
| 서비스 로직(JS) 회귀 | 개명·치환 외 로직 파일 diff 0줄을 `git diff --stat`로 확인 |

## 9. 완료 기준
- `package.json`·lockfile에 `react-scripts` 0 (`npm ls react-scripts` 비어 있음).
- `npm ci && npm run build && npm run lint` 통과, 빌드 산출물에 `process.env` 없음.
- 회귀 체크리스트 전 항목: 통과/미실행을 항목별로 표기, 미실행 0이 목표.
- Docker 이미지가 `/api/v1` 상대경로로 동작(빌드 인자 없이), Compose에서 `/` 200, 딥링크 200, `/assets/*` 캐시 헤더 확인.
- 전후 비교표(빌드 시간 3회 중앙값, 번들 raw/gzip, 이미지 크기, `npm audit` 건수, 의존성 설치 수 878개 vs 신규)와 측정 조건·원본 보존.
- 로직 파일(`api`, `state`, `routes`, `hooks`, `utils`)의 변경이 `import.meta.env` 1줄 외 없음.
- App 백엔드·장비 테스트는 영향 범위 밖이므로 재실행하지 않되, Compose 스택으로 API 연동만 확인.

## 10. 승인이 필요한 항목 (결정 요청)
| # | 질문 | 제안 |
|---|---|---|
| A | 작업 브랜치 | `redesign/stage1`에서 `redesign/stage2` 분기 |
| B | JSX 처리 | `.jsx` 개명(JSX 포함 파일만, 별도 커밋) |
| C | `API_BASE` 기본값을 `http://localhost:5000/api/v1` → `/api/v1`로 변경(동작 변경) + dev proxy 3000→5000 | 변경 |
| D | Vitest 스모크 테스트 추가(로그인·토큰 갱신·라우트 가드) | 이번엔 보류하고 체크리스트(수동/브라우저)로 대체, 필요하면 Stage 2 마지막에 별도 승인. 근거: 요청하지 않은 기능 추가 우려, 테스트 0개 상태에서 자동화 투자 대비 범위 |
| E | `web-vitals`·미사용 testing-library 제거 | web-vitals 제거(미사용 확인 후), testing-library는 D 결정에 따름 |
| F | Config `nginx.conf` 변경 | Stage 2에서는 안 함, Stage 5 전 선행조건으로 기록 |
| G | `browserslist` 제거·소스맵 미생성 | 수용 |
| H | Dockerfile Node 베이스(`node:22-alpine`) 고정 여부 | 현행 유지(범위 밖) |
| I | 회귀 체크리스트 실행 방법 | 브라우저 자동화가 되면 자동, 아니면 사용자 클릭 항목 분리 |
