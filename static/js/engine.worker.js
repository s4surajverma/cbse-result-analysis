/*
 * KVS Result Analyser — on-device analysis engine (Web Worker).
 *
 * Runs the application's own Python analysis code (parser, PI calculation,
 * aggregation, Excel export, page templates) inside Pyodide, off the main
 * thread so the page stays responsive.
 *
 * PRIVACY: this worker receives result data from the page and returns HTML,
 * JSON or file bytes to the page. It never sends result data anywhere. Its
 * only network requests download program files: the Pyodide runtime and
 * packages (CDN) and this application's Python modules/templates (same site).
 * The Content-Security-Policy on this script restricts it to those origins.
 */
'use strict';

var pyodide = null;
var bootPromise = null;
var cfg = null;
var loaded = {};
var dispatchFn = null;

function progress(stage) { self.postMessage({ type: 'progress', stage: stage }); }

function absUrl(u) { return new URL(u, self.location.origin).href; }

function mkdirs(path) {
    var parts = path.split('/').slice(1, -1), cur = '';
    parts.forEach(function (p) {
        cur += '/' + p;
        try { pyodide.FS.mkdir(cur); } catch (e) { /* exists */ }
    });
}

function boot(config) {
    if (bootPromise) return bootPromise;
    cfg = config;
    bootPromise = (async function () {
        if (typeof WebAssembly !== 'object') throw new Error('This browser does not support WebAssembly, which the on-device engine needs.');
        progress('Loading the analysis engine…');
        // The application's own modules are fetched while the runtime starts.
        var bundleP = fetch(cfg.bundleUrl, { credentials: 'same-origin' }).then(function (res) {
            if (!res.ok) throw new Error('Could not load the analysis modules (HTTP ' + res.status + ').');
            return res.json();
        });
        bundleP.catch(function () { /* reported when awaited below */ });
        importScripts(cfg.pyodideBase + 'pyodide.js');
        pyodide = await self.loadPyodide({ indexURL: cfg.pyodideBase, stdout: function () {}, stderr: function () {} });
        progress('Loading analysis modules…');
        var results = await Promise.all([pyodide.loadPackage(['jinja2', 'markupsafe'], { messageCallback: function () {} }), bundleP]);
        var bundle = results[1];
        Object.keys(bundle.files).forEach(function (rel) {
            var full = '/app/' + rel;
            mkdirs(full);
            pyodide.FS.writeFile(full, bundle.files[rel]);
        });
        pyodide.runPython([
            'import sys',
            "sys.path.insert(0, '/app')",
            'from core import worker_api as _kvs_api',
            "_kvs_api.init('/app/templates')",
        ].join('\n'));
        dispatchFn = pyodide.globals.get('_kvs_api').dispatch;
        progress('Ready');
        return { pyodide: pyodide.version, engine: bundle.version };
    })();
    bootPromise.catch(function () { bootPromise = null; });
    return bootPromise;
}

async function ensurePackages(names) {
    var need = names.filter(function (n) { return !loaded[n]; });
    if (!need.length) return;
    var urls = [];
    if (need.indexOf('pandas') >= 0) { progress('Loading spreadsheet tools (first time only)…'); urls.push('pandas'); }
    if (need.indexOf('openpyxl') >= 0) {
        urls.push(absUrl(cfg.wheelsBase + 'et_xmlfile-2.0.0-py3-none-any.whl'));
        urls.push(absUrl(cfg.wheelsBase + 'openpyxl-3.1.5-py2.py3-none-any.whl'));
    }
    await pyodide.loadPackage(urls, { messageCallback: function () {} });
    need.forEach(function (n) { loaded[n] = true; });
}

function packagesFor(cmd, args) {
    if (cmd === 'ro_analysis_export' && args.format === 'pdf') return [];
    if (/_export$/.test(cmd) || cmd === 'ro_shift_templates' || cmd === 'ro_read_shift_map') return ['openpyxl'];
    if (cmd !== 'api') return [];
    var p = args.path || '';
    if (/^\/api\/export/.test(p)) return ['openpyxl', 'pandas'];
    if (/^\/api\/advanced-analysis\/(students|mapping)\/(template|upload)/.test(p)) return ['openpyxl'];
    return [];
}

var fileSeq = 0;

/* Binary inputs are placed in the engine's in-memory file system (never on disk). */
function stageFiles(args) {
    var staged = [];
    if (args && args.__files) {
        Object.keys(args.__files).forEach(function (field) {
            var path = '/tmp/in_' + (++fileSeq);
            pyodide.FS.writeFile(path, new Uint8Array(args.__files[field]));
            args['__path_' + field] = path;
            staged.push(path);
        });
        delete args.__files;
    }
    return staged;
}

self.onmessage = async function (e) {
    var msg = e.data || {};
    var id = msg.id;
    try {
        var result;
        if (msg.cmd === 'init') {
            result = await boot(msg.args);
        } else {
            if (!bootPromise) throw new Error('Engine not initialised.');
            await bootPromise;
            await ensurePackages(packagesFor(msg.cmd, msg.args || {}));
            var args = msg.args || {};
            var staged = stageFiles(args);
            try {
                var out = dispatchFn(msg.cmd, JSON.stringify(args));
                result = JSON.parse(out);
            } finally {
                staged.forEach(function (p) { try { pyodide.FS.unlink(p); } catch (x) {} });
            }
        }
        self.postMessage({ id: id, ok: true, result: result });
    } catch (err) {
        var text = String((err && err.message) || err);
        // Python tracebacks: keep the final line (the actual error) for the user.
        var lines = text.trim().split('\n');
        self.postMessage({ id: id, ok: false, error: lines[lines.length - 1], detail: text });
    }
};
