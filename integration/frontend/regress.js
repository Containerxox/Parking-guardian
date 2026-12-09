// 회귀 체크리스트 자동 실행. 사용법: node regress.js <BASE_URL> <결과JSON 경로>
// BASE_URL: 화면 주소 (예: http://127.0.0.1:8080 = nginx, http://localhost:3000 = vite dev)
// 환경변수 BROWSER=chromium|firefox|webkit (기본 chromium), DEVICE=Playwright 기기 이름(예: 'iPhone 13', 'Pixel 7')
const pw = require('playwright');
const fs = require('fs');
const [BASE, OUT] = process.argv.slice(2);
const PW = process.env.SEED_PASSWORD || 'Passw0rd!'; // 로컬 데모 기본값. 시드 비밀번호를 바꿨다면 SEED_PASSWORD 로 지정
const results = [];
const rec = (id, name, ok, detail = '') => { results.push({ id, name, ok, detail }); console.log(`${ok ? 'PASS' : 'FAIL'} ${id} ${name} ${detail}`); };

(async () => {
  const browser = await pw[process.env.BROWSER || 'chromium'].launch();
  const ctx = await browser.newContext(process.env.DEVICE ? pw.devices[process.env.DEVICE] : {});
  const page = await ctx.newPage();
  const consoleErrors = [];
  page.on('console', m => { if (m.type() === 'error') consoleErrors.push(m.text()); });
  page.on('pageerror', e => consoleErrors.push('pageerror: ' + e.message));
  const apiCalls = [];
  page.on('response', r => { const u = r.url(); if (u.includes('/api/v1/')) apiCalls.push(`${r.request().method()} ${new URL(u).pathname} ${r.status()}`); });
  const login = async (email, pw) => {
    await page.goto(BASE + '/');
    await page.fill('input[type=email]', email);
    await page.fill('input[placeholder="비밀번호"]', pw);
    await page.click('button[type=submit]');
  };
  const T = (p) => page.waitForURL(u => new URL(u).pathname === p, { timeout: 8000 });

  // 1. 로그인 실패 메시지
  await login('kim@a.com', 'wrong-password');
  try { await page.waitForSelector('[role=alert]', { timeout: 5000 }); rec('1', '로그인 실패 메시지', true, await page.textContent('[role=alert]')); }
  catch { rec('1', '로그인 실패 메시지', false); }

  // 2. 로그인 성공 (회사 관리자)
  await login('kim@a.com', PW);
  try { await T('/violations'); rec('2', '회사 관리자 로그인 -> /violations', true); } catch { rec('2', '회사 관리자 로그인 -> /violations', false, page.url()); }

  // 3. 새로고침 후 로그인 유지 (refresh 쿠키)
  apiCalls.length = 0;
  await page.reload(); await page.waitForTimeout(1500);
  rec('3', '새로고침 후 세션 복구(refresh 쿠키)', new URL(page.url()).pathname === '/violations' && apiCalls.some(c => c.startsWith('POST /api/v1/auth/refresh 200')), page.url() + ' | ' + apiCalls.filter(c => c.includes('refresh')).join(','));

  // 4. 위반 목록 + 이미지
  try {
    await page.waitForSelector('[role=button]', { timeout: 8000 });
    const n = await page.locator('[role=button]').count();
    rec('4', '위반 목록 표시', n > 0, `카드 ${n}개`);
  } catch { rec('4', '위반 목록 표시', false); }
  await page.waitForTimeout(1500);
  const imgs = await page.locator('img.vio-image, .vio-image img').count().catch(() => 0);
  const imgUrlCall = apiCalls.find(c => c.includes('/image-url'));
  let imgOk = false, imgDetail = '';
  const im = page.locator('.vio-image img').first();
  if (await im.count()) { imgOk = await im.evaluate(i => i.complete && i.naturalWidth > 0); imgDetail = 'src=' + (await im.getAttribute('src')).replace(/\?.*/, '?...'); }
  rec('5', '증거 이미지 조회(image-url -> 실제 로드)', !!imgUrlCall && imgOk, `${imgUrlCall || 'image-url 호출 없음'} ${imgDetail}`);

  // 6. 상세 모달
  try { await page.locator('[role=button]').first().click(); await page.waitForTimeout(800); const dlg = await page.locator('[role=dialog], .pg-modal, .modal').count(); rec('6', '위반 상세 모달', dlg > 0, `dialog ${dlg}`); await page.keyboard.press('Escape'); } catch (e) { rec('6', '위반 상세 모달', false, e.message); }

  // 7. 토큰 만료 -> refresh -> 재시도 (다음 GET /violations 한 번을 401 로 만든다)
  let injected = 0;
  await page.route('**/api/v1/violations?*', async (route) => { if (injected++ === 0 && route.request().method() === 'GET') return route.fulfill({ status: 401, contentType: 'application/json', body: JSON.stringify({ error: { code: 'token_expired', message: 'expired' } }) }); return route.continue(); });
  apiCalls.length = 0;
  await page.getByRole('button', { name: '새로고침' }).first().click().catch(() => page.locator('button.btn').first().click());
  await page.waitForTimeout(2500);
  const seq = apiCalls.join(' | ');
  rec('7', '401 -> /auth/refresh -> 재시도, 로그인 유지', /POST \/api\/v1\/auth\/refresh 200/.test(seq) && new URL(page.url()).pathname === '/violations' && injected >= 2, seq);
  await page.unroute('**/api/v1/violations?*');

  // 8. 딥링크 새로고침
  for (const p of ['/violations', '/parking-lots', '/notifications']) {
    await page.goto(BASE + p); await page.waitForTimeout(1200);
    rec('8' + p, `딥링크 새로고침 ${p}`, new URL(page.url()).pathname === p, page.url());
  }
  // 9. 권한 없는 경로 -> 403
  await page.goto(BASE + '/super/companies'); await page.waitForTimeout(1200);
  rec('9', '회사 관리자가 /super/companies -> /403', new URL(page.url()).pathname === '/403', page.url());
  // 10. 없는 경로 -> /
  await page.goto(BASE + '/no/such/page'); await page.waitForTimeout(1200);
  rec('10', '없는 경로 -> 로그인(/)으로 이동', new URL(page.url()).pathname === '/' || new URL(page.url()).pathname === '/violations', page.url());

  // 11. 로그아웃
  await page.goto(BASE + '/violations'); await page.waitForSelector('.pg-btn-logout', { timeout: 8000 });
  apiCalls.length = 0;
  await page.click('.pg-btn-logout'); await page.waitForTimeout(1500);
  rec('11', '로그아웃 -> /', new URL(page.url()).pathname === '/' && apiCalls.some(c => c.startsWith('POST /api/v1/auth/logout')), page.url() + ' | ' + apiCalls.join(','));
  await page.goto(BASE + '/violations'); await page.waitForTimeout(1500);
  rec('12', '로그아웃 후 보호 라우트 차단 + refresh 쿠키 폐기', new URL(page.url()).pathname === '/', page.url());

  // 13. 운영자
  await login('super@pg.local', PW);
  try { await T('/super/companies'); await page.waitForTimeout(1000); rec('13', '운영자 로그인 -> /super/companies', true); } catch { rec('13', '운영자 로그인 -> /super/companies', false, page.url()); }
  for (const p of ['/super/violations', '/super/machines', '/super/audit-logs']) {
    await page.goto(BASE + p); await page.waitForTimeout(1500);
    rec('14' + p, `운영자 ${p}`, new URL(page.url()).pathname === p, page.url());
  }
  // 16. 화면이 가로로 넘치지 않는지 (운영자 화면 기준)
  await page.goto(BASE + '/super/companies'); await page.waitForTimeout(1200);
  const ov = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
  rec('16', '가로 스크롤 넘침 없음', ov.sw <= ov.iw + 1, `scrollWidth=${ov.sw} innerWidth=${ov.iw}`);
  const unexpected = consoleErrors.filter(e => !/status of 401/.test(e));
  rec('15', '예상 밖 콘솔 오류 없음(의도한 401 제외)', unexpected.length === 0, `전체 ${consoleErrors.length}건 중 예상 밖 ${unexpected.length}건: ` + unexpected.slice(0, 5).join(' || '));
  fs.writeFileSync(OUT, JSON.stringify({ base: BASE, browser: process.env.BROWSER || 'chromium', device: process.env.DEVICE || null, at: new Date().toISOString(), results, consoleErrors }, null, 1));
  console.log(`${results.filter(r => r.ok).length}/${results.length} PASS`);
  await browser.close();
})();
