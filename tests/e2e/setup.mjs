// Guided setup → sections and teachers on screen → page exports, sheet choice, wide tables → full backup, removal, restore.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { BASE, FILES, launch, check, assertNoLeak, waitLocalRender, report, shot } from './lib.mjs';

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'kvs-e2e-setup-'));
console.log('Guided setup, page exports, backup and removal');
const { ctx, net } = await launch(profile);
const page = ctx.pages()[0] || await ctx.newPage();
const said = [];
page.on('dialog', (d) => { said.push(d.message()); d.accept().catch(() => {}); });
const text = (sel) => page.textContent(sel);
const steps = () => page.$$eval('#suSteps li', (l) => l.map((x) => /is-(done|part|todo)/.exec(x.className)[1]).join(' '));
async function save() {
  await page.click('#suSave');
  await page.waitForFunction(() => /Saved \d+/.test(document.getElementById('suAlert').textContent), null, { timeout: 60000 });
  return text('#suAlert');
}
async function download(action) {
  const [d] = await Promise.all([page.waitForEvent('download', { timeout: 120000 }), action()]);
  const file = path.join(profile, d.suggestedFilename());
  await d.saveAs(file);
  return { name: d.suggestedFilename(), file };
}
const isPdf = (file) => fs.readFileSync(file).subarray(0, 5).toString() === '%PDF-';
/** Sheet names of an .xlsx, read from xl/workbook.xml inside the zip. */
async function sheets(file) {
  const zlib = await import('node:zlib');
  const b = fs.readFileSync(file);
  for (let p = b.readUInt32LE(b.lastIndexOf('PK\x05\x06', undefined, 'latin1') + 16); b.readUInt32LE(p) === 0x02014b50;) {
    const [size, n, extra, note, at] = [b.readUInt32LE(p + 20), b.readUInt16LE(p + 28), b.readUInt16LE(p + 30), b.readUInt16LE(p + 32), b.readUInt32LE(p + 42)];
    if (b.toString('utf8', p + 46, p + 46 + n) === 'xl/workbook.xml') {
      const s = at + 30 + b.readUInt16LE(at + 26) + b.readUInt16LE(at + 28), d = b.subarray(s, s + size);
      const xml = (b.readUInt16LE(p + 10) ? zlib.inflateRawSync(d) : d).toString('utf8');
      return [...xml.matchAll(/<sheet [^>]*name="([^"]+)"/g)].map((m) => m[1]);
    }
    p += 46 + n + extra + note;
  }
  return [];
}

// --- upload in the guided page --------------------------------------------------------
await page.goto(BASE + '/');
await waitLocalRender(page);
await page.waitForSelector('#setupStrip');
check((await text('#setupStrip')).includes('Start guided setup'), 'dashboard offers the guided setup to a new user');
check(await page.locator('.side-link[data-remove-my-data]').isHidden(), '"Remove My Data" is not in the menu while nothing is stored');
await page.click('#setupStrip .btn-primary-custom');
await page.waitForSelector('#suFile', { state: 'attached' });
await page.setInputFiles('#suFile', path.join(FILES, 'CLASS_X_2025.txt'));
await page.waitForSelector('#secTable tr[data-roll]', { timeout: 90000 });
check(await steps() === 'done todo todo part', 'result uploaded, page moves on to Sections', await steps());

// --- sections -------------------------------------------------------------------------
const rolls = await page.$$eval('#secTable tr[data-roll]', (r) => r.map((x) => x.dataset.roll));
await page.locator('[data-f="section"]').first().fill('c');
await page.locator('[data-f="section"]').first().press('Enter');
check(await page.locator('[data-f="section"]').first().inputValue() === 'C' && (await text('#suSaveText')) === '1 unsaved change', 'typed section is capitalised and waits for saving');
await page.evaluate((r) => {        // two columns copied from Excel, in another order than the table
  const el = document.querySelector('[data-f="section"]'), d = new DataTransfer();
  d.setData('text', [...r].reverse().map((x, i) => x + '\t' + (i < 20 ? 'B' : 'A')).join('\r\n') + '\r\n');
  el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: d, bubbles: true, cancelable: true }));
}, rolls);
const typed = await page.$$eval('[data-f="section"]', (e) => e.map((x) => x.value).join(''));
check(typed === 'A'.repeat(rolls.length - 20) + 'B'.repeat(20), 'roll number and section pasted from Excel are matched by roll number', typed);
await page.selectOption('#bkWho', 'range');
await page.fill('#bkFrom', rolls[0]); await page.fill('#bkTo', rolls[4]); await page.fill('#bkSection', 'C');
await page.click('#bkApply');
check(/Section C 5/.test(await text('#flChips')), 'a range of roll numbers is set at once');
check((await save()).includes(`Saved ${rolls.length} students`), 'sections saved on the device');
check(await steps() === 'done done todo part', 'Sections step is complete', await steps());
await page.locator('[data-f="section"]').first().fill('D');
await page.locator('[data-f="section"]').first().press('Tab');
await page.click('#suSteps [data-step="teachers"]');
check(said.some((m) => /1 unsaved change/.test(m)), 'leaving with unsaved changes asks first');

