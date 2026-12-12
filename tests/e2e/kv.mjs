// KV user: registration → approval → Results Library (5-year limit, replace, delete, backup)
// → Historical Comparison → persistence → account isolation.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { BASE, FILES, launch, check, assertNoLeak, waitLocalRender, report,
  adminSession, importKvs, accountAction, loginUi, shot } from './lib.mjs';

const run = Date.now().toString().slice(-6);
const KV1 = "E2EKV1", KV2 = "E2EKV2";
const admin = await adminSession();
// KV1 is mapped to CBSE School Code 99001 (the code in the synthetic KV files); KV2 has no mapping.
await importKvs(admin, [`${KV1},KV E2E Alpha ${run},Patna,99001,Bihar,1`, `${KV2},KV E2E Beta ${run},Patna,,Bihar,1`]);

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'kvs-e2e-kv-'));
let { ctx, net } = await launch(profile);
let page = ctx.pages()[0] || await ctx.newPage();
const nets = [net];
console.log('KV flow');

// --- Registration (KV tab), pending, approval ---------------------------------
const email = `kv${run}@kvs.gov.in`;
await page.goto(BASE + '/register');
await page.fill('#kvName', 'E2E Principal');
await page.fill('#kvDesig', 'Principal');
await page.fill('#kvMobile', '9876543210');
await page.fill('#kvEmail', email);
await page.fill('#kvPw', 'Passw0rd123');
await page.fill('#kvPw2', 'Passw0rd123');
await page.selectOption('#kvRegion', { label: 'Patna' });
await page.fill('#kvSearch', KV1);
await page.click(`#kvPickerList button:has-text("${KV1}")`);
await shot(page, 'register_kv');
check((await page.textContent('#kvSelected')).includes(KV1), 'KV picker shows registered KV Code');
await Promise.all([page.waitForLoadState('load'), page.click('#kvRegForm button[type=submit]')]);
check((await page.textContent('body')).includes('pending approval'), 'registration submitted as pending');
await loginUi(page, email);
check((await page.textContent('body')).includes('awaiting approval'), 'pending account cannot log in');
await accountAction(admin, email, { action: 'approve' });
await loginUi(page, email);
check(page.url().endsWith('/kv/library'), 'approved KV lands on Results Library');

// --- Library uploads -----------------------------------------------------------
async function addFile(name, opts = {}) {
  await page.setInputFiles('#libFile', path.join(FILES, name));
  await page.waitForSelector('#libReview .border, #libReview .alert-error', { timeout: 120000 });
  if (await page.locator('#libReview .alert-error').count()) return 'rejected';
  if (opts.replace) await page.check('#rv_confirmReplace');
  const save = page.locator('#rvSave');
  if (await save.isDisabled()) return 'blocked:' + (await page.textContent('#libReview'));
  await page.evaluate(() => { document.getElementById('libAlert').innerHTML = ''; });
  await save.click();
  await page.waitForSelector('#libAlert .alert-custom', { timeout: 30000 });
  return (await page.textContent('#libAlert')).trim();
}
for (const y of [2022, 2023, 2024, 2025, 2026]) {
  const r = await addFile(`CLASS_X_${y}.txt`);
  check(r.startsWith('Saved Class X'), `stored Class X ${y}: ${r.slice(0, 60)}`);
}
for (const y of [2025, 2026]) {
  const r = await addFile(`CLASS_XII_${y}.txt`);
  check(r.startsWith('Saved Class XII'), `stored Class XII ${y}`);
}
check((await page.textContent('#capText')).trim() === '5 / 5', 'capacity shows 5 / 5 academic years');
await shot(page, 'kv_library');
let r = await addFile('CLASS_X_2021.txt');
check(r.startsWith('blocked') && r.includes('Five academic years are already stored'), 'sixth academic year blocked');
await page.click('#rvCancel');
r = await addFile('CLASS_X_2025.txt');
check(r.startsWith('blocked') && r.includes('already stored'), 'duplicate year/class requires explicit replacement');
r = await addFile('CLASS_X_2025.txt', { replace: true });
check(r.startsWith('Saved'), 'dataset replaced after confirmation');
r = await addFile('REGION_CLASS_X_2025_99105.txt');
check(r.startsWith('blocked') && r.includes('different school'), 'file of another school (CBSE code mismatch) blocked');
await page.click('#rvCancel');
r = await addFile('not_a_gazette.txt');
check(r === 'rejected', 'invalid TXT rejected without storing');
r = await addFile('binary.txt');
check(r === 'rejected', 'binary file rejected');

// delete one academic year, then the sixth fits
page.once('dialog', (d) => d.accept());
await page.evaluate(() => { document.getElementById('libAlert').innerHTML = ''; });
await page.click('button[data-del-year="2022"]');
await page.waitForFunction(() => document.getElementById('capText').textContent.trim() === '4 / 5');
check(true, 'academic year deleted after confirmation (4 / 5)');
r = await addFile('CLASS_X_2021.txt');
check(r.startsWith('Saved'), 'new academic year accepted after deletion', r);

// backup download
const [bk] = await Promise.all([page.waitForEvent('download'), page.click('#backupBtn')]);
const bkPath = path.join(profile, 'backup.json');
await bk.saveAs(bkPath);
const backup = JSON.parse(fs.readFileSync(bkPath, 'utf8'));
check(backup.format === 'kvs-result-analyser-backup' && backup.records.length === 7, 'backup contains all 7 datasets');

