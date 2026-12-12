// Guest single-year analysis: upload → analysis pages → local APIs → export → persistence.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { BASE, FILES, launch, check, assertNoLeak, waitLocalRender, report } from './lib.mjs';

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'kvs-e2e-guest-'));
console.log('Guest flow');
let { ctx, net } = await launch(profile);
let page = ctx.pages()[0] || await ctx.newPage();

const t0 = Date.now();
await page.goto(BASE + '/');
await waitLocalRender(page);
check(await page.locator('.welcome-hero').count() === 1, `dashboard rendered on device (${Date.now() - t0} ms incl. engine start)`);
check((await page.textContent('body')).includes('processed locally on your device'), 'privacy statement shown');

// Upload Class X and XII
for (const cls of ['CLASS_X', 'CLASS_XII']) {
  await page.goto(BASE + '/upload');
  await waitLocalRender(page);
  await page.setInputFiles('#resultFile', path.join(FILES, `${cls}_2025.txt`));
  await page.click('#resultBtn');
  await page.waitForSelector('#alertContainer .alert-custom', { timeout: 60000 });
  const msg = await page.textContent('#alertContainer');
  check(/Parsed \d+ students for /.test(msg), `${cls} parsed locally: ${msg.trim()}`);
  await page.waitForLoadState('load');
  await page.waitForTimeout(1700);
}

// Mismatched school must be rejected with the original message
await page.goto(BASE + '/upload');
await waitLocalRender(page);
await page.setInputFiles('#resultFile', path.join(FILES, 'REGION_CLASS_X_2025_99105.txt'));
await page.click('#resultBtn');
await page.waitForSelector('#alertContainer .alert-error', { timeout: 60000 });
check((await page.textContent('#alertContainer')).includes('School mismatch'), 'school mismatch rejected');

// Analysis pages
const pages = ['/analysis/CLASS_X', '/analysis/CLASS_X?mode=best_5', '/analysis/CLASS_X/subjects', '/analysis/CLASS_X/students',
  '/analysis/CLASS_X/failures', '/analysis/CLASS_X/toppers/ninety', '/analysis/CLASS_XII/streams', '/analysis/CLASS_XII/sections',
  '/analysis/CLASS_XII/teachers', '/advanced-analysis', '/export', '/'];
for (const p of pages) {
  const s = Date.now();
  await page.goto(BASE + p);
  await waitLocalRender(page);
  const ok = await page.locator('#appContent .page-hero, #appContent .welcome-hero').count();
  const err = await page.locator('text=Could not prepare the analysis').count();
  check(ok > 0 && !err, `${p} rendered (${Date.now() - s} ms)`);
}
check((await page.locator('.welcome-hero').textContent()).includes('KENDRIYA VIDYALAYA TEST ONE'), 'dashboard shows school from local data');
const badge = await page.locator('[data-local-count="CLASS_X"]').textContent();
check(Number(badge) > 0, 'sidebar count badge filled from local data: ' + badge);

// Student list modal (DOMContentLoaded script must have run) and subject modal (local API)
await page.goto(BASE + '/analysis/CLASS_X/subjects');
await waitLocalRender(page);
await page.locator('button[onclick^="openDetailedView"]').first().click();
await page.waitForSelector('#subjectDetailModal.show', { timeout: 60000 });
await page.waitForFunction(() => document.querySelector('#subjectDetailModal').textContent.includes('QZX'), null, { timeout: 60000 });
check(true, 'subject detail modal loaded student rows through the on-device API');
await page.keyboard.press('Escape');
const apiResult = await page.evaluate(async () => {
  const r = await fetch('/api/analysis/CLASS_X/subjects/086/students');
  return { status: r.status, n: (await r.json()).length };
});
check(apiResult.status === 200 && apiResult.n > 0, 'subject students API served on device', apiResult);
const failedRes = await page.evaluate(async () => (await fetch('/api/analysis/CLASS_X/subjects/041/failed')).status);
check(failedRes === 200, 'subject failed API served on device');

// Export (Excel generated in the browser)
await page.goto(BASE + '/export');
await waitLocalRender(page);
const [dl] = await Promise.all([
  page.waitForEvent('download', { timeout: 180000 }),
  page.locator('.export-btn').first().click(),
]);
const dlPath = path.join(profile, 'export.xlsx');
await dl.saveAs(dlPath);
const size = fs.statSync(dlPath).size;
check(dl.suggestedFilename() === 'Result_Analysis_CLASS_X.xlsx' && size > 5000, `Excel export generated locally (${size} bytes)`);

// Direct server calls to removed processing endpoints are refused
const direct = await page.evaluate(async () => {
  const fd = new FormData(); fd.append('file', new Blob(['x']), 'a.txt');
  const orig = await (await fetch('/static/css/styles.css')).status; // sanity: normal network fetch works
  const xhr = await new Promise((res) => { const x = new XMLHttpRequest(); x.open('POST', '/api/upload/result'); x.onload = () => res(x.status); x.send(fd); });
  return { orig, xhr };
});
check(direct.xhr === 415, 'server rejects a raw multipart upload attempt (415)', direct);

// Persistence across a browser restart
await ctx.close();
const net1 = net;
({ ctx, net } = await launch(profile));
page = ctx.pages()[0] || await ctx.newPage();
await page.goto(BASE + '/analysis/CLASS_XII');
await waitLocalRender(page);
check(await page.locator('table.table-dark-custom').count() > 0, 'Class XII data persisted after browser restart');

// Deletion
await page.goto(BASE + '/upload');
await waitLocalRender(page);
page.once('dialog', (d) => d.accept());
await Promise.all([page.waitForEvent('load', { timeout: 30000 }), page.locator('button:has-text("Delete Class X Results")').click()]);
await page.goto(BASE + '/analysis/CLASS_X');
await waitLocalRender(page);
check(await page.locator('text=No Data Available').count() === 1, 'Class X deleted from local storage');

assertNoLeak({ requests: [...net1.requests, ...net.requests] });
// The deliberate raw-upload probe above produces the single expected 415.
const errs = [...net1.errors, ...net.errors].filter((e) => !/status of 415/.test(e));
check(errs.length === 0, 'no console errors / CSP violations', errs.slice(0, 5));
await ctx.close();
process.exitCode = await report('guest');