// --- teachers -------------------------------------------------------------------------
await page.waitForSelector('#tchTable');
check(await page.locator('#tchTable tbody tr').count() === 3, 'one row per section, taken from the saved sections');
const cell = (i) => page.locator('#tchTable [data-cell]').nth(i);
await cell(0).fill('Asha Rao'); await cell(0).press('Enter');
await page.evaluate(() => {
  const el = document.querySelectorAll('#tchTable tbody tr')[1].querySelector('[data-cell]'), d = new DataTransfer();
  d.setData('text', 'Asha Rao\tRavi Kumar\nAsha Rao\tMeena Devi; Ravi Kumar');
  el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: d, bubbles: true, cancelable: true }));
});
check((await text('#suSaveText')) === '5 unsaved changes', 'a block of names is pasted into the grid', await text('#suSaveText'));
await cell(0).fill('Asha R. Rao'); await cell(0).press('Tab');
await page.click('#suReplaceAll');
check(await page.$$eval('#tchTable [data-cell]', (e) => e.filter((x) => x.value === 'Asha R. Rao').length) === 3, 'a corrected name is offered for every section of the teacher');
await save();
check(await steps() === 'done done part part', 'teachers saved, step partly done', await steps());
await shot(page, 'setup_teachers');

// --- strip, wide tables, colour of the lowest mark ----------------------------------------
await page.goto(BASE + '/analysis/CLASS_X/teachers');
await waitLocalRender(page);
check((await text('#appContent')).includes('Asha R. Rao'), 'Teacher Analysis uses the typed teachers');
await page.goto(BASE + '/analysis/CLASS_X/subjects');
await waitLocalRender(page);
await page.waitForSelector('.table-tools');
const wide = await page.evaluate(async () => {
  const w = document.querySelector('.table-responsive.is-wide'), hint = document.querySelector('.table-tools .tt-hint').textContent;
  w.scrollLeft = 400;
  await new Promise((r) => setTimeout(r, 200));
  const c = w.querySelector('tbody .stick-col'), a = c.getBoundingClientRect(), b = w.getBoundingClientRect();
  return { hint, name: c.textContent.trim(), offset: Math.round(a.left - b.left), scrolled: w.scrollLeft };
});
check(/more columns/.test(wide.hint) && wide.name === 'Boys' && wide.scrolled > 100 && wide.offset <= 2, 'wide table: hidden columns announced, first column stays in view', wide);
const before = await page.evaluate(() => document.querySelector('.table-responsive table').scrollWidth);
await page.locator('.tt-compact').first().click();
const after = await page.evaluate(() => document.querySelector('.table-responsive table').scrollWidth);
await page.reload();
await waitLocalRender(page);
check(after < before && await page.evaluate(() => document.documentElement.classList.contains('tables-compact')), `compact view narrows the table (${before} → ${after} px) and is remembered`);
const low = await page.$$eval('.min-low', (e) => e.map((x) => parseInt(x.textContent, 10)));
check(low.every((n) => n < 33), 'only failing lowest marks are red', low);

