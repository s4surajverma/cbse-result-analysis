// Local storage robustness: damaged records and storage exhaustion must never corrupt or hide valid data.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { BASE, FILES, launch, check, report, adminSession, importKvs, accountAction, loginUi, waitLocalRender } from './lib.mjs';

const run = Date.now().toString().slice(-6);
const admin = await adminSession();
await importKvs(admin, ['E2EKV1,KV E2E Alpha,Patna,99001,Bihar,1', 'S2ERG,KV SYNTH G,Silchar,99106,Assam,1']);
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'kvs-e2e-store-'));
const { ctx, net } = await launch(profile);
const page = ctx.pages()[0] || await ctx.newPage();
console.log('Storage robustness');

/** Write a raw record into IndexedDB (simulating corruption by another tool / partial write). */
async function putRaw(store, rec) {
  await page.evaluate(([s, r]) => window.KVSStore.open().then((db) => new Promise((res, rej) => {
    const t = db.transaction([s], 'readwrite'); t.objectStore(s).put(r); t.oncomplete = res; t.onerror = rej;
  })), [store, rec]);
}
/** Make every IndexedDB write fail with QuotaExceededError until restored. */
async function simulateQuota(on) {
  await page.evaluate((flag) => {
    if (flag) {
      window.__origPut = window.__origPut || IDBObjectStore.prototype.put;
      IDBObjectStore.prototype.put = function () { throw new DOMException('Quota exceeded (simulated)', 'QuotaExceededError'); };
    } else if (window.__origPut) { IDBObjectStore.prototype.put = window.__origPut; }
  }, on);
}

// --- guest: damaged single-year workspace -------------------------------------------
await page.goto(BASE + '/upload');
await waitLocalRender(page);
await putRaw('workspaces', { scope: 'guest', version: 9, data: { CLASS_X: 'garbage' } });
await page.goto(BASE + '/analysis/CLASS_X');
await waitLocalRender(page);
check((await page.textContent('#appContent')).includes('Locally stored analysis data is damaged'), 'damaged workspace detected, not rendered');
page.once('dialog', (d) => d.accept());
await page.click('#localResetBtn');
await page.waitForURL(/\/upload/);
await waitLocalRender(page);
check(await page.locator('#resultFile').count() === 1, 'damaged workspace deleted; upload page usable again');

// --- KV: damaged dataset + quota -----------------------------------------------------
const email = `st${run}@kvs.gov.in`;
await fetch(BASE + '/register', { method: 'POST', body: new URLSearchParams({ role: 'KV', name: 'Storage Test', designation: 'Principal',
  mobile: '9876543210', email, password: 'Passw0rd123', password_confirm: 'Passw0rd123', region_id: '', kv_id: '',
  claimed_kv_name: 'x', claimed_kv_code: 'x' }) });
const kvs = await (await fetch(BASE + '/api/public/kvs?q=E2EKV1')).json();
await fetch(BASE + '/register', { method: 'POST', body: new URLSearchParams({ role: 'KV', name: 'Storage Test', designation: 'Principal',
  mobile: '9876543210', email, password: 'Passw0rd123', password_confirm: 'Passw0rd123', region_id: String(kvs[0].region_id), kv_id: String(kvs[0].id) }) });
await accountAction(admin, email, { action: 'approve' });
await loginUi(page, email);
await page.waitForFunction(() => /\d \/ 5/.test(document.getElementById('capText').textContent));
const scope = await page.evaluate(() => window.KVS_CONFIG.scope);
await page.setInputFiles('#libFile', path.join(FILES, 'CLASS_X_2024.txt'));
await page.waitForSelector('#rvSave:not([disabled])', { timeout: 120000 });
await page.click('#rvSave');
await page.waitForFunction(() => document.getElementById('capText').textContent.trim() === '1 / 5');
await putRaw('kv_years', { id: scope + '|2023|CLASS_X', scope, schema: 1, exam_year: '2023', class_level: 'CLASS_X',
  kv: { id: 1 }, student_count: 40, students: [{ roll_no: '1' }] });
