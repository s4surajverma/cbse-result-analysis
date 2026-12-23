// Guest single-year analysis: upload → analysis pages → local APIs → export → persistence.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import zlib from 'node:zlib';
import { BASE, FILES, launch, check, assertNoLeak, waitLocalRender, report } from './lib.mjs';

/** Text of one file inside a zip (an .xlsx is a zip). */
function zipText(file, name) {
  const b = fs.readFileSync(file);
  for (let p = b.readUInt32LE(b.lastIndexOf('PK\x05\x06', undefined, 'latin1') + 16); b.readUInt32LE(p) === 0x02014b50;) {
    const [size, n, extra, note, at] = [b.readUInt32LE(p + 20), b.readUInt16LE(p + 28), b.readUInt16LE(p + 30), b.readUInt16LE(p + 32), b.readUInt32LE(p + 42)];
    if (b.toString('utf8', p + 46, p + 46 + n) === name) {
      const start = at + 30 + b.readUInt16LE(at + 26) + b.readUInt16LE(at + 28);
      const data = b.subarray(start, start + size);
      return (b.readUInt16LE(p + 10) ? zlib.inflateRawSync(data) : data).toString('utf8');
    }
    p += 46 + n + extra + note;
  }
  return '';
}

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'kvs-e2e-guest-'));
console.log('Guest flow');
let { ctx, net } = await launch(profile);
let page = ctx.pages()[0] || await ctx.newPage();

const t0 = Date.now();
await page.goto(BASE + '/');
await waitLocalRender(page);
check(await page.locator('.welcome-hero').count() === 1, `dashboard rendered on device (${Date.now() - t0} ms incl. engine start)`);
check((await page.textContent('body')).includes('processed locally on your device'), 'privacy statement shown');

// An incomplete file is used only after confirmation
await page.goto(BASE + '/upload');
await waitLocalRender(page);
await page.setInputFiles('#resultFile', path.join(FILES, 'truncated_CLASS_X_2025.txt'));
await page.click('#resultBtn');
await page.waitForSelector('#uploadAnyway', { timeout: 60000 });
check(await page.locator('#alertContainer .msg-list li').count() > 0, 'incomplete file: reasons shown before anything is stored');
await page.waitForTimeout(6500);   // longer than ordinary messages stay
check(await page.locator('#uploadAnyway').isVisible(), 'the question stays until it is answered');
{
  const reloaded = page.waitForEvent('load', { timeout: 60000 });
  await page.click('#uploadAnyway');
  await page.waitForFunction(() => /Parsed \d+ students for /.test(document.querySelector('#alertContainer').textContent), null, { timeout: 60000 });
  check(true, 'incomplete file used after confirmation');
  await reloaded;
  await waitLocalRender(page);
  await page.evaluate(() => fetch('/api/delete/results/CLASS_X', { method: 'POST' }));
}

// Upload Class X and XII
for (const cls of ['CLASS_X', 'CLASS_XII']) {
  await page.goto(BASE + '/upload');
  await waitLocalRender(page);
  await page.setInputFiles('#resultFile', path.join(FILES, `${cls}_2025.txt`));
  const reloaded = page.waitForEvent('load', { timeout: 60000 });   // the page reloads itself after a successful upload
  await page.click('#resultBtn');
  await page.waitForSelector('#alertContainer .alert-custom', { timeout: 60000 });
  const msg = await page.textContent('#alertContainer');
  check(/Parsed \d+ students for /.test(msg), `${cls} parsed locally: ${msg.trim()}`);
  await reloaded;
}

// Mismatched school must be rejected with the original message
await page.goto(BASE + '/upload');
await waitLocalRender(page);
await page.setInputFiles('#resultFile', path.join(FILES, 'REGION_CLASS_X_2025_99105.txt'));
await page.click('#resultBtn');
await page.waitForSelector('#alertContainer .alert-error', { timeout: 60000 });
check((await page.textContent('#alertContainer')).includes('School mismatch'), 'school mismatch rejected');

// A file of several schools is refused
await page.goto(BASE + '/upload');
await waitLocalRender(page);
await page.setInputFiles('#resultFile', path.join(FILES, 'REGION_CLASS_X_2025_combined.txt'));
await page.click('#resultBtn');
await page.waitForSelector('#alertContainer .alert-error', { timeout: 60000 });
check(/results of 5 schools/.test(await page.textContent('#alertContainer')), 'file with several schools refused');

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
await page.click('[data-bs-target="#printSettings"]');
await page.waitForSelector('#printSettings.show');
await page.fill('#psAddress', 'Sector 5, Testpur');
await page.fill('#psSig2', 'Vice Principal');
await page.click('#printSettings button[type=submit]');
await page.waitForFunction(() => document.querySelector('#psState').textContent.startsWith('Saved. Used'));
await page.reload();
await waitLocalRender(page);
check(await page.inputValue('#psAddress') === 'Sector 5, Testpur' && await page.inputValue('#psSig2') === 'Vice Principal',
  'address and signatories are kept in this browser');
const [dl] = await Promise.all([
  page.waitForEvent('download', { timeout: 180000 }),
  page.click('[data-export="/api/export/CLASS_X"][data-fmt="xlsx"]'),
]);
const dlPath = path.join(profile, 'export.xlsx');
await dl.saveAs(dlPath);
const size = fs.statSync(dlPath).size;
check(dl.suggestedFilename() === 'Result_Analysis_CLASS_X.xlsx' && size > 5000, `Excel export generated locally (${size} bytes)`);
const texts = zipText(dlPath, 'xl/worksheets/sheet1.xml');
check(texts.includes('Sector 5, Testpur') && texts.includes('Vice Principal') && texts.includes('Examination In-charge'),
  'address and signatories are printed in the Excel report');
for (const [url, name] of [['/api/export/CLASS_XII', 'Result_Analysis_CLASS_XII.pdf'], ['/api/export_combined', 'Result_Analysis_Combined.pdf']]) {
  const [pdf] = await Promise.all([page.waitForEvent('download', { timeout: 180000 }), page.click(`[data-export="${url}"][data-fmt="pdf"]`)]);
  const file = path.join(profile, name);
  await pdf.saveAs(file);
  const b = fs.readFileSync(file);
  check(pdf.suggestedFilename() === name && b.subarray(0, 5).toString() === '%PDF-' && b.length > 20000, `${name} made on the device (${b.length} bytes)`);
}
check(await page.locator('[data-export]:disabled').count() === 0, 'the buttons can be used again after the download');
await page.click('[data-bs-target="#printSettings"]');
await page.waitForSelector('#printSettings.show');
check(await page.locator('#psNote').isHidden(), 'no note about Hindi while the address is in English');
await page.fill('#psAddress', '\u0938\u0947\u0915\u094d\u091f\u0930 5');
check(await page.locator('#psNote').isVisible(), 'a note says that Hindi is printed in the Excel files only');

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
