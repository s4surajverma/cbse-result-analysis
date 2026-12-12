// Regional Office Result Reports + regional Historical Comparison, and the KV Historical
// Comparison upgrades (subject grouping, year-wise tables, drill-down, Excel export).
// Everything is computed on the device; downloads are produced by the in-browser engine.
import fs from 'node:fs';
import { spawnSync } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';
import { BASE, FILES, HERE, launch, check, assertNoLeak, report, shot,
  adminSession, importKvs, accountAction, loginUi } from './lib.mjs';

const run = Date.now().toString().slice(-6);
const admin = await adminSession();
const codes = Array.from({ length: 12 }, (_, i) => 97000 + i);
await importKvs(admin, [
  ...codes.map((c, i) => `RPT${i},KV REPORT ${String.fromCharCode(65 + i)},Jaipur,${c},Rajasthan,1`),
  `RPTX,KV REPORT NO DATA,Jaipur,,Rajasthan,1`,
]);
const OUT = path.join(HERE, 'artifacts', 'downloads');
fs.mkdirSync(OUT, { recursive: true });

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'kvs-e2e-rep-'));
const { ctx, net } = await launch(profile);
const page = ctx.pages()[0] || await ctx.newPage();
console.log('Result Reports & Historical Comparison (RO)');

const email = `rep${run}@kvs.gov.in`;
await page.goto(BASE + '/register?tab=ro');
await page.fill('#roName', 'E2E Reports'); await page.fill('#roDesig', 'Assistant Commissioner');
await page.fill('#roMobile', '9876543210'); await page.fill('#roEmail', email);
await page.fill('#roPw', 'Passw0rd123'); await page.fill('#roPw2', 'Passw0rd123');
await page.selectOption('#roRegion', { label: 'Jaipur' });
await Promise.all([page.waitForLoadState('load'), page.click('#regRo button[type=submit]')]);
await accountAction(admin, email, { action: 'approve' });
await loginUi(page, email);
check(await page.locator('a[href="/ro/reports"]').count() > 0 && await page.locator('a[href="/ro/history"]').count() > 0,
  'navigation offers Result Reports and Historical Comparison');

// --- upload three years of Class X and two of Class XII ----------------------------------
await page.goto(BASE + '/ro/data');
await page.waitForFunction(() => document.getElementById('stKvs').textContent.trim() === '0');
const files = ['REPORTS_CLASS_X_2024.txt', 'REPORTS_CLASS_X_2025.txt', 'REPORTS_CLASS_X_2026.txt',
  'REPORTS_CLASS_XII_2025.txt', 'REPORTS_CLASS_XII_2026.txt'].map((f) => path.join(FILES, f));
await page.setInputFiles('#roFiles', files);
await page.waitForFunction(() => /file\(s\) ·/.test(document.getElementById('qProgress').textContent), null, { timeout: 300000 });
const saveLabel = await page.textContent('#qSave');
check(saveLabel.includes('Save 50 ready'), 'all 50 school datasets identified from their files: ' + saveLabel.trim());
await page.click('#qSave');
await page.waitForSelector('#roAlert .alert-custom', { timeout: 60000 });
check((await page.textContent('#roAlert')).includes('Saved 50 dataset(s)'), 'datasets saved on the device');