await page.reload();
await page.waitForSelector('#libTable table, #libTable .alert-error');
const lib = await page.textContent('#libTable');
check(lib.includes('Damaged records found') && lib.includes('student records incomplete'), 'damaged KV dataset flagged with reason');
check((await page.textContent('#capText')).trim() === '1 / 5', 'damaged dataset excluded from library and capacity');
await page.click('button[data-del-raw]');
await page.waitForFunction(() => !document.getElementById('libTable').textContent.includes('Damaged records'));
check(true, 'damaged dataset removed');
await simulateQuota(true);
await page.setInputFiles('#libFile', path.join(FILES, 'CLASS_X_2025.txt'));
await page.waitForSelector('#rvSave:not([disabled])', { timeout: 120000 });
await page.click('#rvSave');
await page.waitForSelector('#libAlert .alert-error');
const msg = await page.textContent('#libAlert');
check(msg.includes('run out of storage space') && msg.includes('existing datasets were not changed'), 'storage exhaustion reported clearly');
await simulateQuota(false);
await page.reload();
await page.waitForFunction(() => /\d \/ 5/.test(document.getElementById('capText').textContent));
check((await page.textContent('#capText')).trim() === '1 / 5', 'existing data intact after failed save');

// --- RO: damaged aggregate + quota -----------------------------------------------------
await page.evaluate(() => fetch('/logout', { method: 'POST' }));
const ro = `sro${run}@kvs.gov.in`;
const regions = await (await fetch(BASE + '/api/public/regions')).json();
const silchar = regions.find((r) => r.name === 'Silchar').id;
await fetch(BASE + '/register', { method: 'POST', body: new URLSearchParams({ role: 'RO', name: 'RO Storage', designation: 'AC',
  mobile: '9876543210', email: ro, password: 'Passw0rd123', password_confirm: 'Passw0rd123', region_id: String(silchar) }) });
await accountAction(admin, ro, { action: 'approve' });
await loginUi(page, ro);
await page.goto(BASE + '/ro/data');
await page.waitForFunction(() => document.getElementById('stKvs').textContent.trim() !== '—');
const roScope = await page.evaluate(() => window.KVS_CONFIG.scope);
await putRaw('ro_datasets', { id: roScope + '|2025|CLASS_X|77', scope: roScope, schema: 1, exam_year: '2025', class_level: 'CLASS_X',
  kv: { id: 77 }, student_count: 10, profile: { totals: null } });
await page.reload();
await page.waitForFunction(() => document.getElementById('roStored').textContent.includes('Damaged records'));
check(true, 'damaged regional dataset flagged');
await simulateQuota(true);
await page.setInputFiles('#roFiles', path.join(FILES, 'REGION_CLASS_X_2025_99106.txt'));
await page.waitForFunction(() => /file\(s\) ·/.test(document.getElementById('qProgress').textContent), null, { timeout: 120000 });
await page.click('#qSave');
await page.waitForSelector('#roAlert .alert-error');
check((await page.textContent('#roAlert')).includes('Nothing was saved'), 'regional save under storage exhaustion is all-or-nothing');
await simulateQuota(false);
await page.click('#qSave');
await page.waitForSelector('#roAlert .alert-custom:not(.alert-error)');
check((await page.textContent('#roAlert')).includes('Saved 1 dataset'), 'save succeeds once storage is available');
await page.goto(BASE + '/ro');
await page.waitForSelector('#rkTable', { state: 'attached', timeout: 120000 });
check((await page.textContent('#roContext')).includes('damaged'), 'analysis notes excluded damaged dataset');
check(await page.locator('#rkTable tbody tr').count() === 1, 'analysis uses only valid datasets');

const errs = net.errors.filter((e) => !/status of 4\d\d/.test(e));
check(errs.length === 0, 'no unexpected console errors', errs.slice(0, 5));
await ctx.close();
await admin.dispose();
process.exitCode = await report('storage');