// --- Historical comparison -----------------------------------------------------
await page.goto(BASE + '/kv/compare');
await page.waitForSelector('#hcYears input');
const xYears = await page.$$eval('#hcYears input', (els) => els.map((e) => e.value));
check(xYears.length === 5 && !xYears.includes('2022'), 'Class X: only stored years selectable: ' + xYears.join(','));
await page.click('#hcGo');
await page.waitForSelector('#historyResult .report-layout', { timeout: 120000 });
const hist = await page.textContent('#historyResult');
check(hist.includes('Year-by-year results') && hist.includes('independent student cohort'), 'five-year comparison rendered with cohort note');
check(hist.includes('Suggested focus areas') && hist.includes('Observations'), 'observations separated from interpretations');
check(hist.includes('different gazette formats'), 'mixed grading format (2026 derived grades) disclosed');
await shot(page, 'kv_compare');
await page.click('[data-hsec="in"]'); await page.locator('#historyResult .obs-list').first().scrollIntoViewIfNeeded(); await shot(page, 'kv_compare_insights');
await page.click('label[for="hcXII"]');
await page.waitForSelector('#hcYears input');
const xiiYears = await page.$$eval('#hcYears input', (els) => els.map((e) => e.value));
check(xiiYears.join(',') === '2026,2025', 'Class XII compared independently (only its own years)');
await page.click('label[for="hy2025"]');
check(await page.locator('#hcGo').isDisabled(), 'fewer than two years cannot be compared');
await page.click('label[for="hy2025"]');
await page.click('#hcGo');
await page.waitForSelector('#historyResult .report-layout', { timeout: 120000 });
check((await page.textContent('#historyResult')).includes('Class XII'), 'two-year Class XII comparison rendered');

// --- Open a stored year in single-year analysis --------------------------------
await page.goto(BASE + '/kv/library');
await page.waitForSelector('button[data-open-year="2024"]');
await page.click('button[data-open-year="2024"]');
await page.waitForURL(/\/analysis\/CLASS_X/);
await waitLocalRender(page);
check((await page.textContent('#appContent')).includes('Vidyalaya Result Summary'), 'stored year opens in existing single-year analysis');

// --- Persistence across browser restart ----------------------------------------
await ctx.close();
({ ctx, net } = await launch(profile));
nets.push(net);
page = ctx.pages()[0] || await ctx.newPage();
await page.goto(BASE + '/kv/library');
if (page.url().includes('/login')) await loginUi(page, email);
await page.waitForFunction(() => /\d \/ 5/.test(document.getElementById('capText').textContent));
check((await page.textContent('#capText')).trim() === '5 / 5', 'library persisted after browser restart');

// --- Account isolation on the same browser -------------------------------------
const email2 = `kvb${run}@kvs.gov.in`;
const reg = await (await fetch(BASE + '/register', { method: 'POST', body: new URLSearchParams({ role: 'KV', name: 'Other Principal',
  designation: 'Principal', mobile: '9876543219', email: email2, password: 'Passw0rd123', password_confirm: 'Passw0rd123',
  region_id: '', kv_id: '' }) })).status;
check(reg === 400, 'registration without KV/region is rejected');
await page.evaluate(() => fetch('/logout', { method: 'POST' }));
await page.goto(BASE + '/register');
await page.fill('#kvName', 'Other Principal'); await page.fill('#kvDesig', 'Principal'); await page.fill('#kvMobile', '9876543219');
await page.fill('#kvEmail', email2); await page.fill('#kvPw', 'Passw0rd123'); await page.fill('#kvPw2', 'Passw0rd123');
await page.selectOption('#kvRegion', { label: 'Patna' });
await page.fill('#kvSearch', KV2);
await page.click(`#kvPickerList button:has-text("${KV2}")`);
await Promise.all([page.waitForLoadState('load'), page.click('#kvRegForm button[type=submit]')]);
await accountAction(admin, email2, { action: 'approve' });
await loginUi(page, email2);
await page.waitForFunction(() => /\d \/ 5/.test(document.getElementById('capText').textContent));
check((await page.textContent('#capText')).trim() === '0 / 5', 'second KV account on same browser sees none of the first KV’s data');
// KV2 has no CBSE code mapping: storing requires explicit confirmation
await page.setInputFiles('#libFile', path.join(FILES, 'CLASS_X_2025.txt'));
await page.waitForSelector('#rv_confirmKv', { timeout: 120000 });
check(await page.locator('#rvSave').isDisabled(), 'unmapped KV must confirm the file belongs to it');
await page.check('#rv_confirmKv');
await page.click('#rvSave');
await page.waitForSelector('#libAlert .alert-custom');
check((await page.textContent('#libAlert')).includes('Saved'), 'stored after institutional confirmation');

const posts = assertNoLeak({ requests: nets.flatMap((n) => n.requests) });
// The pending-account login attempt above is answered with 403 by design.
const errs = nets.flatMap((n) => n.errors).filter((e, i, all) => !(/status of 403/.test(e) && all.indexOf(e) === i));
check(errs.length === 0, 'no console errors / CSP violations', errs.slice(0, 5));
await ctx.close();
await admin.dispose();
process.exitCode = await report('kv');