// --- shift-wise split: mapping file → KV fills it → added back with the result file -------------
await page.waitForFunction(() => document.getElementById('stKvs').textContent.trim() === '12');
await page.setInputFiles('#roFiles', path.join(FILES, 'REPORTS_CLASS_X_2026.txt'));
await page.waitForFunction(() => /file\(s\) ·/.test(document.getElementById('qProgress').textContent), null, { timeout: 120000 });
const rowA = page.locator('#roQueue [data-school="97000"]');
await rowA.locator('select[data-shift-for]').selectOption('two');
const [tdl] = await Promise.all([page.waitForEvent('download', { timeout: 120000 }), rowA.locator('button[data-tmpl]').click()]);
const tmplPath = path.join(OUT, tdl.suggestedFilename());
await tdl.saveAs(tmplPath);
check(tdl.suggestedFilename() === 'Shift_Mapping_97000_X_2026.xlsx', 'shift-mapping file downloaded: ' + tdl.suggestedFilename());
const filledPath = path.join(OUT, 'filled_' + tdl.suggestedFilename());
const fill = spawnSync('python', ['-c', [
  'import sys, openpyxl', 'wb = openpyxl.load_workbook(sys.argv[1]); ws = wb["CLASS X"]',
  'rows = [r for r in range(5, ws.max_row + 1) if ws.cell(r, 1).value]',
  'for i, r in enumerate(rows): ws.cell(r, 5).value = 1 if i < len(rows) // 2 else 2',
  'wb.save(sys.argv[2]); print(len(rows))'].join('\n'), tmplPath, filledPath], { encoding: 'utf8' });
check(fill.status === 0, 'the KV fills in the shift of every student (' + (fill.stdout || fill.stderr).trim() + ' students)');
await page.setInputFiles('#roFiles', filledPath);
await page.waitForFunction(() => /S1: \d+/.test((document.querySelector('#roQueue [data-school="97000"]') || {}).textContent || ''), null, { timeout: 120000 });
check(/S1: \d+ · S2: \d+ of \d+ students/.test(await rowA.textContent()), 'returned mapping file matched to its school automatically and applied');
await rowA.locator('input[data-cb="replaceOk"]').evaluate((el) => el.click());
check((await page.textContent('#qSave')).includes('Save 1 ready'), 'only the confirmed school is saved');
await page.click('#qSave');
await page.waitForFunction(() => /Saved 2 dataset\(s\)/.test(document.getElementById('roAlert').textContent), null, { timeout: 60000 });
check((await page.textContent('#roAlert')).includes('replacing 1'), 'the whole-school dataset is replaced by S1 and S2');
await page.waitForFunction(() => document.getElementById('stKvs').textContent.trim() === '14');   // 12 schools + S1 + S2 (earlier years keep the whole school)
const stored = await page.textContent('#roStored');
check(stored.includes('KV REPORT A (S1)') && stored.includes('KV REPORT A (S2)'), 'school stored as (S1) and (S2)');
// rename a KV for the reports
await page.locator('#roStored button[data-edit="97001"]').click();
await page.fill('#eiName', 'REPORT B CANTT');
await page.fill('#eiAgency', 'DEFENCE');
await page.click('#roStored button[data-save-info="97001"]');
await page.waitForFunction(() => document.getElementById('roStored').textContent.includes('REPORT B CANTT'));
check(true, 'KV renamed for the reports (name from the file kept as reference)');

// --- regional analysis uses the shift-wise units ------------------------------------------
await page.goto(BASE + '/ro?year=2026&class=CLASS_X');
await page.waitForSelector('#rkTable', { state: 'attached', timeout: 120000 });
check(await page.locator('#rkTable tbody tr').count() === 13, 'Regional Analysis ranks 13 units in 2026 (one school split into S1 / S2)');
check((await page.textContent('#rkTable')).includes('REPORT B CANTT'), 'the edited KV name is used in the analysis');

