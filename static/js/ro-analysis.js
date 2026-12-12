/*
 * Regional Analysis page — runs the regional analysis on this device from
 * locally stored KV aggregates. The server only supplies the list of KVs the
 * signed-in Regional Office is authorised for.
 */
(function () {
    'use strict';
    var cfg = window.KVS_CONFIG || {}, S = window.KVSStore, E = window.KVSEngine, esc = window.KVSLocal.esc;
    var institutions = [], regionInfo = null, records = [], ctx = null, damagedNote = '';
    var selected = new Set();

    function $(id) { return document.getElementById(id); }
    function ay(y) { y = +y; return (y - 1) + '-' + String(y).slice(-2); }
    function cls() { return document.querySelector('input[name="roClass"]:checked').value; }

    function loader(target, text) {
        $(target).innerHTML = '<div class="local-loader glass-card-static"><div class="spinner-border text-primary"></div><div><div class="ll-title">' +
            esc(text) + '</div><div class="ll-stage" data-stage>Preparing</div><div class="ll-note"><i class="bi bi-shield-lock"></i>Processed on this device.</div></div></div>';
    }

    function errorBox(target, msg) {
        $(target).innerHTML = '<div class="alert-custom alert-error"><i class="bi bi-exclamation-triangle me-2"></i>' + esc(msg) + '</div>';
    }

    /* Engine call that transparently resends data if the worker lost its cache. */
    function engineCall(cmd, extra) {
        var args = Object.assign({ cache_key: ctx.key }, extra);
        return E.call(cmd, args).catch(function (e) {
            if (/RO_CACHE_MISS/.test(e.message)) return E.call(cmd, Object.assign({}, ctx.payload, extra));
            throw e;
        });
    }

    // ------------------------------------------------------------ setup
    function init() {
        window.KVSRegion.load().then(function (d) {
            institutions = d.institutions;          // KVs identified from the stored result files
            regionInfo = d.region;
            records = d.records;
            if (d.corrupt.length) {
                damagedNote = '<div class="text-danger">' + d.corrupt.length + ' damaged dataset(s) excluded — see <a href="/ro/data">Regional Data</a>.</div>';
                $('roContext').innerHTML = damagedNote;
            }
            buildYearOptions();
        }).catch(function (e) { errorBox('roAnalysis', e.message); });
    }

    function buildYearOptions() {
        var years = {};
        records.forEach(function (r) { years[r.exam_year] = true; });
        var list = Object.keys(years).sort().reverse();
        var sel = $('roYear');
        if (!list.length) {
            sel.innerHTML = '<option value="">No data stored</option>';
            $('roAnalysis').innerHTML = '<div class="glass-card-static empty-state"><div class="empty-icon"><i class="bi bi-hdd-stack"></i></div>' +
                '<h3>No regional data on this device yet</h3><p>Upload the result files of the KVs in your region. They are processed on this device; ' +
                'KVs do not need to be registered.</p><a class="btn btn-primary-custom mt-2" href="/ro/data"><i class="bi bi-cloud-arrow-up me-1"></i>Go to Regional Data</a></div>';
            return;
        }
        var q = new URLSearchParams(location.search);
        sel.innerHTML = list.map(function (y) { return '<option value="' + esc(y) + '">' + esc(ay(y)) + ' (board exam ' + esc(y) + ')</option>'; }).join('');
        if (q.get('year') && years[q.get('year')]) sel.value = q.get('year');
        var want = q.get('class');
        if (want === 'CLASS_XII') $('roXII').checked = true;
        else if (!want) {
            var y = sel.value;
            var nx = records.filter(function (r) { return r.exam_year === y && r.class_level === 'CLASS_X'; }).length;
            var nxii = records.filter(function (r) { return r.exam_year === y && r.class_level === 'CLASS_XII'; }).length;
            if (!nx && nxii) $('roXII').checked = true;
        }
        updateClassLabels();
        run();
    }

    function updateClassLabels() {
        var y = $('roYear').value;
        ['CLASS_X', 'CLASS_XII'].forEach(function (c) {
            var n = records.filter(function (r) { return r.exam_year === y && r.class_level === c; }).length;
            $(c === 'CLASS_X' ? 'roXLabel' : 'roXIILabel').textContent = (c === 'CLASS_X' ? 'Class X' : 'Class XII') + ' · ' + n + ' KV' + (n === 1 ? '' : 's');
        });
    }

    /* Class-wise overview of the selected year: each class computed separately, never combined. */
    function yearOverview(year) {
        var box = $('roYearOverview');
        var ds = records.filter(function (r) { return r.exam_year === year; }).map(function (r) {
            return { kv: r.kv, class_level: r.class_level, exam_year: r.exam_year, profile: r.profile };
        });
        E.call('ro_year_overview', { institutions: institutions, datasets: ds, exam_year: year }).then(function (o) {
            box.innerHTML = '<div class="card-head"><h2><i class="bi bi-layout-split"></i>Class-wise overview · ' + esc(ay(year)) + '</h2>' +
                '<span class="small text-muted">Each class is computed separately; figures are never combined.</span></div><div class="row g-3">' +
                ['CLASS_X', 'CLASS_XII'].map(function (c) {
                    var v = o[c], lab = c === 'CLASS_X' ? 'Class X' : 'Class XII';
                    if (!v.with_data) return '<div class="col-md-6"><div class="border rounded-3 p-3 h-100"><strong>' + lab + '</strong><div class="small text-muted mt-1">No data stored for this year.</div></div></div>';
                    return '<div class="col-md-6"><div class="border rounded-3 p-3 h-100"><div class="d-flex justify-content-between"><strong>' + lab + '</strong>' +
                        '<span class="small text-muted">' + v.with_data + ' of ' + v.total + ' KVs (' + v.coverage_pct + '%)</span></div>' +
                        '<div class="d-flex flex-wrap gap-3 mt-2 small"><span>PI <strong>' + v.pi + '</strong></span><span>Pass <strong>' + v.pass_pct + '%</strong></span>' +
                        '<span>Appeared <strong>' + v.appeared + '</strong></span><span>≥ 90% <strong>' + v.n90 + '</strong> (' + v.p90 + '%)</span>' +
                        '<span>Comp + E.R. <strong>' + v.not_cleared_rate + '%</strong></span></div></div></div>';
                }).join('') + '</div>';
            box.hidden = false;
        }).catch(function () { box.hidden = true; });
    }

    function run() {
        var year = $('roYear').value, c = cls();
        if (yearOverview.last !== year) { yearOverview.last = year; yearOverview(year); }
        var url = new URL(location.href);
        url.searchParams.set('year', year); url.searchParams.set('class', c); url.searchParams.delete('notice');
        history.replaceState(null, '', url.toString());
        var ds = records.filter(function (r) { return r.exam_year === year && r.class_level === c; }).map(function (r) {
            return { kv: r.kv, class_level: r.class_level, exam_year: r.exam_year, school_code: r.school_code,
                school_name: r.school_name, file_name: r.file_name, profile: r.profile };
        });
        var key = [year, c, ds.map(function (d) { return d.kv.id; }).join(','),
            records.filter(function (r) { return r.exam_year === year && r.class_level === c; }).map(function (r) { return r.uploaded_at; }).join(',')].join('|');
        ctx = { year: year, cls: c, key: key, payload: { institutions: institutions, datasets: ds, class_level: c, exam_year: year,
            region_name: regionInfo ? regionInfo.name : '' } };
        selected.clear();
        loader('roAnalysis', 'Analysing ' + (c === 'CLASS_X' ? 'Class X' : 'Class XII') + ' ' + ay(year) + ' on your device…');
        var off = E.onProgress(function (s) { var el = document.querySelector('#roAnalysis [data-stage]'); if (el) el.textContent = s; });
        E.call('ro_analyze', Object.assign({ cache_key: key }, ctx.payload)).then(function (res) {
            off();
            $('roAnalysis').innerHTML = res.html;
            $('roContext').innerHTML = '<strong>' + res.coverage.with_data + '</strong> of <strong>' + res.coverage.total_kvs +
                '</strong> KVs have valid data (' + res.coverage.pct + '% coverage).' + damagedNote;
            bind();
        }).catch(function (e) { off(); errorBox('roAnalysis', e.message); });
    }

    // ------------------------------------------------------------ rankings
    function rows() { return Array.prototype.slice.call(document.querySelectorAll('#rkTable tbody tr')); }

    function applyFilters() {
        var q = ($('rkSearch').value || '').toLowerCase().trim();
        var p = $('rkPriority').value, b = $('rkBand').value;
        rows().forEach(function (tr) {
            var ok = (!q || tr.dataset.name.indexOf(q) >= 0 || tr.dataset.code.indexOf(q) >= 0) &&
                (!p || tr.dataset.priority === p) && (!b || tr.dataset.band === b);
            tr.hidden = !ok;
        });
        syncSelection();
    }

    function syncSelection() {
        document.querySelectorAll('.rk-sel').forEach(function (cb) { cb.checked = selected.has(+cb.value); });
        var n = selected.size;
        $('rkCount').textContent = n;
        $('rkCompare').disabled = n < 2;
        var vis = rows().filter(function (tr) { return !tr.hidden; });
        var all = $('rkAll');
        all.checked = vis.length > 0 && vis.every(function (tr) { return selected.has(+tr.dataset.kv); });
        all.indeterminate = !all.checked && vis.some(function (tr) { return selected.has(+tr.dataset.kv); });
    }

    var sortState = { key: 'rank', dir: 1 };
    function sortBy(th) {
        var key = th.getAttribute('data-sort'), type = th.getAttribute('data-type');
        sortState = { key: key, dir: sortState.key === key ? -sortState.dir : (type === 'num' && key !== 'rank' && key !== 'prio' ? -1 : 1) };
        var tbody = document.querySelector('#rkTable tbody');
        rows().sort(function (a, b) {
            var x = a.dataset[key], y = b.dataset[key];
            if (type === 'num') { x = parseFloat(x); y = parseFloat(y); }
            if (x < y) return -sortState.dir;
            if (x > y) return sortState.dir;
            return (+a.dataset.rank) - (+b.dataset.rank);
        }).forEach(function (tr) { tbody.appendChild(tr); });
        document.querySelectorAll('#rkTable th[data-sort]').forEach(function (h) {
            h.removeAttribute('aria-sort');
            var ic = h.querySelector('.sort-ic'); if (ic) ic.remove();
        });
        th.setAttribute('aria-sort', sortState.dir > 0 ? 'ascending' : 'descending');
        th.insertAdjacentHTML('beforeend', '<i class="bi bi-caret-' + (sortState.dir > 0 ? 'up' : 'down') + '-fill sort-ic ms-1"></i>');
    }

    // ---------------------------------------------------------- matrices
    function setMatrixMetric(btn) {
        var m = btn.getAttribute('data-mx'), sec = btn.closest('section');
        sec.querySelectorAll('[data-mx]').forEach(function (b) { b.classList.toggle('active', b === btn); });
        sec.querySelectorAll('[data-m]').forEach(function (s) { s.hidden = s.getAttribute('data-m') !== m; });
        var lab = sec.querySelector('[data-mx-label]');
        if (lab) lab.textContent = '(' + btn.textContent.trim() + ')';
        sec.querySelectorAll('td[data-hi-pi]').forEach(function (td) {
            td.classList.remove('cell-hi', 'cell-lo');
            if (m === 'pi' || m === 'pass' || m === 'fr') {
                if (td.getAttribute('data-hi-' + m) === '1') td.classList.add('cell-hi');
                if (td.getAttribute('data-lo-' + m) === '1') td.classList.add('cell-lo');
            }
        });
    }

    // ------------------------------------------------------------- CSV
    function cellText(td) {
        var vis = Array.prototype.filter.call(td.querySelectorAll('[data-m]'), function (s) { return !s.hidden; });
        var t = vis.length ? vis.map(function (s) { return s.textContent; }).join(' ') : td.textContent;
        return t.replace(/\s+/g, ' ').trim();
    }
    function tableCsv(table, name, skipFirstCol) {
        var lines = [];
        Array.prototype.forEach.call(table.querySelectorAll('tr'), function (tr) {
            var cells = Array.prototype.slice.call(tr.children);
            if (skipFirstCol) cells = cells.slice(1);
            lines.push(cells.map(function (c) { return '"' + cellText(c).replace(/"/g, '""') + '"'; }).join(','));
        });
        window.KVSLocal.saveBlob(new Blob(['﻿' + lines.join('\r\n')], { type: 'text/csv' }), name);
    }
    function fileStem() { return (regionInfo ? regionInfo.name : 'region') + '_' + ctx.cls + '_' + ctx.year; }

    // ------------------------------------------------- detail & compare
    function showTab(id) {
        var el = $('tab-' + id);
        if (el) bootstrap.Tab.getOrCreateInstance(el).show();
    }

    function openKv(id) {
        $('kvPick').value = String(id);
        showTab('kv');
        loader('kvDetail', 'Preparing institutional analysis…');
        engineCall('ro_kv_detail', { kv_id: +id }).then(function (res) {
            $('kvDetail').innerHTML = res.html;
            $('kvDetail').scrollIntoView({ behavior: 'smooth', block: 'start' });
        }).catch(function (e) { errorBox('kvDetail', e.message); });
    }

    function compare(ids) {
        showTab('cmp');
        loader('cmpResult', 'Comparing ' + ids.length + ' KVs on your device…');
        engineCall('ro_compare', { kv_ids: ids }).then(function (res) {
            $('cmpResult').innerHTML = res.html;
        }).catch(function (e) { errorBox('cmpResult', e.message); });
    }

    function bind() {
        if (!$('rkTable')) return;
        $('rkSearch').addEventListener('input', applyFilters);
        $('rkPriority').addEventListener('change', applyFilters);
        $('rkBand').addEventListener('change', applyFilters);
        $('rkTable').addEventListener('change', function (e) {
            if (e.target.classList.contains('rk-sel')) {
                if (e.target.checked) selected.add(+e.target.value); else selected.delete(+e.target.value);
                syncSelection();
            } else if (e.target.id === 'rkAll') {
                rows().filter(function (tr) { return !tr.hidden; }).forEach(function (tr) {
                    if (e.target.checked) selected.add(+tr.dataset.kv); else selected.delete(+tr.dataset.kv);
                });
                syncSelection();
            }
        });
        $('rkSelectFiltered').addEventListener('click', function () {
            rows().filter(function (tr) { return !tr.hidden; }).forEach(function (tr) { selected.add(+tr.dataset.kv); });
            syncSelection();
        });
        [$('rkClear'), $('rkClear2')].forEach(function (b) { b.addEventListener('click', function () { selected.clear(); syncSelection(); }); });
        $('rkCompare').addEventListener('click', function () { compare(Array.from(selected)); });
        document.querySelectorAll('#rkTable th[data-sort]').forEach(function (th) {
            th.style.cursor = 'pointer';
            th.addEventListener('click', function () { sortBy(th); });
        });
        $('rkCsv').addEventListener('click', function () { tableCsv($('rkTable'), 'Regional_Rankings_' + fileStem() + '.csv', true); });
        var mxCsv = $('mxCsv');
        if (mxCsv) mxCsv.addEventListener('click', function () { tableCsv($('mxTable'), 'Subject_Matrix_' + fileStem() + '.csv'); });
        $('kvPick').addEventListener('change', function () { if (this.value) openKv(this.value); });
        var all = $('cmpAll');
        if (all) all.addEventListener('click', function () { compare(rows().map(function (tr) { return +tr.dataset.kv; })); });
        document.querySelectorAll('#roAnalysis section [data-mx].active').forEach(setMatrixMetric);
        syncSelection();
    }

    document.addEventListener('click', function (e) {
        var a = e.target.closest('.kv-open');
        if (a) { e.preventDefault(); openKv(a.getAttribute('data-kv')); return; }
        var mx = e.target.closest('[data-mx]');
        if (mx) { setMatrixMetric(mx); return; }
        var g = e.target.closest('[data-goto]');
        if (g) { e.preventDefault(); showTab(g.getAttribute('data-goto')); return; }
        var d = e.target.closest('.subj-drill');
        if (d) {
            document.querySelectorAll('.subj-detail').forEach(function (s) { s.hidden = true; });
            var sec = $('subj-' + d.getAttribute('data-code'));
            if (sec) { sec.hidden = false; sec.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
            return;
        }
        if (e.target.closest('#cmpCsv')) tableCsv($('cmpTable'), 'KV_Comparison_' + fileStem() + '.csv');
    });

    $('roYear').addEventListener('change', function () { updateClassLabels(); run(); });
    document.querySelectorAll('input[name="roClass"]').forEach(function (r) { r.addEventListener('change', run); });
    init();
})();
