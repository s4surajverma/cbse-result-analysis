// Regional Office: registration → approval → independent multi-KV uploads (no KV accounts needed)
// → regional analysis (all tabs) → drill-down → unlimited comparison → persistence → isolation.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { BASE, FILES, HERE, STUDENT_MARKER, launch, check, assertNoLeak, report, shot,
  adminSession, importKvs, accountAction, loginUi } from './lib.mjs';

const run = Date.now().toString().slice(-6);
const admin = await adminSession();
const letters = 'ABCDEFGH';
await importKvs(admin, [
  ...letters.split('').map((l, i) => `R2E${l},KV SYNTH ${l},Guwahati,${i < 5 ? 99100 + i : ''},Assam,1`),
  'R2EI,KV NO DATA YET,Guwahati,,Assam,1',
  'R2EX,KV ELSEWHERE,Ranchi,99999,Jharkhand,1',
  ...Array.from({ length: 45 }, (_, i) => `BIG${String(i).padStart(2, '0')},KV BIG ${String(i).padStart(2, '0')},Varanasi,${98000 + i},UP,1`),
]);

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'kvs-e2e-ro-'));
let { ctx, net } = await launch(profile);
const nets = [net];
let page = ctx.pages()[0] || await ctx.newPage();
const pageTexts = [];
async function snap() { pageTexts.push(await page.content()); }
console.log('Regional Office flow');

// --- registration (RO tab of the same page) --------------------------------------
const email = `ro${run}@kvs.gov.in`;
await page.goto(BASE + '/register?tab=ro');
await page.fill('#roName', 'E2E Officer'); await page.fill('#roDesig', 'Assistant Commissioner');
await page.fill('#roMobile', '9876543210'); await page.fill('#roEmail', email);
await page.fill('#roPw', 'Passw0rd123'); await page.fill('#roPw2', 'Passw0rd123');
await page.selectOption('#roRegion', { label: 'Guwahati' });
await Promise.all([page.waitForLoadState('load'), page.click('#regRo button[type=submit]')]);
check((await page.textContent('body')).includes('pending approval'), 'RO registration pending');
await accountAction(admin, email, { action: 'approve' });
await loginUi(page, email);
check(page.url().includes('/ro'), 'approved RO lands on Regional Analysis');
await page.waitForSelector('#roAnalysis .empty-state');
check((await page.textContent('#roAnalysis')).includes('No regional data'), 'no data yet (KVs are not required to register)');

// --- batch upload ------------------------------------------------------------------
await page.goto(BASE + '/ro/data');
await page.waitForFunction(() => document.getElementById('stKvs').textContent.trim() !== '—');
check((await page.textContent('#stKvs')).trim() === '0', 'no KV list is needed before files are added');
const files = ['REGION_CLASS_X_2025_combined.txt', 'REGION_CLASS_X_2025_99105.txt', 'REGION_CLASS_X_2025_99106.txt',
  'REGION_CLASS_X_2025_99107.txt', 'REGION_CLASS_XII_2025_combined.txt', 'REGION_CLASS_XII_2025_99105.txt',
  'REGION_CLASS_XII_2025_99106.txt', 'REGION_CLASS_XII_2025_99107.txt', 'OTHER_REGION_CLASS_X_2025.txt',
  'not_a_gazette.txt', 'binary.txt'].map((f) => path.join(FILES, f));
const t0 = Date.now();
await page.setInputFiles('#roFiles', files);
await page.waitForFunction(() => /file\(s\) ·/.test(document.getElementById('qProgress').textContent), null, { timeout: 300000 });
check(true, `11 files processed on device in ${Date.now() - t0} ms`);
check(await page.locator('#roQueue .status-pill.err').count() === 2, 'invalid and binary files rejected');
const qText = await page.textContent('#roQueue');
check(qText.includes('to Regional Office Ranchi') && await page.locator('#roQueue [data-school="99999"] input[data-cb="regionOk"]').count() === 1,
  'a school mapped to another Regional Office needs explicit confirmation');
