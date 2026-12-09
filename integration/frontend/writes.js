// 쓰기 동작 점검(Playwright). 사용법: node writes.js <BASE_URL> <결과JSON 경로>
// 환경변수 BROWSER=chromium|firefox|webkit, DEVICE=기기 이름, SEED_PASSWORD(기본 로컬 데모 값)
// 위반 확인(acknowledge) -> 처리 완료(메모) -> 운영자 상태 복구(reopen), 주차장·회사·관리자·구역·장비 생성 폼.
// 로컬 Compose 스택(pg-phase2)에서만 쓴다. 실행마다 고유한 이름(타임스탬프)으로 데이터를 만들고 지우지 않는다.
const pw = require('playwright');
const fs = require('fs');
const [BASE, OUT] = process.argv.slice(2);
const PW = process.env.SEED_PASSWORD || 'Passw0rd!';
const TAG = Date.now().toString(36);
const results = [];
const rec = (id, name, ok, detail = '') => { results.push({ id, name, ok, detail }); console.log(`${ok ? 'PASS' : 'FAIL'} ${id} ${name} ${detail}`); };

(async () => {
  const browser = await pw[process.env.BROWSER || 'chromium'].launch();
  const ctx = await browser.newContext(process.env.DEVICE ? pw.devices[process.env.DEVICE] : {});
  const page = await ctx.newPage();
  const calls = [];
  page.on('response', r => { const u = new URL(r.url()); if (u.pathname.startsWith('/api/v1/')) calls.push(`${r.request().method()} ${u.pathname.replace('/api/v1', '')} ${r.status()}`); });
  const has = (re) => calls.some(c => re.test(c));
  const login = async (email) => {
    await page.goto(BASE + '/'); await page.fill('input[type=email]', email);
    await page.fill('input[placeholder="비밀번호"]', PW); await page.click('button[type=submit]');
    await page.waitForURL(u => new URL(u).pathname !== '/', { timeout: 8000 });
  };
  const logout = async () => { await page.click('.pg-btn-logout'); await page.waitForURL(u => new URL(u).pathname === '/'); };
  const step = async (id, name, fn) => { try { const d = await fn(); if (String(d).startsWith('건너뜀')) { results.push({ id, name, ok: null, detail: d }); console.log(`SKIP ${id} ${name} ${d}`); } else rec(id, name, true, d || ''); } catch (e) { rec(id, name, false, String(e.message).split('\n')[0]); } };
  const waitCall = async (re, ms = 8000) => { const t = Date.now(); while (Date.now() - t < ms) { if (has(re)) return; await page.waitForTimeout(150); } throw new Error('호출 없음: ' + re); };

  // ---- 회사 관리자 ----
  await login('kim@a.com');
  await page.waitForSelector('[role=button]', { timeout: 8000 });

  await step('W1', '위반 확인(acknowledge)', async () => {
    const btn = page.locator('.vc-actions button', { hasText: '확인 (현장 대응 시작)' }).first();
    if (!(await btn.count())) return '건너뜀: 확인 가능한(미확인) 위반이 없음';
    calls.length = 0; await btn.click(); await waitCall(/POST \/violations\/\d+\/acknowledge 200/);
    await page.waitForTimeout(800);
    if (await page.locator('.vc-actions button', { hasText: '확인 (현장 대응 시작)' }).count() > 1) throw new Error('확인 후에도 버튼이 남음');
    return calls.find(c => c.includes('acknowledge'));
  });

  const note = `자동점검 메모 ${TAG}`;
  await step('W2', '처리 완료 + 메모', async () => {
    calls.length = 0;
    await page.locator('.vc-actions button', { hasText: '처리 완료' }).first().click();
    await page.locator('[role=dialog] textarea').fill(note);
    await page.locator('[role=dialog] button[type=submit]').click();
    await waitCall(/POST \/violations\/\d+\/resolve 200/);
    return calls.find(c => c.includes('resolve'));
  });
  await step('W3', '처리 이력 탭에 메모가 보임', async () => {
    await page.locator('.pg-tabs button', { hasText: '처리 이력' }).click();
    await page.getByText(note).first().waitFor({ timeout: 8000 });
  });

  await logout();

  // ---- 운영자 (주차장·구역·장비·회사·관리자 생성은 운영자 화면) ----
  await login('super@pg.local');
  await step('W6', '상태 복구(reopen): 사유 없으면 거부, 입력하면 성공', async () => {
    await page.goto(BASE + '/super/violations');
    await page.locator('.pg-tabs button', { hasText: '처리 이력' }).click();
    await page.locator('.vc-actions button', { hasText: '상태 복구' }).first().click();
    await page.locator('[role=dialog] button[type=submit]').click();
    await page.locator('[role=dialog] [role=alert]').waitFor({ timeout: 4000 });
    await page.locator('[role=dialog] textarea').fill(`자동점검 복구 ${TAG}`);
    calls.length = 0; await page.locator('[role=dialog] button[type=submit]').click();
    await waitCall(/POST \/violations\/\d+\/reopen 200/);
    return calls.find(c => c.includes('reopen'));
  });

  await step('W7', '회사 등록 폼', async () => {
    await page.goto(BASE + '/super/companies');
    const name = `점검회사-${TAG}`;
    await page.getByPlaceholder('예: A회사').fill(name);
    calls.length = 0; await page.locator('form', { has: page.getByPlaceholder('예: A회사') }).getByRole('button').click();
    await waitCall(/POST \/companies 201/);
    await page.getByText(name).first().waitFor({ timeout: 8000 });
    return name;
  });

  await step('W8', '회사 관리자 계정 생성 폼', async () => {
    await page.goto(BASE + '/super/companies');
    await page.getByText(`점검회사-${TAG}`).first().click();
    await page.waitForURL(/\/super\/companies\/\d+/);
    const email = `chk${TAG}@a.com`;
    await page.getByPlaceholder('예: kim@a.com').fill(email);
    await page.getByPlaceholder('예: 김관리자').fill('점검관리자');
    await page.getByPlaceholder('비밀번호').fill('Chk-Passw0rd!1');
    calls.length = 0; await page.locator('form', { has: page.getByPlaceholder('예: kim@a.com') }).getByRole('button').click();
    await waitCall(/POST \/admins 201/);
    await page.getByText(email).first().waitFor({ timeout: 8000 });
    return email;
  });
  await step('W4', '주차장 등록 폼', async () => {
    await page.goto(BASE + '/super/companies'); await page.getByText(`점검회사-${TAG}`).first().click(); await page.waitForURL(/\/super\/companies\/\d+/);
    const lot = `점검주차장-${TAG}`;
    await page.getByPlaceholder('예: 강남 주차장').fill(lot);
    await page.getByPlaceholder('예: 서울 강남구 ...').fill('서울 점검구 1');
    calls.length = 0; await page.locator('form', { has: page.getByPlaceholder('예: 강남 주차장') }).getByRole('button').click();
    await waitCall(/POST \/parking-lots 201/);
    await page.getByText(lot).first().waitFor({ timeout: 8000 });
    return lot;
  });

  await step('W5', '구역 추가 + 장비 등록(API Key 한 번 표시) ', async () => {
    await page.getByRole("link", { name: `점검주차장-${TAG}` }).first().click();
    await page.waitForURL(/\/parking-lots\/\d+/);
    await page.getByPlaceholder('예: A-01').fill(`Z-${TAG}`);
    calls.length = 0; await page.getByRole('button', { name: '구역 추가' }).click();
    await waitCall(/POST \/parking-lots\/\d+\/zones 201/);
    await page.getByPlaceholder('예: RPI-0001').fill(`SN-${TAG}`);
    await page.getByPlaceholder('예: Camera-01').fill(`Cam-${TAG}`);
    await page.getByRole('button', { name: '장비 등록' }).click();
    await waitCall(/POST \/machines 201/);
    const key = await page.locator('[role=dialog]').innerText();
    if (!/pgk_/.test(key)) throw new Error('API Key 가 표시되지 않음');
    await page.locator('[role=dialog]').getByRole('button', { name: '닫기' }).last().click().catch(() => {});
  });
  await logout();

  await step('W9', '새로 만든 관리자로 로그인', async () => {
    // 같은 비밀번호 상수를 쓰지 않으므로 직접 로그인
    await page.goto(BASE + '/'); await page.fill('input[type=email]', `chk${TAG}@a.com`);
    await page.fill('input[placeholder="비밀번호"]', 'Chk-Passw0rd!1'); await page.click('button[type=submit]');
    await page.waitForURL(u => new URL(u).pathname !== '/', { timeout: 8000 });
  });

  fs.writeFileSync(OUT, JSON.stringify({ base: BASE, tag: TAG, browser: process.env.BROWSER || 'chromium', device: process.env.DEVICE || null, at: new Date().toISOString(), results }, null, 1));
  console.log(`${results.filter(r => r.ok).length} PASS / ${results.filter(r => r.ok === false).length} FAIL / ${results.filter(r => r.ok === null).length} SKIP`);
  await browser.close();
})().catch(e => { console.error('ABORT', e.message); process.exit(1); });
