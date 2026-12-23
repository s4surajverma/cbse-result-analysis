/*
 * KVS Result Analyser — Excel and PDF of this page on every class page, and the downloads of the Export page.
 * The files are written by the on-device engine (core/excel_export.py, core/school_pdf.py).
 */
(function () {
    'use strict';
    var L = window.KVSLocal;
    var PAGES = { '': ['summary', 'KV Summary'], '/subjects': ['subjects', 'Subject Analysis'], '/streams': ['streams', 'Stream Analysis'],
        '/students': ['students', 'Student List'], '/toppers/subjects': ['toppers', 'Toppers'], '/toppers/ninety': ['ninety', '90%+ Achievers'],
        '/toppers/a1': ['a1', 'A1 Students'], '/failures': ['failures', 'Failure Analysis'], '/teachers': ['teachers', 'Teacher Analysis'],
        '/sections': ['sections', 'Section Analysis'], '/shifts': ['shifts', 'Shift Analysis'] };
    var KEY = 'kvs-export-sheets';

    function all(sel, box) { return Array.prototype.slice.call((box || document).querySelectorAll(sel)); }

    /* The file is made while its button shows a spinner */
    function run(btn, buttons, url, fmt, sheets) {
        var query = (sheets ? ['sheets=' + sheets] : []).concat(fmt === 'pdf' ? ['format=pdf'] : []).join('&');
        return L.whileBusy(btn, buttons, function () { return L.download(url + (query ? '?' + query : '')); }).catch(function (e) { alert(e.message); });
    }

    function pageButtons() {
        var m = /^\/analysis\/(CLASS_X|CLASS_XII)(\/.*)?$/.exec(location.pathname.replace(/\/+$/, '')), page = m && PAGES[m[2] || ''];
        var hero = document.querySelector('#appContent .page-hero');
        if (!page || !hero || document.getElementById('pageExport')) return;
        window.KVSStore.getWorkspace(L.scope).then(function (ws) {
            if (ws.corrupt || !((ws.data || {})[m[1]] || []).length || document.getElementById('pageExport')) return;
            var box = hero.querySelector('.page-hero-actions'), name = L.esc(page[1]);
            if (!box) { box = document.createElement('div'); box.className = 'page-hero-actions'; hero.appendChild(box); }
            box.insertAdjacentHTML('beforeend', '<div class="btn-group btn-group-sm" id="pageExport" role="group" aria-label="Download ' + name + '">' +
                '<button type="button" class="btn btn-primary-custom btn-sm" id="pageExportBtn" data-fmt="xlsx" data-sheets="' + page[0] + '" title="Excel file of this page, ready to print"><i class="bi bi-file-earmark-excel me-1"></i>Excel</button>' +
                '<button type="button" class="btn btn-primary-custom btn-sm" id="pagePdfBtn" data-fmt="pdf" data-sheets="' + page[0] + '" title="PDF file of this page"><i class="bi bi-file-earmark-pdf me-1"></i>PDF</button>' +
                '<button type="button" class="btn btn-primary-custom btn-sm dropdown-toggle dropdown-toggle-split" data-bs-toggle="dropdown" aria-expanded="false" aria-label="More downloads"></button>' +
                '<ul class="dropdown-menu dropdown-menu-end"><li><button type="button" class="dropdown-item" data-fmt="xlsx" data-full><i class="bi bi-file-earmark-excel me-2"></i>Full report in Excel</button></li>' +
                '<li><button type="button" class="dropdown-item" data-fmt="pdf" data-full><i class="bi bi-file-earmark-pdf me-2"></i>Full report in PDF</button></li>' +
                '<li><a class="dropdown-item" href="/export#sheets"><i class="bi bi-ui-checks me-2"></i>Choose parts…</a></li></ul></div>');
            var group = document.getElementById('pageExport'), buttons = all('button', group);
            all('[data-fmt]', group).forEach(function (b) {
                var fmt = b.getAttribute('data-fmt'), main = document.getElementById(fmt === 'pdf' ? 'pagePdfBtn' : 'pageExportBtn');
                b.addEventListener('click', function () { run(main, buttons, '/api/export/' + m[1], fmt, b.getAttribute('data-sheets')); });
            });
        }).catch(function () {});
    }

    function exportPage() {
        all('[data-export]').forEach(function (b) {
            b.addEventListener('click', function () { run(b, all('button', b.parentNode), b.getAttribute('data-export'), b.getAttribute('data-fmt')); });
        });
        var settings = document.querySelector('#printSettings form');
        if (!settings) return;
        function hindi() { document.getElementById('psNote').hidden = !/[\u0900-\u097F]/.test(all('input', settings).map(function (i) { return i.value; }).join('')); }
        settings.addEventListener('input', hindi);
        hindi();
    }

    function sheetChoice() {
        var form = document.getElementById('sheetForm');
        if (!form) return;
        var boxes = all('[name="sheet"]', form), files = all('[type="submit"]', form), every = document.getElementById('sheetAll');
        var saved = null;
        try { saved = JSON.parse(localStorage.getItem(KEY)); } catch (e) {}
        if (Array.isArray(saved) && saved.length) boxes.forEach(function (b) { b.checked = saved.indexOf(b.value) >= 0; });
        function picked() { return boxes.filter(function (b) { return b.checked; }).map(function (b) { return b.value; }); }
        function refresh() {
            var n = picked().length;
            files.forEach(function (b) { b.disabled = !n || !form.querySelector('[name="target"]:checked'); });
            document.getElementById('sheetCount').textContent = !n ? 'Choose at least one part.' : n === boxes.length ? 'All parts' : n + ' of ' + boxes.length + ' parts';
            every.checked = n === boxes.length;
            every.indeterminate = n > 0 && n < boxes.length;
        }
        every.addEventListener('change', function () { boxes.forEach(function (b) { b.checked = every.checked; }); refresh(); });
        form.addEventListener('change', refresh);
        form.addEventListener('submit', function (e) {
            e.preventDefault();
            var list = picked(), btn = e.submitter || files[0];
            try { localStorage.setItem(KEY, JSON.stringify(list)); } catch (x) {}
            run(btn, files, form.querySelector('[name="target"]:checked').value, btn.getAttribute('data-fmt'), list.length === boxes.length ? '' : list.join(',')).then(refresh);
        });
        refresh();
        if (location.hash === '#sheets') form.closest('section').scrollIntoView({ block: 'start' });
    }

    document.addEventListener('kvs:page-rendered', function () { pageButtons(); exportPage(); sheetChoice(); });
})();