// other suites may map one of these codes to another region in the shared test database: confirm all but 99999
for (let guard = 0; guard < 20; guard++) {
  const box = page.locator('#roQueue [data-school]:not([data-school="99999"]) input[data-cb="regionOk"]:not(:checked)').first();
  if (!await box.count()) break;
  await box.evaluate((el) => el.click());   // the list re-renders after each confirmation
}
check(qText.includes('KV SYNTH A') && qText.includes('KENDRIYA VIDYALAYA SYNTH F'), 'KV named from the master list when it has the code, otherwise from the file');
check(await page.locator('#roQueue select[data-kv-for]').count() === 0, 'no KV has to be chosen from a list');
const head = await page.textContent('#qHead');
check(/\d+ files? read successfully/.test(head) && head.includes('Not saved yet'), 'message says how many files were read and that saving is next', head);
await page.waitForFunction(() => { const b = document.getElementById('qHead').getBoundingClientRect(); return b.top > 60 && b.bottom < innerHeight; }, null, { timeout: 5000 });
check(true, 'the message is brought into view without scrolling by hand');
await shot(page, 'ro_files_read');
const saveLabel = await page.textContent('#qSave');
check(saveLabel.includes('Save 16 ready'), 'all 16 school datasets ready without any association step: ' + saveLabel.trim());
await page.click('#qSave');
await page.waitForSelector('#roAlert .alert-custom', { timeout: 30000 });
check((await page.textContent('#roAlert')).includes('Saved 16 dataset(s)'), 'datasets saved atomically');
await page.waitForFunction(() => document.getElementById('stCoverage').textContent.includes('Class X: 8 KVs'));
check((await page.textContent('#stCoverage')).includes('8 KVs known'), 'coverage per class shown (8 KVs)');
await snap();