// --- Result Reports ---------------------------------------------------------------------
await page.goto(BASE + '/ro/reports?year=2026&class=CLASS_X');
await page.waitForSelector('#rpReport .report-layout', { timeout: 120000 });
const xText = await page.textContent('#rpReport');
check(xText.includes('Overall result of the region') && xText.includes('Table 10 A'), 'Class X report rendered (10 A)');
check((await page.textContent('#rpXLabel')).includes('13 KVs') && (await page.textContent('#rpXIILabel')).includes('9 KVs'), 'KV counts per class shown');
check(await page.locator('#rpReport tbody tr.row-total').count() > 0, 'region total rows present');
await shot(page, 'reports_x_overall');
for (const sec of ['gr', 'sb', 'bg', 'tp', 'a1', 'ls', 'cm']) {
  await page.click(`[data-rsec="${sec}"]`);
  check(await page.locator(`[data-rpane="${sec}"]`).isVisible(), `section ${sec} opens`);
}
const cm = await page.textContent('[data-rpane="cm"]');
check(cm.includes('2024') && cm.includes('2025') && cm.includes('2026'), 'three-year comparison filled from stored years');
await shot(page, 'reports_x_comparison');
await page.click('[data-rsec="sb"]');
await page.locator('[data-rpane="sb"] .subj-open').first().click();
await page.waitForSelector('#rpSubjectDetail table', { timeout: 60000 });
check((await page.textContent('#rpSubjectDetail')).includes('P.I. ranking of KVs'), 'subject drill-down (P/Q) loads on demand');
await shot(page, 'reports_x_subject');
await page.click('#rpXIILabel');
await page.waitForFunction(() => document.querySelector('#rpReport [data-rsec="st"]'), null, { timeout: 120000 });
await page.click('[data-rsec="st"]');
check((await page.textContent('[data-rpane="st"]')).includes('Science'), 'Class XII stream-wise section');
await shot(page, 'reports_xii_streams');

// letterhead + downloads
await page.click('[data-bs-target="#rpLetterhead"]');
await page.fill('#lhAddress', 'Sigra, Varanasi – 221010');
await page.click('#lhSave');
const got = {};
for (const which of ['tables', 'subject_XII', 'all']) {
  const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 180000 }), page.click(`[data-dl="${which}"]`)]);
  const fn = dl.suggestedFilename();
  await dl.saveAs(path.join(OUT, fn));
  got[which] = fn;
  check(fs.statSync(path.join(OUT, fn)).size > 5000, `download ${which}: ${fn}`);
}
check(got.all.endsWith('.zip') && got.tables.startsWith('C_2026_Consolidated'), 'report file names');

// --- regional Historical Comparison -------------------------------------------------------
await page.goto(BASE + '/ro/history');
await page.waitForSelector('#rhYears input');
check(await page.locator('#rhYears input').count() === 3, 'three Class X years offered');
await page.click('#rhGo');
await page.waitForSelector('#rhResult .report-layout', { timeout: 120000 });
const h = await page.textContent('#rhResult');
check(h.includes('Regional results by year') && h.includes('2024') && h.includes('2026'), 'regional comparison rendered');
await page.click('[data-hsec="kv"]');
check(await page.locator('#rhKvTable tbody tr').count() === 14, 'KV-wise trends list every unit with data (whole school in earlier years, S1 / S2 in 2026)');
await page.fill('#rhSearch', 'report c');
check(await page.locator('#rhKvTable tbody tr:not([hidden])').count() === 1, 'KV search filters rows');
await shot(page, 'ro_history_kv');
const [hdl] = await Promise.all([page.waitForEvent('download', { timeout: 120000 }), page.click('#rhExport')]);
await hdl.saveAs(path.join(OUT, hdl.suggestedFilename()));
check(hdl.suggestedFilename().startsWith('RO_') && hdl.suggestedFilename().endsWith('.xlsx'), 'regional history Excel: ' + hdl.suggestedFilename());

assertNoLeak(net);
check(net.errors.length === 0, 'no console errors', net.errors.slice(0, 5));
await ctx.close();

// --- KV Historical Comparison ----------------------------------------------------------------
console.log('\nHistorical Comparison (KV)');
const REAL = path.join(HERE, '..', '..', 'TEST_SAMPLE_FILES', 'five_years_data_of_one_kv');
const useReal = fs.existsSync(REAL);
const kvFiles = useReal ? fs.readdirSync(REAL).sort().map((f) => path.join(REAL, f))
  : [2022, 2023, 2024, 2025, 2026].map((y) => path.join(FILES, `CLASS_X_${y}.txt`));
