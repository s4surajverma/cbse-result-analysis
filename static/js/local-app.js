/*
 * KVS Result Analyser — local page runtime.
 *
 * • Renders single-year analysis pages from data stored in this browser.
 * • Routes the application's former server APIs (/api/analysis/…, uploads,
 *   exports) to the on-device engine. These requests NEVER reach the network.
 * • Keeps the sidebar badges and school chip in sync with local data.
 */
(function () {
    'use strict';
    var cfg = window.KVS_CONFIG || {};
    var scope = cfg.scope || 'guest';
    var origFetch = window.fetch.bind(window);

    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }

    function b64ToBytes(b64) {
        var bin = atob(b64), out = new Uint8Array(bin.length);
        for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
        return out;
    }

    function saveBlob(blob, filename) {
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = filename || 'download';
        document.body.appendChild(a);
        a.click();
        setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
    }

    // ------------------------------------------------------------ chrome
    function updateChrome(ws) {
        var data = (ws && ws.data) || {};
        document.querySelectorAll('[data-local-count]').forEach(function (el) {
            var n = (data[el.getAttribute('data-local-count')] || []).length;
            el.textContent = n;
            el.hidden = !n;
        });
        var meta = data.meta || {};
        var chip = document.querySelector('[data-local-school]');
        if (chip && meta.school_name && (data.CLASS_X || data.CLASS_XII)) {
            var label = meta.school_name + (meta.exam_year ? ' · ' + meta.exam_year : '');
            chip.querySelector('span').textContent = label;
            chip.title = label + ' (stored on this device)';
            chip.hidden = false;
        }
        var sub = document.querySelector('[data-local-brand-sub]');
        if (sub && cfg.role === 'GUEST' && meta.school_name && (data.CLASS_X || data.CLASS_XII)) {
            sub.textContent = meta.school_name + (meta.exam_year ? ' · ' + meta.exam_year : '');
        }
    }

    // ----------------------------------------------- injected page scripts
    function withDomReadyShim(fn) {
        var origDoc = document.addEventListener, origWin = window.addEventListener, queue = [];
        document.addEventListener = function (type, l, o) {
            if (type === 'DOMContentLoaded') { queue.push(l); return; }
            return origDoc.call(this, type, l, o);
        };
        window.addEventListener = function (type, l, o) {
            if (type === 'load' || type === 'DOMContentLoaded') { queue.push(l); return; }
            return origWin.call(this, type, l, o);
        };
        try { fn(); } finally { document.addEventListener = origDoc; window.addEventListener = origWin; }
        queue.forEach(function (l) {
            try {
                var ev = new Event('DOMContentLoaded');
                if (typeof l === 'function') l.call(document, ev); else if (l && l.handleEvent) l.handleEvent(ev);
            } catch (e) { console.error('Page script error:', e && e.message); }
        });
    }

    function runScripts(root) {
        Array.prototype.slice.call(root.querySelectorAll('script')).forEach(function (old) {
            var s = document.createElement('script');
            Array.prototype.forEach.call(old.attributes, function (a) { s.setAttribute(a.name, a.value); });
            s.text = old.textContent;
            old.parentNode.replaceChild(s, old);
        });
    }

    function stripTags(h) { var d = document.createElement('div'); d.innerHTML = h || ''; return (d.textContent || '').trim(); }

    function inject(result) {
        var title = stripTags(result.title);
        if (title) {
            document.title = title + ' — KVS CBSE Result Analyser';
            var tb = document.getElementById('topbarTitle');
            if (tb) tb.textContent = title;
        }
        if (result.extra_head) {
            var t = document.createElement('template');
            t.innerHTML = result.extra_head;
            var holderHead = document.createElement('div');
            Array.prototype.slice.call(t.content.childNodes).forEach(function (n) { document.head.appendChild(n); });
            holderHead = null;
        }
        var main = document.getElementById('appContent');
        main.innerHTML = result.content;
        var holder = document.createElement('div');
        holder.id = 'localPageScripts';
        holder.innerHTML = result.extra_scripts || '';
        document.body.appendChild(holder);
        withDomReadyShim(function () {
            runScripts(main);
            runScripts(holder);
        });
        document.dispatchEvent(new CustomEvent('kvs:page-rendered'));
    }

    function showCorrupt(reason) {
        var main = document.getElementById('appContent');
        main.innerHTML =
            '<div class="glass-card-static empty-state fade-in-up">' +
            '<div class="empty-icon"><i class="bi bi-database-x"></i></div>' +
            '<h3>Locally stored analysis data is damaged</h3>' +
            '<p>The single-year analysis data saved in this browser could not be read (' + esc(reason) + '). ' +
            'It is excluded so that no incorrect results are shown. Delete it and upload the result file again.</p>' +
            '<p class="small text-muted">Results Library and Regional datasets are stored separately and are not affected.</p>' +
            '<button class="btn btn-danger-custom mt-2" id="localResetBtn"><i class="bi bi-trash me-1"></i>Delete damaged data</button></div>';
        document.getElementById('localResetBtn').addEventListener('click', function () {
            if (!confirm('Delete the damaged single-year analysis data from this browser?')) return;
            window.KVSStore.clearWorkspace(scope).then(function () { location.href = '/upload'; },
                function (e) { alert(e.message); });
        });
    }

    function showFatal(err, retry) {
        var main = document.getElementById('appContent');
        if (!main) return;
        main.innerHTML =
            '<div class="glass-card-static empty-state fade-in-up">' +
            '<div class="empty-icon"><i class="bi bi-exclamation-octagon"></i></div>' +
            '<h3>Could not prepare the analysis</h3>' +
            '<p>' + esc(err && err.message || err) + '</p>' +
            '<p class="small text-muted">Analysis runs inside your browser. The first visit downloads the analysis engine ' +
            '(about 15&nbsp;MB, cached afterwards); this needs internet access to cdn.jsdelivr.net. ' +
            'Your result data is never uploaded.</p>' +
            '<button class="btn btn-primary-custom mt-2" id="localRetryBtn"><i class="bi bi-arrow-clockwise me-1"></i>Try again</button></div>';
        var b = document.getElementById('localRetryBtn');
        if (b) b.addEventListener('click', retry || function () { location.reload(); });
    }

    function setStage(text) {
        var el = document.getElementById('localLoaderStage');
        if (el) el.textContent = text;
    }

    function queryObject() {
        var q = {};
        new URLSearchParams(location.search).forEach(function (v, k) { q[k] = v; });
        return q;
    }

    /* After a fresh render, the running engine pre-renders the other pages for
       the current data into the on-device cache so later navigation is instant. */
    var SUBPAGES = ['', '/subjects', '/students', '/failures', '/toppers/subjects', '/toppers/ninety', '/toppers/a1',
        '/teachers', '/sections', '/shifts'];
    function prerender(ws) {
        var routes = ['/', '/upload', '/export', '/advanced-analysis'];
        ['CLASS_X', 'CLASS_XII'].forEach(function (c) {
            if (!(ws.data && ws.data[c])) return;
            SUBPAGES.concat(c === 'CLASS_XII' ? ['/streams'] : []).forEach(function (s) { routes.push('/analysis/' + c + s); });
        });
        var i = 0;
        function next() {
            if (i >= routes.length) return;
            var p = routes[i++];
            var key = [scope, cfg.engineVersion, ws.version, p].join('|');
            window.KVSStore.getCached(key).then(function (hit) {
                if (hit) return null;
                return window.KVSEngine.call('render_page', { path: p, query: {}, workspace: ws.data }).then(function (result) {
                    return window.KVSStore.putCached({ key: key, scope: scope, engine: cfg.engineVersion, wsv: ws.version,
                        ts: Date.now() - i, result: result });
                });
            }).catch(function () {}).then(function () { setTimeout(next, 30); });
        }
        next();
    }

    function renderLocalPage() {
        var path = location.pathname.replace(/\/+$/, '') || '/';
        var freshWs = null;
        var off = window.KVSEngine.onProgress(setStage);
        var curWs = null;
        return window.KVSStore.getWorkspace(scope).then(function (ws) {
            curWs = ws;
            updateChrome(ws);
            if (ws.corrupt) {
                var e = new Error(ws.corrupt);
                e.corrupt = true;
                throw e;
            }
            var key = [scope, cfg.engineVersion, ws.version, path + location.search].join('|');
            return window.KVSStore.getCached(key).then(function (hit) {
                if (hit && hit.result) return hit.result;
                setStage('Analysing on your device…');
                freshWs = ws;
                return window.KVSEngine.call('render_page', { path: path, query: queryObject(), workspace: ws.data })
                    .then(function (result) {
                        window.KVSStore.putCached({ key: key, scope: scope, engine: cfg.engineVersion, wsv: ws.version,
                            ts: Date.now(), result: result });
                        return result;
                    });
            });
        }).then(function (result) {
            off();
            inject(result);
            misreadNotice(curWs);
            if (freshWs) setTimeout(function () { prerender(freshWs); }, 300);
            if (/^\/(analysis\/CLASS_XII?\/(subjects|teachers)|advanced-analysis|export|upload)$/.test(path)) {
                (window.requestIdleCallback || setTimeout)(function () { window.KVSEngine.warm(); });
            }
        }).catch(function (err) {
            off();
            if (err && err.corrupt) showCorrupt(err.message);
            else showFatal(err, function () { location.reload(); });
        });
    }

    /* Data read with the wrong layout by an earlier version: ask for the class file again (nothing is deleted). */
    function misreadNotice(ws) {
        var d = (ws && ws.data) || {};
        var bad = ['CLASS_X', 'CLASS_XII'].filter(function (c) { return window.KVSStore.misreadStudents(d[c]); });
        var main = document.getElementById('appContent');
        if (!bad.length || !main) return;
        var names = bad.map(function (c) { return c === 'CLASS_X' ? 'Class X' : 'Class XII'; }).join(' and ');
        main.insertAdjacentHTML('afterbegin', '<div class="alert-custom alert-error mb-3" role="alert"><i class="bi bi-exclamation-triangle me-2"></i>' +
            'The ' + esc(names) + ' result on this device was read incorrectly by an earlier version of the analyser, so P.I. and grades are wrong. ' +
            '<a href="/upload">Upload the ' + esc(names) + ' result file again</a> — your student master and teacher mapping are kept.</div>');
    }

    // ------------------------------------------------ local API routing
    var LOCAL_API = [
        ['GET', /^\/api\/analysis\/(CLASS_X|CLASS_XII)(\/.*)?$/],
        ['GET', /^\/api\/export\/(CLASS_X|CLASS_XII)$/],
        ['GET', /^\/api\/export_combined$/],
        ['GET', /^\/api\/advanced-analysis\/(students\/template|mapping\/template\/(CLASS_X|CLASS_XII))$/],
        ['POST', /^\/api\/(upload\/result|report-settings)$/],
        ['POST', /^\/api\/delete\/results\/[^/]+$/],
        ['POST', /^\/api\/advanced-analysis\/(students|mapping)\/(upload|edit|delete)$/]
    ];

    function matchLocal(method, url) {
        if (url.origin !== location.origin) return false;
        return LOCAL_API.some(function (r) { return r[0] === method && r[1].test(url.pathname); });
    }

    function jsonResponse(obj, status) {
        return new Response(JSON.stringify(obj), { status: status || 200, headers: { 'Content-Type': 'application/json' } });
    }

    function formToArgs(body) {
        var form = {}, files = null;
        if (!(body instanceof FormData)) return Promise.resolve({ form: form, files: files });
        var jobs = [];
        body.forEach(function (v, k) {
            if (v instanceof Blob) {
                if (v.size > 15 * 1024 * 1024) throw new Error('File is too large.');
                form.filename = v.name || '';
                jobs.push(v.arrayBuffer().then(function (buf) { files = files || {}; files[k] = buf; }));
            } else {
                form[k] = v;
            }
        });
        return Promise.all(jobs).then(function () { return { form: form, files: files }; });
    }

    /* Deletions are simple and need no engine start-up; responses mirror core/local_engine.py. */
    function localDelete(path) {
        return window.KVSStore.getWorkspace(scope).then(function (ws) {
            var data = Object.assign({}, ws.corrupt ? {} : ws.data), body;
            var m = /^\/api\/delete\/results\/([^/]+)$/.exec(path);
            if (m) {
                if (m[1] in data) {
                    delete data[m[1]];
                    if (!('CLASS_X' in data) && !('CLASS_XII' in data)) delete data.meta;
                }
                body = { success: true };
            } else if (/students\/delete$/.test(path)) {
                body = { success: true, message: 'Deleted ' + Object.keys(data.students || {}).length + ' student records.' };
                if ('students' in data) data.students = {};
            } else {
                body = { success: true, message: 'Deleted ' + (data.mappings || []).length + ' mapping(s) and ' +
                    Object.keys(data.teachers || {}).length + ' teacher(s).' };
                data.mappings = []; data.teachers = {};
            }
            return window.KVSStore.saveWorkspace(scope, data).then(function () { return jsonResponse(body, 200); });
        }).catch(function (err) { return jsonResponse({ error: err.message || 'Could not update local storage.' }, 507); });
    }

    /* query: values from the address of a download, e.g. ?sheets=teachers; they reach the engine as form fields */
    function localApi(method, path, body, query) {
        if (cfg.role === 'RO') return Promise.resolve(jsonResponse({ error: 'Not available to Regional Office accounts.' }, 403));
        if (method === 'POST' && /^\/api\/(delete\/results\/[^/]+|advanced-analysis\/(students|mapping)\/delete)$/.test(path)) {
            return localDelete(path);
        }
        var wsP = window.KVSStore.getWorkspace(scope);
        return Promise.all([wsP, formToArgs(body)]).then(function (r) {
            var ws = r[0], fa = r[1];
            if (query) query.forEach(function (v, k) { fa.form[k] = v; });
            if (ws.corrupt && method === 'GET') return jsonResponse({ error: 'Locally stored data is damaged: ' + ws.corrupt }, 500);
            var data = ws.corrupt ? {} : ws.data;
            return window.KVSEngine.call('api', { method: method, path: path, workspace: data, form: fa.form }, fa.files)
                .then(function (res) {
                    if (res.file_b64) {
                        var blob = new Blob([b64ToBytes(res.file_b64)], { type: fileType(res.filename) });
                        return new Response(blob, { status: 200, headers: {
                            'Content-Type': blob.type, 'Content-Disposition': 'attachment; filename="' + res.filename + '"' } });
                    }
                    if (!res.workspace) return jsonResponse(res.json, res.status);
                    return window.KVSStore.saveWorkspace(scope, res.workspace).then(function () {
                        if (path === '/api/upload/result' && res.status === 200 && res.json && res.json.metadata) {
                            logUsage(res.json.metadata, res.json.class_level);
                        }
                        if (scope !== 'guest') window.KVSStore.persist();
                        return jsonResponse(res.json, res.status);
                    }, function (err) {
                        return jsonResponse({ error: err.message || 'Could not save to local storage.' }, 507);
                    });
                });
        }).catch(function (err) {
            return jsonResponse({ error: (err && err.message) || 'Local processing failed.' }, 500);
        });
    }

    /* Usage statistics: institution-level metadata only (no student data). */
    function logUsage(meta, cls) {
        try {
            origFetch('/api/usage/upload-log', {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin',
                body: JSON.stringify({ school_name: meta.school_name || 'Unknown', exam_year: meta.exam_year || 'Unknown', class_level: cls })
            }).catch(function () {});
        } catch (e) { /* ignore */ }
    }

    window.fetch = function (input, init) {
        try {
            var method = ((init && init.method) || (input && input.method) || 'GET').toUpperCase();
            var url = new URL(typeof input === 'string' ? input : (input && input.url) || String(input), location.href);
            if (matchLocal(method, url)) {
                return localApi(method, url.pathname, init && init.body, url.searchParams);
            }
        } catch (e) { /* fall through */ }
        return origFetch(input, init);
    };

    function fileType(name) {
        return /\.zip$/i.test(name) ? 'application/zip' : /\.pdf$/i.test(name) ? 'application/pdf' : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
    }

    /* While a file is being made: its button shows a spinner instead of the icon, the buttons beside it wait. */
    function whileBusy(btn, buttons, work) {
        var icon = btn.querySelector('i'), wait = document.createElement('span');
        wait.className = 'spinner-border spinner-border-sm me-1';
        wait.setAttribute('role', 'status');
        wait.setAttribute('aria-label', 'Preparing');
        if (icon) icon.replaceWith(wait); else btn.prepend(wait);
        buttons.forEach(function (b) { b.disabled = true; });
        function done() {
            if (icon) wait.replaceWith(icon); else wait.remove();
            buttons.forEach(function (b) { b.disabled = false; });
        }
        return work().then(function (res) { done(); return res; }, function (e) { done(); throw e; });
    }

    function download(url) {
        return window.fetch(url).then(function (resp) {
            if (!resp.ok) {
                return resp.json().catch(function () { return {}; }).then(function (j) {
                    alert(j.error || ('Download failed (' + resp.status + ')'));
                });
            }
            var cd = resp.headers.get('Content-Disposition') || '';
            var m = /filename="?([^";]+)"?/.exec(cd);
            return resp.blob().then(function (b) { saveBlob(b, m ? m[1] : 'download.xlsx'); });
        });
    }

    /* Save a file produced by the on-device engine (base64): Excel, PDF or a .zip of them. */
    function saveB64(b64, filename) {
        saveBlob(new Blob([b64ToBytes(b64)], { type: fileType(filename) }), filename);
    }

    window.KVSLocal = {
        scope: scope, esc: esc, saveBlob: saveBlob, saveB64: saveB64, whileBusy: whileBusy, download: download, updateChrome: updateChrome,
        inject: inject, runScripts: runScripts, withDomReadyShim: withDomReadyShim
    };

    // ------------------------------------------------------------- start
    var root = document.getElementById('localPageRoot');
    if (root) {
        renderLocalPage();
    } else if (cfg.role !== 'RO' && window.KVSStore) {
        window.KVSStore.getWorkspace(scope).then(updateChrome).catch(function () {});
    }
})();
