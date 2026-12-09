# 프런트엔드 회귀 점검 (Playwright)

화면(React + Vite)을 실제 브라우저로 돌려 보는 점검 스크립트다. 앱 의존성(`frontend/package.json`)과 분리되어 있다.
**로컬 Compose 스택(`pg-phase2`)에서만 쓴다.** 쓰기 점검은 회사·관리자·주차장 등을 실제로 만들고 지우지 않는다.

## 준비
```powershell
cd integration/frontend
npm install
npx playwright install chromium firefox webkit
docker compose up -d --build          # 저장소 루트에서. 화면 http://127.0.0.1:8080
```
점검할 위반 데이터가 필요하다. `device/pc_event_test.py`로 위반을 하나 만든다(`device/README.md` 참고).
계정은 로컬 데모 시드(`backend/README.md`)를 쓴다. 비밀번호를 바꿨다면 `SEED_PASSWORD`로 지정한다.

## 스크립트
| 파일 | 내용 | 실행 |
|---|---|---|
| `regress.js` | 읽기 회귀 20개: 로그인 실패·성공, 세션 복구, 401→refresh→재시도(주입), 위반 목록·이미지·상세, 딥링크 새로고침, 권한·403, 로그아웃, 운영자 화면, 모바일 가로 넘침, 콘솔 오류 | `node regress.js <화면 주소> <결과.json>` |
| `writes.js` | 쓰기 9개: 위반 확인, 처리 완료+메모, 상태 복구, 회사·관리자·주차장·구역·장비 등록, 새 계정 로그인 | `node writes.js <화면 주소> <결과.json>` |
| `expiry.js` | 실제 Access Token 만료 후 자동 갱신. **API를 `ACCESS_TOKEN_MINUTES=1`로 띄워야 한다**(compose override). 70초 걸림 | `node expiry.js <화면 주소> <결과.json>` |
| `timeit.js`, `sizes.js` | 명령 실행 시간 / 빌드 폴더의 raw·gzip 크기 측정 | `node timeit.js <로그> <명령...>`, `node sizes.js <폴더>` |

환경변수: `BROWSER=chromium|firefox|webkit`, `DEVICE="iPhone 13"`처럼 Playwright 기기 이름.
예: `BROWSER=webkit DEVICE="iPhone 13" node regress.js http://127.0.0.1:8080 out.json`

개발 서버를 점검할 때는 `http://localhost:3000`을 쓴다. Vite는 `::1`(IPv6)에만 바인딩되어 `127.0.0.1:3000`으로는 열리지 않는다.
`writes.js`는 확인 버튼을 누를 수 있는 미확인 위반이 있어야 W1이 실행된다(없으면 SKIP으로 표시).

## 한계
- DOM 구조(클래스 이름)에 의존한다. 화면을 크게 바꾸면 고쳐야 한다.
- 에뮬레이션(WebKit, 기기 프로필)이며 실기기·실제 Safari 앱 시험이 아니다.
- 스크린샷 비교, 접근성, 성능 점검은 하지 않는다.
