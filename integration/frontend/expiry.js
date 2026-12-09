// 실제 Access Token 만료 점검(Playwright). 사용법: node expiry.js <BASE_URL> <결과JSON 경로>
// 서버를 ACCESS_TOKEN_MINUTES=1 로 띄운 상태에서 실행한다(예: docker compose 에 override 파일을 얹는다).
// 로그인 후 만료 시간(expires_in)보다 오래 기다린 뒤 목록 새로고침 -> 401 -> POST /auth/refresh 200 -> 재시도 200 이어야 한다.
const pw = require('playwright');
const fs = require('fs');
const [BASE, OUT] = process.argv.slice(2);
const PW = process.env.SEED_PASSWORD || 'Passw0rd!';
(async () => {
  const browser = await pw[process.env.BROWSER || 'chromium'].launch();
  const page = await (await browser.newContext()).newPage();
  const calls = [];
  page.on('response', r => { const u = new URL(r.url()); if (u.pathname.startsWith('/api/v1/')) calls.push({ t: Date.now(), s: `${r.request().method()} ${u.pathname.replace('/api/v1', '')} ${r.status()}` }); });
  await page.goto(BASE + '/'); await page.fill('input[type=email]', 'kim@a.com');
  await page.fill('input[placeholder="비밀번호"]', PW);
  const loginResp = page.waitForResponse(r => r.url().includes('/auth/login'));
  await page.click('button[type=submit]');
  const body = await (await loginResp).json();
  const expiresIn = body.expires_in;
  await page.waitForURL('**/violations'); await page.waitForSelector('[role=button]');
  const waitS = expiresIn + 10;
  console.log(`expires_in=${expiresIn}s, ${waitS}s 대기`);
  await page.waitForTimeout(waitS * 1000);
  // 기다리는 동안 화면이 스스로 부르는 API(알림 조회 등)가 있을 수 있어서, 로그인 이후의 호출을 모두 본다.
  await page.locator('button', { hasText: '새로고침' }).first().click();
  await page.waitForTimeout(3000);
  const seq = calls.map(c => c.s).filter(x => !x.includes('/images/') && !x.includes('image-url'));
  const i401 = seq.findIndex(x => / 401$/.test(x) && !x.includes('/auth/'));
  const iRef = seq.findIndex((x, i) => i > i401 && x === 'POST /auth/refresh 200');
  const ok = i401 >= 0 && iRef > i401 && /^GET .* 200$/.test(seq[iRef + 1] || '') && new URL(page.url()).pathname === '/violations';
  console.log(ok ? 'PASS' : 'FAIL', seq.join(' | '));
  fs.writeFileSync(OUT, JSON.stringify({ base: BASE, expiresIn, ok, seq, at: new Date().toISOString() }, null, 1));
  await browser.close();
  process.exit(ok ? 0 : 1);
})();
