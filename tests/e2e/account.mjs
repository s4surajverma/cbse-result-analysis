// Passwords (change, forgotten, temporary) and the full backup of a KV account.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { BASE, FILES, launch, check, report, adminSession, importKvs, accountAction, loginUi, ADMIN_PW, assertNoLeak, shot } from './lib.mjs';

const run = Date.now().toString().slice(-6), email = `ac${run}@kvs.gov.in`;
console.log('Account: passwords and full backup');
const admin = await adminSession();
await importKvs(admin, ['E2EKV1,KV E2E Alpha,Patna,99001,Bihar,1']);
const kvs = await (await fetch(BASE + '/api/public/kvs?q=E2EKV1')).json();
await fetch(BASE + '/register', { method: 'POST', body: new URLSearchParams({ role: 'KV', name: 'Account Test', designation: 'Principal',
  mobile: '9876543210', email, password: 'Passw0rd123', password_confirm: 'Passw0rd123', region_id: String(kvs[0].region_id), kv_id: String(kvs[0].id) }) });
await accountAction(admin, email, { action: 'approve' });

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'kvs-e2e-acct-'));
const { ctx, net } = await launch(profile);
const page = ctx.pages()[0] || await ctx.newPage();
const said = [];
page.on('dialog', (d) => { said.push(d.message()); d.accept().catch(() => {}); });

// --- change the password -----------------------------------------------------------------
await loginUi(page, email);
await page.goto(BASE + '/account');
async function change(now, next) {
  await page.fill('#currentPassword', now); await page.fill('#newPassword', next); await page.fill('#newPassword2', next);
  await Promise.all([page.waitForEvent('load'), page.click('#password button[type=submit]')]);
}
await change('wrong', 'Better1pass');
check((await page.textContent('#password')).includes('Current password is not correct'), 'wrong current password refused');
await change('Passw0rd123', 'Better1pass');
check((await page.textContent('#appContent')).includes('Your password is changed'), 'user changes the password and stays logged in');

// --- full backup of the account: library, single-year data and settings ---------------------
await page.goto(BASE + '/kv/library');
await page.waitForFunction(() => /\d \/ 5/.test(document.getElementById('capText').textContent));
await page.setInputFiles('#libFile', path.join(FILES, 'CLASS_X_2024.txt'));
await page.waitForSelector('#rvSave:not([disabled])', { timeout: 120000 });
await page.click('#rvSave');
await page.waitForFunction(() => document.getElementById('capText').textContent.trim() === '1 / 5');
await page.goto(BASE + '/setup');
await page.setInputFiles('#suFile', path.join(FILES, 'CLASS_X_2025.txt'));
await page.waitForSelector('#secTable tr[data-roll]', { timeout: 90000 });
await page.fill('#bkSection', 'A'); await page.click('#bkApply'); await page.click('#suSave');
await page.waitForFunction(() => /Saved \d+/.test(document.getElementById('suAlert').textContent), null, { timeout: 60000 });
await page.goto(BASE + '/kv/library');
await page.waitForFunction(() => document.getElementById('capText').textContent.trim() === '1 / 5');
const [d] = await Promise.all([page.waitForEvent('download'), page.click('#backupBtn')]);
const file = path.join(profile, 'full.json');
await d.saveAs(file);
const b = JSON.parse(fs.readFileSync(file, 'utf8'));
check(b.records.length === 1 && b.workspace.CLASS_X.length > 0 && Object.keys(b.workspace.students).length === b.workspace.CLASS_X.length,
  'Results Library backup now also holds the single-year result and sections');

