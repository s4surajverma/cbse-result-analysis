// Run all browser end-to-end tests sequentially against a running server (E2E_BASE, default http://127.0.0.1:8765).
// Start the server with: REGISTRATION_RATE_LIMIT=1000 SUPERADMIN_PASSWORD=Admin@12345 uvicorn main:app --port 8765
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
spawnSync('python', [path.join(here, 'make_fixtures.py')], { stdio: 'inherit' });
const suites = ['guest.mjs', 'kv.mjs', 'ro.mjs', 'reports.mjs', 'storage.mjs', 'setup.mjs', 'account.mjs'];
const results = [];
for (const s of suites) {
  const t = Date.now();
  const r = spawnSync(process.execPath, [path.join(here, s)], { stdio: 'inherit', env: process.env });
  results.push({ suite: s, ok: r.status === 0, seconds: Math.round((Date.now() - t) / 1000) });
}
console.log('\n==== E2E summary ====');
results.forEach((r) => console.log(`${r.ok ? 'PASS' : 'FAIL'}  ${r.suite}  (${r.seconds}s)`));
process.exitCode = results.every((r) => r.ok) ? 0 : 1;
