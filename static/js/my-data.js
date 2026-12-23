/*
 * KVS Result Analyser — backup, restore and removal of the data kept in this browser.
 *
 * Works on everything stored for the current user: single-year results, the student
 * master (sections, shifts, streams), teacher mapping, report settings, the Results
 * Library of a KV and the regional datasets of a Regional Office. Loaded on every page
 * so that "Remove my data" is always one click away. No network requests.
 */
(function () {
    'use strict';
    var cfg = window.KVS_CONFIG || {}, S = window.KVSStore, L = window.KVSLocal;
    var scope = cfg.scope || 'guest', role = cfg.role || 'GUEST';
    var KIND = role === 'KV' ? 'kv' : role === 'RO' ? 'ro' : 'guest';
    var MAX_YEARS = 5;
    var CLASS = { CLASS_X: 'Class X', CLASS_XII: 'Class XII' };
    var esc = L.esc;

    function plural(n, one, many) { return n + ' ' + (n === 1 ? one : (many || one + 's')); }
    function size(o) { return o ? (Array.isArray(o) ? o.length : Object.keys(o).length) : 0; }

    /* Plain-language list of what a set of data contains: [{icon, title, detail}] */
    function describe(d) {
        var out = [], ws = d.workspace || {};
        var years = ((ws.meta || {}).exam_year ? ' ' + ws.meta.exam_year : '');
        var classes = ['CLASS_X', 'CLASS_XII'].filter(function (c) { return size(ws[c]); });
        if (classes.length) {
            out.push({ icon: 'bi-file-earmark-text', title: 'Single-year result' + years, detail: classes.map(function (c) {
                return CLASS[c] + ' (' + plural(ws[c].length, 'student') + ')'; }).join(', ') +
                ((ws.meta || {}).school_name ? ' of ' + ws.meta.school_name : '') });
        }
        if (size(ws.students)) out.push({ icon: 'bi-people', title: 'Sections, shifts and streams', detail: plural(size(ws.students), 'student') });
        if (size(ws.mappings)) out.push({ icon: 'bi-person-workspace', title: 'Teacher mapping',
            detail: plural(size(ws.teachers), 'teacher') + ', ' + plural(size(ws.mappings), 'section and subject entry', 'section and subject entries') });
        if (ws.report_settings) out.push({ icon: 'bi-printer', title: 'Report settings', detail: 'address and signatories' });
        var recs = d.records || [];
        if (recs.length) {
            var ys = {};
            recs.forEach(function (r) { ys[r.exam_year] = 1; });
            ys = Object.keys(ys).sort();
            out.push({ icon: KIND === 'ro' ? 'bi-hdd-stack' : 'bi-archive', title: KIND === 'ro' ? 'Regional data' : 'Results Library',
                detail: plural(recs.length, 'dataset') + ', ' + (ys.length > 1 ? ys[0] + ' to ' + ys[ys.length - 1] : ys[0]) });
        }
        if (size(d.settings)) out.push({ icon: 'bi-sliders', title: 'Other settings', detail: KIND === 'ro' ? 'KV names, shift choices and letterhead' : 'saved choices' });
        if (d.damaged) out.push({ icon: 'bi-database-x', title: 'Damaged records', detail: plural(d.damaged, 'record') + ' that cannot be read or backed up' });
        return out;
    }

    function current() { return S.readAll(scope, KIND); }

    // -------------------------------------------------------------- backup
    /* Resolves to the list of what was saved, or null when there is nothing. */
    function backup() {
        return S.makeBackup(scope, KIND).then(function (b) {
            var what = describe(b);
            if (!what.length) return null;
            if (cfg.kv) b.kv_id = cfg.kv.id;
            var name = (cfg.kv && cfg.kv.kv_code) || (cfg.region && cfg.region.code) || 'results';
            L.saveBlob(new Blob([JSON.stringify(b)], { type: 'application/json' }),
                'kvs-full-backup-' + String(name).replace(/[^A-Za-z0-9-]+/g, '-') + '-' + new Date().toISOString().slice(0, 10) + '.json');
            return S.setSetting(scope + '|last_backup', new Date().toISOString()).then(function () { return what; }, function () { return what; });
        });
    }

    // ------------------------------------------------------------- restore
    function lines(what) { return what.map(function (w) { return '• ' + w.title + ': ' + w.detail; }).join('\n'); }

    /* Resolves to a message, or null when the user cancelled. Nothing is written before the user agrees. */
    function restore(file) {
        return Promise.all([file.text(), current()]).then(function (r) {
            var obj, now = r[1];
            try { obj = JSON.parse(r[0]); } catch (x) { throw new Error('The backup file is not valid JSON.'); }
            var b = S.readBackup(scope, KIND, obj);
            if (b.errors.length) throw new Error(b.errors.slice(0, 5).join(' '));
            if (KIND === 'kv' && cfg.kv && ((obj.kv_id != null && obj.kv_id !== cfg.kv.id) ||
                b.records.some(function (x) { return x.kv.id !== cfg.kv.id; }))) {
                throw new Error('This backup belongs to a different Vidyalaya and cannot be restored into this account.');
            }
            if (KIND === 'ro') {
                b.records = b.records.filter(function (x) {
                    var code = String(x.school_code || (x.kv && x.kv.school_code) || '').trim();
                    return /^\d{3,10}$/.test(code);
                });
            }
            var ids = {}, years = {}, overlap = 0;
            now.records.forEach(function (x) { ids[x.id] = 1; years[x.exam_year] = 1; });
            b.records.forEach(function (x) { if (ids[x.id]) overlap++; years[x.exam_year] = 1; });
            if (KIND === 'kv' && Object.keys(years).length > MAX_YEARS) {
                throw new Error('Restoring would exceed five academic years. Delete some years first.');
            }
            var what = describe(b);
            if (!what.length) throw new Error('The backup contains nothing that can be restored into this account.');
            var replaces = [];
            if (b.workspace && describe({ workspace: now.workspace }).length) replaces.push('the single-year result, sections and teacher mapping now in this browser');
            if (overlap) replaces.push(plural(overlap, 'stored dataset'));
            var date = String(b.created_at || '').slice(0, 10);
            if (!confirm('Restore this backup' + (date ? ' of ' + date : '') + '?\n\n' + lines(what) +
                (replaces.length ? '\n\nThis replaces ' + replaces.join(' and ') + '.' : '') +
                (b.notes.length ? '\n\n' + b.notes.join('\n') : ''))) return null;
            return S.restoreAll(scope, KIND, b).then(function () {
                return 'Restored: ' + what.map(function (w) { return w.title.toLowerCase() + ' (' + w.detail + ')'; }).join('; ') + '.';
            });
        });
    }

    // -------------------------------------------------------------- remove
    function removeAll() { return S.removeAll(scope); }

    function dialog() {
        var m = document.getElementById('removeDataModal');
        if (m) return m;
        m = document.createElement('div');
        m.className = 'modal fade';
        m.id = 'removeDataModal';
        m.tabIndex = -1;
        m.setAttribute('aria-labelledby', 'removeDataTitle');
        m.innerHTML = '<div class="modal-dialog modal-dialog-centered"><div class="modal-content">' +
            '<div class="modal-header"><h2 class="modal-title fs-5" id="removeDataTitle">Remove my data from this device</h2>' +
            '<button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button></div>' +
            '<div class="modal-body" id="removeDataBody"></div>' +
            '<div class="modal-footer"><button type="button" class="btn btn-outline-custom btn-sm" id="removeDataBackup"><i class="bi bi-download me-1"></i>Download a backup first</button>' +
            '<button type="button" class="btn btn-danger btn-sm" id="removeDataConfirm"><i class="bi bi-trash3 me-1"></i>Remove everything</button></div></div></div>';
        document.body.appendChild(m);
        m.querySelector('#removeDataBackup').addEventListener('click', function () {
            backup().then(function (what) { note(what ? 'Backup downloaded. It contains results: keep it secure.' : 'There is nothing to back up.'); },
                function (e) { note(e.message, true); });
        });
        m.querySelector('#removeDataConfirm').addEventListener('click', function () {
            var b = this;
            b.disabled = true;
            removeAll().then(function () { location.href = '/my-data?removed=1'; },
                function (e) { b.disabled = false; note(e.message, true); });
        });
        function note(t, bad) {
            var el = m.querySelector('#removeDataNote');
            el.textContent = t;
            el.className = 'small mt-3 mb-0 ' + (bad ? 'text-danger' : 'text-success');
        }
        return m;
    }

    function askRemove() {
        return current().then(function (d) {
            var what = describe(d), m = dialog();
            m.querySelector('#removeDataBody').innerHTML = (what.length ?
                '<p>This deletes everything below from this browser. It cannot be undone.</p><ul class="list-unstyled mb-3" id="removeDataList">' +
                what.map(function (w) { return '<li class="mb-2"><i class="bi ' + w.icon + ' me-2 text-muted"></i><strong>' + esc(w.title) + '</strong><span class="d-block small text-muted ms-4">' + esc(w.detail) + '</span></li>'; }).join('') + '</ul>' :
                '<p>There is no result data of yours in this browser.</p>') +
                '<p class="small text-muted mb-0">Files already downloaded, such as Excel reports, stay in the Downloads folder. Delete them there if this is a shared computer.' +
                (role === 'GUEST' ? '' : ' Your account is not affected. Data of other accounts in this browser is kept.') + '</p><p id="removeDataNote" class="small mb-0"></p>';
            m.querySelector('#removeDataConfirm').disabled = !what.length;
            m.querySelector('#removeDataBackup').hidden = !what.length;
            bootstrap.Modal.getOrCreateInstance(m).show();
        }).catch(function (e) { alert(e.message); });
    }

    document.addEventListener('click', function (e) {
        var b = e.target.closest && e.target.closest('[data-remove-my-data]');
        if (b) { e.preventDefault(); document.body.classList.remove('sidebar-open'); askRemove(); }
    });

    /* Show "Remove my data" in the menu only while there is something to remove. */
    function updateButtons() {
        return current().then(function (d) {
            var any = describe(d).length > 0;
            document.querySelectorAll('[data-remove-my-data][data-when-stored]').forEach(function (el) { el.hidden = !any; });
        }).catch(function () {});
    }
    document.addEventListener('kvs:page-rendered', updateButtons);
    updateButtons();

    window.KVSData = { kind: KIND, current: current, describe: describe, backup: backup, restore: restore,
        askRemove: askRemove, updateButtons: updateButtons };
})();