// --- exports --------------------------------------------------------------------------
await page.waitForSelector('#pageExportBtn');
let d = await download(() => page.click('#pageExportBtn'));
let names = await sheets(d.file);
check(d.name === 'Result_Analysis_CLASS_X_subjects.xlsx' && names[0] === 'Index' && !names.includes('Student_Details'), 'Subject Analysis exports only its own sheets', [d.name, names]);
d = await download(() => page.click('#pagePdfBtn'));
check(d.name === 'Result_Analysis_CLASS_X_subjects.pdf' && isPdf(d.file), 'the same page as a PDF', d.name);
await page.click('#pageExport .dropdown-toggle');
const menu = await page.evaluate(() => {      // the menu must not be cut off by the card it opens from
  const m = document.querySelector('#pageExport .dropdown-menu'), b = [...m.querySelectorAll('.dropdown-item')].pop().getBoundingClientRect();
  return m.contains(document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2));
});
check(menu, 'the whole menu of the download buttons can be seen');
d = await download(() => page.click('#pageExport [data-full][data-fmt="pdf"]'));
check(d.name === 'Result_Analysis_CLASS_X.pdf' && isPdf(d.file), 'full report as a PDF from the menu', d.name);
await page.goto(BASE + '/analysis/CLASS_X');
await waitLocalRender(page);
await page.waitForSelector('#pageExportBtn');
d = await download(() => page.click('#pageExportBtn'));
check((await sheets(d.file)).join() === 'School_Summary', 'KV Summary has an Excel button too');
await page.goto(BASE + '/export');
await waitLocalRender(page);
await page.waitForSelector('#sheetForm');
await page.click('#sheetAll');
check(await page.locator('#sheetGo').isDisabled() && await page.locator('#sheetPdf').isDisabled(), 'nothing chosen: download not possible');
await page.check('#sheet_teachers'); await page.check('#sheet_failures');
d = await download(() => page.click('#sheetGo'));
names = await sheets(d.file);
check(names.join() === 'Teacher-Subject,Teacher-Section,Failure_Analysis', 'Export page writes the chosen sheets', names);
d = await download(() => page.click('#sheetPdf'));
check(d.name === 'Result_Analysis_CLASS_X_selected.pdf' && isPdf(d.file), 'the chosen parts as a PDF', d.name);
await page.reload();
await waitLocalRender(page);
check(await page.isChecked('#sheet_teachers') && !(await page.isChecked('#sheet_summary')), 'the choice is remembered');

// --- backup, removal, restore ------------------------------------------------------------
await page.goto(BASE + '/my-data');
await page.waitForFunction(() => /Teacher mapping/.test(document.getElementById('mdList').textContent));
const list = await text('#mdList');
d = await download(() => page.click('#mdBackup'));
const backup = JSON.parse(fs.readFileSync(d.file, 'utf8'));
check(backup.workspace.CLASS_X.length === rolls.length && Object.keys(backup.workspace.students).length === rolls.length && backup.workspace.mappings.length === 6,
  'full backup holds the result, the sections and the teacher mapping');
await page.click('.side-link[data-remove-my-data]');
await page.waitForSelector('#removeDataModal.show #removeDataList');
check((await text('#removeDataList')).includes('Teacher mapping'), 'removal lists what will be deleted');
await Promise.all([page.waitForURL(/removed=1|\/my-data$/), page.click('#removeDataConfirm')]);
await page.waitForFunction(() => /has been removed/.test(document.getElementById('mdAlert').textContent));
const left = await page.evaluate(() => window.KVSStore.open().then((db) => Promise.all([...db.objectStoreNames].map((n) => new Promise((r) => {
  const q = db.transaction(n).objectStore(n).count(); q.onsuccess = () => r(q.result); })))));
check(left.every((n) => n === 0), 'nothing is left in the browser storage', left);
await page.setInputFiles('#mdRestore', { name: 'x.json', mimeType: 'application/json', buffer: Buffer.from('{"format":"other"}') });
await page.waitForSelector('#mdAlert .alert-error');
check((await text('#mdAlert')).includes('not a KVS Result Analyser backup'), 'a wrong file is refused');
const evil = JSON.parse(JSON.stringify(backup));
evil.workspace.teachers[Object.keys(evil.workspace.teachers)[0]].name = '<img src=x onerror=alert(1)>';
await page.setInputFiles('#mdRestore', { name: 'x.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(evil)) });
await page.waitForFunction(() => /^Restored/.test(document.getElementById('mdAlert').textContent.trim()));
const name = await page.evaluate(() => window.KVSStore.getWorkspace('guest').then((w) => Object.values(w.data.teachers)[0].name));
check(!/[<>]/.test(name), 'markup in a backup file is neutralised', name);
await page.setInputFiles('#mdRestore', d.file);
await page.waitForFunction(() => !/img src/.test(document.getElementById('mdAlert').textContent) && /Teacher mapping/.test(document.getElementById('mdList').textContent));
await page.waitForTimeout(300);
check(await text('#mdList') === list && said.some((m) => /This replaces the single-year result/.test(m)), 'restored completely, after a warning that stored data is replaced');
await page.goto(BASE + '/analysis/CLASS_X/teachers');
await waitLocalRender(page);
check((await text('#appContent')).includes('Asha R. Rao'), 'pages work on the restored data');

assertNoLeak(net, ['Asha R. Rao']);
check(net.errors.length === 0, 'no console errors / CSP violations', net.errors.slice(0, 5));
await ctx.close();
process.exitCode = await report('setup');