// --- regional analysis ----------------------------------------------------------------
await page.goto(BASE + '/ro?year=2025&class=CLASS_X');
try { await page.waitForSelector('#rkTable', { state: 'attached', timeout: 90000 }); }
catch (e) { console.log('ANALYSIS PAGE:', (await page.textContent('#roAnalysis')).replace(/\s+/g, ' ').slice(0, 800)); throw e; }
check(await page.locator('#rkTable tbody tr').count() === 8, 'all 8 KVs with data are ranked (no top-N cap)');
check((await page.textContent('#roContext')).includes('8 of 8'), 'coverage shown in analysis header');
const ov = await page.textContent('#ro-ov');
check(ov.includes('Regional PI (student-weighted)') && ov.includes('Average of KV PIs'), 'weighted vs average benchmarks distinguished');
check(await page.locator('#rkTable tbody tr[data-code="99105"]').count() === 1, 'KVs carry their CBSE School Code');
await snap();
await shot(page, 'ro_overview');
// sorting keeps the rank
await page.click('#tab-rk');
await page.waitForSelector('#rkTable', { state: 'visible' });
const rank1 = await page.$eval('#rkTable tbody tr[data-rank="1"]', (tr) => tr.dataset.kv);
await page.click('#rkTable th[data-sort="app"]');
const afterSort = await page.$eval(`#rkTable tbody tr[data-kv="${rank1}"] td:nth-child(2)`, (td) => td.textContent.trim());
check(afterSort === '1', 'sorting by another column does not change the rank');
// filter + selection persistence
await page.fill('#rkSearch', 'synth a');
check(await page.locator('#rkTable tbody tr:not([hidden])').count() === 1, 'search filters by KV name');
await page.click('#rkSelectFiltered');
await page.fill('#rkSearch', '');
await page.dispatchEvent('#rkSearch', 'input');
check((await page.textContent('#rkCount')).trim() === '1', 'selection kept after clearing the search');
await shot(page, 'ro_rankings');
await page.selectOption('#rkPriority', '');
// subject analysis
await page.click('#tab-sb');
check(await page.locator('#mxTable a.kv-open').count() === 8, 'subject matrix has a row for every KV');
check(await page.locator('#mxTable tbody tr').first().locator('td').count() === await page.locator('#mxTable thead tr').last().locator('th').count(), 'every subject has its own column');
await page.click('#ro-sb [data-mx="fr"]');
check(await page.locator('#mxTable [data-m="fr"]:not([hidden])').count() > 0, 'matrix metric switch (failure rate)');
await page.locator('#mxTable').scrollIntoViewIfNeeded();
await shot(page, 'ro_subject_matrix');
// KV drill-down
await page.click('#tab-rk');
await page.locator('#rkTable a.kv-open').first().click();
await page.waitForSelector('#kvDetail .ro-head h2', { timeout: 60000 });
const det = await page.textContent('#kvDetail');
check(det.includes('Subject-wise institutional performance') && det.includes('Performance against regional benchmarks'), 'individual KV analysis rendered');
check(det.includes('Effect on gap') && det.includes('Rank in subject'), 'subject benchmarks, subject ranks and gap decomposition shown');
await shot(page, 'ro_kv_detail');
await snap();
// compare all
await page.click('#tab-cmp');
await page.click('#cmpAll');
await page.waitForSelector('#cmpTable', { timeout: 60000 });
check(await page.locator('#cmpTable tbody tr').count() === 8, 'compare all 8 KVs');
check(await page.locator('#cmpResult .hb-row').count() > 0, 'charts shown for ≤12 KVs');
await shot(page, 'ro_compare');
await snap();
// Excel and PDF of every section, of one KV, of all KVs and of the comparison
const dir = path.join(HERE, 'artifacts', 'downloads');
fs.mkdirSync(dir, { recursive: true });
async function file(tab, fmt, scope) {
  await page.click('#tab-' + tab);
  const item = page.locator(`#ro-${tab} .dropdown-item[data-ro-export="${fmt}"][data-scope="${scope}"]`);
  const btn = scope ? item : page.locator(`#ro-${tab} button.btn[data-ro-export="${fmt}"]`).first();
  if (scope) await page.locator(`#ro-${tab} .dropdown-toggle`).first().click();
  const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), btn.click()]);
  const to = path.join(dir, dl.suggestedFilename());
  await dl.saveAs(to);
  await page.waitForFunction((t) => !document.querySelector(`#ro-${t} button[data-ro-export]:disabled`), tab);
  return { name: dl.suggestedFilename(), start: fs.readFileSync(to).subarray(0, 4).toString('latin1') };
}
for (const tab of ['ov', 'rk', 'gr', 'sb', 'hf', 'pr', 'kv', 'cmp', 'tb']) {
  const x = await file(tab, 'xlsx'), p = await file(tab, 'pdf');
  check(x.start.startsWith('PK') && p.start === '%PDF' && x.name.replace('.xlsx', '') === p.name.replace('.pdf', ''), `Excel and PDF of tab ${tab}: ${p.name}`);
}
for (const scope of ['kv:all', 'all']) {
  const x = await file('kv', 'xlsx', scope), p = await file('kv', 'pdf', scope);
  check(x.start.startsWith('PK') && p.start === '%PDF', `Excel and PDF of ${scope === 'all' ? 'the complete analysis' : 'all KVs, one after another'}`);
}
// tampering: ask the engine to compare a KV outside the region
const tamper = await page.evaluate(async () => {
  try { await window.KVSEngine.call('ro_compare', { cache_key: 'nope', institutions: [{ id: 1, kv_code: 'X', name: 'X' }],
    datasets: [], class_level: 'CLASS_X', exam_year: '2025', kv_ids: [1, 987654] }); return 'accepted'; }
  catch (e) { return e.message; }
});
check(/not mapped to your Regional Office/.test(tamper), 'comparison including an out-of-region KV is rejected');
// other tabs
for (const t of ['pr', 'tb']) { await page.click('#tab-' + t); }
check((await page.textContent('#ro-pr')).includes('Performance position score'), 'priority method explained');
await page.click('#tab-pr'); await shot(page, 'ro_priorities');
check((await page.textContent('#ro-tb')).includes('Regional figures (student-weighted)'), 'benchmark calculation documented');
// class switch
await page.click('label[for="roXII"]');
await page.waitForFunction(() => document.querySelectorAll('#rkTable tbody tr').length === 8, null, { timeout: 120000 });
check((await page.textContent('#roAnalysis')).includes('Class XII'), 'Class XII analysed separately');
await snap();

// --- duplicate & delete ------------------------------------------------------------
await page.goto(BASE + '/ro/data');
await page.waitForFunction(() => document.getElementById('stKvs').textContent.trim() === '8');
await page.setInputFiles('#roFiles', path.join(FILES, 'REGION_CLASS_X_2025_99107.txt'));
await page.waitForFunction(() => /file\(s\) ·/.test(document.getElementById('qProgress').textContent), null, { timeout: 120000 });
check(/already stored/i.test(await page.textContent('#roQueue')), 'duplicate KV/year/class detected');
check(await page.locator('#roQueue input[data-cb="replaceOk"]').count() === 1, 'replacement requires confirmation');
await page.click('#qClear');
page.once('dialog', (d) => d.accept());
await page.locator('button[data-del]').last().click();
await page.waitForFunction(() => document.getElementById('stCoverage').textContent.includes('Class XII: 7 KVs'));
check(true, 'dataset deleted after confirmation');