const kvCode = useReal ? '69081' : '99001';
await importKvs(admin, [`HKV${run},KV HISTORY ${run},Patna,${useReal ? '' : ''},Bihar,1`]);
const kprof = fs.mkdtempSync(path.join(os.tmpdir(), 'kvs-e2e-hist-'));
const k = await launch(kprof);
const kp = k.ctx.pages()[0] || await k.ctx.newPage();
const kemail = `hkv${run}@kvs.gov.in`;
await kp.goto(BASE + '/register');
await kp.fill('#kvName', 'E2E Principal'); await kp.fill('#kvDesig', 'Principal');
await kp.fill('#kvMobile', '9876543210'); await kp.fill('#kvEmail', kemail);
await kp.fill('#kvPw', 'Passw0rd123'); await kp.fill('#kvPw2', 'Passw0rd123');
await kp.selectOption('#kvRegion', { label: 'Patna' });
await kp.fill('#kvSearch', `HKV${run}`);
await kp.click(`#kvPickerList button:has-text("HKV${run}")`);
await Promise.all([kp.waitForLoadState('load'), kp.click('#kvRegForm button[type=submit]')]);
await accountAction(admin, kemail, { action: 'approve' });
await loginUi(kp, kemail);
for (const f of kvFiles) {
  await kp.setInputFiles('#libFile', f);
  await kp.waitForSelector('#libReview .border, #libReview .alert-error', { timeout: 120000 });
  const kvBox = kp.locator('#rv_confirmKv');
  if (await kvBox.count()) await kvBox.check();
  await kp.evaluate(() => { document.getElementById('libAlert').innerHTML = ''; });
  await kp.click('#rvSave');
  await kp.waitForSelector('#libAlert .alert-custom', { timeout: 30000 });
}
check((await kp.textContent('#capText')).includes('5 / 5'), `five academic years stored (${useReal ? 'real sample files, CBSE School Code ' + kvCode : 'synthetic'})`);
await kp.goto(BASE + '/kv/compare');
await kp.waitForSelector('#hcYears input');
await kp.click('#hcGo');
await kp.waitForSelector('#historyResult .report-layout', { timeout: 180000 });
let kt = await kp.textContent('#historyResult');
if (useReal) check(kt.includes('Subject codes changed between the selected years'), 'code change detected and grouping suggested');
await kp.check('#hcGroup');
await kp.waitForFunction(() => /related subjects grouped/.test(document.getElementById('historyResult').textContent), null, { timeout: 120000 });
kt = await kp.textContent('#historyResult');
check(kt.includes('English (all courses)'), 'grouped English line across all years');
await shot(kp, 'kv_history_overview');
await kp.click('[data-hsec="kvs"]');
check((await kp.textContent('[data-hpane="kvs"]')).includes('A · Year-wise result'), 'year-wise result tables');
await shot(kp, 'kv_history_kvs_tables');
await kp.click('[data-hsec="sb"]');
await kp.locator('tr.subject-row').first().click();
check(await kp.locator('[data-drillpane]:not([hidden])').count() === 1, 'subject drill-down opens');
await shot(kp, 'kv_history_drill');
const [kdl] = await Promise.all([kp.waitForEvent('download', { timeout: 120000 }), kp.click('#hcExport')]);
await kdl.saveAs(path.join(OUT, kdl.suggestedFilename()));
check(kdl.suggestedFilename().startsWith('Historical_Comparison_'), 'KV history Excel: ' + kdl.suggestedFilename());
assertNoLeak(k.net, useReal ? ['BABHANDI'] : []);
check(k.net.errors.length === 0, 'no console errors (KV)', k.net.errors.slice(0, 5));
await k.ctx.close();
process.exitCode = await report('reports.mjs');