const restore = async (obj) => {
  await page.evaluate(() => { document.getElementById('libAlert').innerHTML = ''; });
  await page.setInputFiles('#restoreInput', { name: 'b.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(obj)) });
  await page.waitForSelector('#libAlert .alert-custom');
  return page.textContent('#libAlert');
};
check((await restore({ ...b, kv_id: b.kv_id + 999 })).includes('different Vidyalaya'), 'backup of another Vidyalaya refused');
await page.click('.user-chip');
await page.click('.dropdown-menu [data-remove-my-data]');
await page.waitForSelector('#removeDataModal.show #removeDataList');
await Promise.all([page.waitForURL(/my-data/), page.click('#removeDataConfirm')]);
await page.goto(BASE + '/kv/library');
await page.waitForFunction(() => document.getElementById('capText').textContent.trim() === '0 / 5');
check(true, 'removal empties the library as well');
const old = { format: b.format, kind: 'kv', schema: b.schema, created_at: b.created_at, records: b.records };
check(/^\s*Restored/.test(await restore(old)), 'a backup made by an earlier version still restores');
await restore(b);
const ws = await page.evaluate(() => window.KVSStore.getWorkspace(window.KVS_CONFIG.scope).then((w) => Object.keys(w.data.students || {}).length));
check(ws === b.workspace.CLASS_X.length, 'single-year data and sections are back');

// --- forgotten password --------------------------------------------------------------------
await page.evaluate(() => fetch('/logout', { method: 'POST' }));
await page.goto(BASE + '/login');
await page.click('a[href="/forgot-password"]');
await page.fill('#forgotEmail', email);
await Promise.all([page.waitForEvent('load'), page.click('form[action="/forgot-password"] button')]);
check((await page.textContent('#forgotSent')).includes('sent to the Superadmin'), 'forgotten password: request goes to the Superadmin');
await shot(page, 'forgot_sent');
const sa = await launch(fs.mkdtempSync(path.join(os.tmpdir(), 'kvs-e2e-sa-')));
const sp = sa.ctx.pages()[0];
await sp.goto(BASE + '/superuser/login');
await sp.fill('[name=username]', 'admin'); await sp.fill('[name=password]', ADMIN_PW);
await Promise.all([sp.waitForURL(/\/superuser$/), sp.click('button[type=submit]')]);
await sp.goto(BASE + '/superuser/accounts');
const row = sp.locator('#resetRequests li', { hasText: email });
await shot(sp, 'superadmin_request');
await row.locator('[data-new-password]').click();
await sp.waitForSelector('#pwModal.show');
check((await sp.textContent('#pwAsk')).includes('9876543210'), 'Superadmin sees the number to call before anything changes');
await sp.waitForTimeout(400); await shot(sp, 'superadmin_ask');
await sp.click('#pwCreate');
await sp.waitForSelector('#pwDone:not([hidden])');
const temporary = await sp.inputValue('#pwValue');
check(/^[a-z]+\d{5}$/.test(temporary) && await sp.locator('#pwCreate').isHidden(), 'one click gives a temporary password that is easy to read out');
await shot(sp, 'superadmin_password');
await Promise.all([sp.waitForEvent('load'), sp.click('#pwClose')]);
check(await row.count() === 0, 'the request is settled');
await sa.ctx.close();
await page.goto(BASE + '/login');
await page.fill('#loginEmail', email); await page.fill('#loginPassword', temporary);
await Promise.all([page.waitForURL(/\/account$/), page.click('form[action="/login"] button[type=submit]')]);
check(await page.locator('#currentPassword').count() === 0 && (await page.textContent('#password')).includes('Choose your password'), 'after login the user only chooses a new password');
await page.waitForTimeout(700); await shot(page, 'choose_password');
await page.fill('#newPassword', 'Fresh1pass'); await page.fill('#newPassword2', 'Fresh1pass');
await Promise.all([page.waitForURL(/changed=1/), page.click('#password button[type=submit]')]);
await page.click('#appContent .alert-custom a');
await page.waitForFunction(() => document.getElementById('capText').textContent.trim() === '1 / 5');
check(true, 'Continue opens the Results Library; stored results are still there');
await page.evaluate(() => fetch('/logout', { method: 'POST' }));
await loginUi(page, email, 'Fresh1pass');
check(true, 'login with the own password');

assertNoLeak(net);
const errs = [...net.errors, ...sa.net.errors].filter((e) => !/status of 4\d\d/.test(e));
check(errs.length === 0, 'no unexpected console errors', errs.slice(0, 5));
await ctx.close();
await admin.dispose();
process.exitCode = await report('account');