// --- persistence -----------------------------------------------------------------------
await ctx.close();
({ ctx, net } = await launch(profile));
nets.push(net);
page = ctx.pages()[0] || await ctx.newPage();
await page.goto(BASE + '/ro?year=2025&class=CLASS_X');
if (page.url().includes('/login')) { await loginUi(page, email); await page.goto(BASE + '/ro?year=2025&class=CLASS_X'); }
await page.waitForSelector('#rkTable', { state: 'attached', timeout: 180000 });
check(await page.locator('#rkTable tbody tr').count() === 8, 'regional datasets persisted after browser restart');
await snap();

// --- second RO user (other region) on the same browser: isolation + 45-KV comparison ----
await page.evaluate(() => fetch('/logout', { method: 'POST' }));
const email2 = `ro${run}v@kvs.gov.in`;
await page.goto(BASE + '/register?tab=ro');
await page.fill('#roName', 'Varanasi Officer'); await page.fill('#roDesig', 'Deputy Commissioner');
await page.fill('#roMobile', '9876543211'); await page.fill('#roEmail', email2);
await page.fill('#roPw', 'Passw0rd123'); await page.fill('#roPw2', 'Passw0rd123');
await page.selectOption('#roRegion', { label: 'Varanasi' });
await Promise.all([page.waitForLoadState('load'), page.click('#regRo button[type=submit]')]);
await accountAction(admin, email2, { action: 'approve' });
await loginUi(page, email2);
await page.waitForSelector('#roAnalysis .empty-state');
check(true, 'another RO account on the same browser does not see the first RO’s datasets');
await page.goto(BASE + '/ro/data');
await page.waitForFunction(() => document.getElementById('stKvs').textContent.trim() === '0');
await page.setInputFiles('#roFiles', path.join(FILES, 'BIGREGION_CLASS_X_2024.txt'));
await page.waitForFunction(() => /file\(s\) ·/.test(document.getElementById('qProgress').textContent), null, { timeout: 300000 });
check((await page.textContent('#qSave')).includes('Save 45 ready'), 'one file with 45 KVs split into 45 KVs, identified by their CBSE School Codes');
await shot(page, 'ro_data_queue');
await page.click('#qSave');
await page.waitForSelector('#roAlert .alert-custom', { timeout: 60000 });
await page.goto(BASE + '/ro');
await page.waitForSelector('#rkTable', { state: 'attached', timeout: 180000 });
check(await page.locator('#rkTable tbody tr').count() === 45, '45 KVs ranked');
await page.click('#tab-rk');
await page.click('#rkSelectFiltered');
check((await page.textContent('#rkCount')).trim() === '45', 'all 45 KVs selected (no selection cap)');
await page.click('#rkCompare');
await page.waitForSelector('#cmpTable', { timeout: 120000 });
check(await page.locator('#cmpTable tbody tr').count() === 45, 'comparison table contains all 45 KVs');
check(await page.locator('#cmpMatrix a.kv-open').count() === 45, 'subject comparison has a row for all 45 KVs');
await page.setViewportSize({ width: 390, height: 844 });
check(await page.waitForFunction(() => document.documentElement.scrollWidth <= innerWidth, null, { timeout: 5000 }).then(() => true, () => false), 'nothing runs past the edge of a phone screen');
await page.setViewportSize({ width: 1366, height: 900 });
check((await page.textContent('#cmpResult')).includes('Charts are hidden'), 'charts simplified for a large selection; data kept in tables');
await shot(page, 'ro_compare_45');
await snap();

// --- privacy -----------------------------------------------------------------------------
check(pageTexts.every((h) => !h.includes(STUDENT_MARKER)), 'no student name appears in any Regional Office page');
const r = await page.evaluate(async () => (await fetch('/analysis/CLASS_X', { redirect: 'manual' })).type);
check(r === 'opaqueredirect', 'student-level pages redirect away for RO accounts');
assertNoLeak({ requests: nets.flatMap((n) => n.requests) });
const errs = nets.flatMap((n) => n.errors);
check(errs.length === 0, 'no console errors / CSP violations', errs.slice(0, 5));
await ctx.close();
await admin.dispose();
process.exitCode = await report('ro');
