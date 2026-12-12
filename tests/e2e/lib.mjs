// Shared helpers for browser end-to-end tests (playwright-core + installed Chrome).
import { chromium } from 'playwright-core';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const HERE = path.dirname(fileURLToPath(import.meta.url));
export const FILES = path.join(HERE, 'artifacts', 'files');
export const BASE = process.env.E2E_BASE || 'http://127.0.0.1:8765';
// Every synthetic student name contains this marker (tests/fixtures/gazette_factory.py).
export const STUDENT_MARKER = 'QZX';

const CHROME_PATHS = [
  process.env.CHROME_PATH,
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/usr/bin/google-chrome', '/usr/bin/chromium',
].filter(Boolean);

export function chromePath() {
  const p = CHROME_PATHS.find((c) => fs.existsSync(c));
  if (!p) throw new Error('Chrome not found; set CHROME_PATH');
  return p;
}

let failures = 0;
export function check(cond, label, extra) {
  if (cond) console.log('  ✓ ' + label);
  else { failures++; console.log('  ✗ ' + label + (extra !== undefined ? '  → ' + JSON.stringify(extra).slice(0, 400) : '')); }
  return cond;
}
export function failureCount() { return failures; }

/** Launch a persistent profile (so IndexedDB survives "browser restarts"). */
export async function launch(profileDir, opts = {}) {
  const ctx = await chromium.launchPersistentContext(profileDir, {
    executablePath: chromePath(), headless: opts.headless ?? true, acceptDownloads: true,
    viewport: { width: 1400, height: 900 },
  });
  const net = { requests: [], violations: [], errors: [] };
  ctx.on('request', (req) => {
    let body = '';
    try { body = req.postData() || ''; } catch (e) { body = '<binary>'; }
    net.requests.push({ url: req.url(), method: req.method(), body, type: req.resourceType() });
  });
  ctx.on('page', (p) => attachPage(p, net));
  ctx.pages().forEach((p) => attachPage(p, net));
  return { ctx, net };
}

function attachPage(page, net) {
  page.on('console', (m) => { if (m.type() === 'error') net.errors.push(m.text()); });
  page.on('pageerror', (e) => net.errors.push('pageerror: ' + e.message));
  page.on('worker', (w) => w.on('console', (m) => { if (m.type() === 'error') net.errors.push('worker: ' + m.text()); }));
  page.addInitScript(() => {
    document.addEventListener('securitypolicyviolation', (e) => {
      console.error('CSP violation: ' + e.violatedDirective + ' ' + e.blockedURI);
    });
  });
}

/** Assert no request carried student identifiers or gazette content to any server. */
export function assertNoLeak(net, extraNeedles = []) {
  const needles = [STUDENT_MARKER, 'ESSENTIAL REPEAT', 'SCHOOL : -', ...extraNeedles];
  const leaks = net.requests.filter((r) => needles.some((n) => (r.url + ' ' + r.body).includes(n)));
  check(leaks.length === 0, `no request (of ${net.requests.length}) contains student data or gazette text`, leaks.slice(0, 3));
  const posts = net.requests.filter((r) => r.method !== 'GET' && r.url.startsWith(BASE));
  const bad = posts.filter((r) => /multipart\/form-data|Content-Disposition: form-data/i.test(r.body));
  check(bad.length === 0, 'no multipart/file upload was sent to the server', bad.slice(0, 3));
  return posts;
}

export async function waitLocalRender(page, timeout = 120000) {
  await page.waitForFunction(() => !document.getElementById('localPageRoot') ||
    !document.querySelector('.local-loader'), null, { timeout });
}

export async function report(name) {
  console.log(`\n${name}: ${failures === 0 ? 'PASSED' : failures + ' CHECK(S) FAILED'}`);
  return failures;
}

// ---- Superadmin helpers (same form endpoints the admin UI posts to) ----
import { request } from 'playwright-core';
export const ADMIN_PW = process.env.E2E_ADMIN_PW || 'Admin@12345';

export async function adminSession() {
  const api = await request.newContext({ baseURL: BASE });
  const r = await api.post('/superuser/login', { form: { username: 'admin', password: ADMIN_PW }, maxRedirects: 0 });
  if (r.status() !== 303) throw new Error('superadmin login failed: ' + r.status());
  return api;
}

export async function importKvs(api, rows) {
  const csv = 'kv_code,kv_name,region,cbse_school_code,state,is_active\n' + rows.join('\n') + '\n';
  const r = await api.post('/superuser/institutions/import', {
    multipart: { file: { name: 'kvs.csv', mimeType: 'text/csv', buffer: Buffer.from(csv) } }, maxRedirects: 0 });
  const loc = r.headers()['location'] || '';
  if (!loc.endsWith('err=')) throw new Error('KV import failed: ' + decodeURIComponent(loc));
}

export async function userIdByEmail(api, email) {
  const html = await (await api.get('/superuser/accounts?status=ALL&q=' + encodeURIComponent(email))).text();
  const m = /&#34;id&#34;: (\d+)/.exec(html);
  if (!m) throw new Error('user not found: ' + email);
  return m[1];
}

export async function accountAction(api, email, form) {
  const id = await userIdByEmail(api, email);
  const r = await api.post(`/superuser/accounts/${id}/action`, { form: { back_status: 'ALL', ...form }, maxRedirects: 0 });
  const loc = decodeURIComponent(r.headers()['location'] || '');
  if (/err=[^&]+/.test(loc)) throw new Error('account action failed: ' + loc);
}

export async function loginUi(page, email, password = 'Passw0rd123') {
  await page.goto(BASE + '/login');
  await page.fill('#loginEmail', email);
  await page.fill('#loginPassword', password);
  await Promise.all([page.waitForLoadState('load'), page.click('form[action="/login"] button[type=submit]')]);
}

export async function logoutUi(page) {
  await page.goto(BASE + '/account');
  await page.evaluate(() => fetch('/logout', { method: 'POST' }));
}

/** Save a full-page screenshot when E2E_SHOTS=1 (for visual review). */
export async function shot(page, name) {
  if (!process.env.E2E_SHOTS) return;
  const dir = path.join(HERE, 'artifacts', 'shots');
  fs.mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: path.join(dir, name + '.png'), fullPage: false });
}
