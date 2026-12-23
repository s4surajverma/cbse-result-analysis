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

    /* The two class buttons carry the main figures of their class; each class is computed separately. */
    function yearOverview(year) {
        var ds = records.filter(function (r) { return r.exam_year === year; }).map(function (r) {
            return { kv: r.kv, class_level: r.class_level, exam_year: r.exam_year, profile: r.profile };
        });
        E.call('ro_year_overview', { institutions: institutions, datasets: ds, exam_year: year }).then(function (o) {
            if ($('roYear').value !== year) return;
            [['CLASS_X', 'roXMeta'], ['CLASS_XII', 'roXIIMeta']].forEach(function (c) {
                var v = o[c[0]];
                $(c[1]).textContent = v.with_data ? 'PI ' + v.pi + ' · pass ' + v.pass_pct + '% · ' + v.appeared + ' appeared' : 'No data for this year';
            });
        }).catch(function () {});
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
                '</strong> KVs have valid data (' + res.coverage.pct + '% coverage). Years and classes are never mixed.' + damagedNote;
            bind();
        }).catch(function (e) { off(); errorBox('roAnalysis', e.message); });
    }

    // ------------------------------------------------------------ rankings
    function rows() { return Array.prototype.slice.call(document.querySelectorAll('#rkTable tbody tr')); }

    function applyFilters() {
        var q = ($('rkSearch').value || '').toLowerCase().trim();
        var p = $('rkPriority').value, b = $('rkBand').value;
        rows().forEach(function (tr) {
            var ok = (!q || tr.dataset.search.indexOf(q) >= 0 || tr.dataset.code.indexOf(q) >= 0) &&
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
        $('rkBar').hidden = !n;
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
        if (lab) lab.textContent = btn.textContent.trim();
        sec.querySelectorAll('td[data-hi-pi]').forEach(function (td) {
            td.classList.remove('cell-hi', 'cell-lo');
            if (m === 'pi' || m === 'pass' || m === 'fr') {
                if (td.getAttribute('data-hi-' + m) === '1') td.classList.add('cell-hi');
                if (td.getAttribute('data-lo-' + m) === '1') td.classList.add('cell-lo');
            }
        });
    }

    // --------------------------------------------------------- downloads
    /* Excel or PDF of one section, one KV, the comparison or everything. The file is written from the
       analysis itself, not from the screen, so it always holds every row and every column. */
    function exportFile(btn) {
        var fmt = btn.getAttribute('data-ro-export'), scope = btn.getAttribute('data-scope'), group = btn.closest('.btn-group');
        var show = group.querySelector('.btn[data-ro-export="' + fmt + '"]'), args = { format: fmt, scope: scope };
        if (scope === 'cmp') args.kv_ids = ctx.compared;
        window.KVSRegion.saveFile(show, group.querySelectorAll('button'), function () {
            return S.getSetting((cfg.scope || 'ro') + '|letterhead', null).then(function (lh) {
                args.letterhead = lh || {};
                args.region_name = ctx.payload.region_name;
                return engineCall('ro_analysis_export', args);
            });
        }).catch(function (e) { alert(e.message); });
    }

    // ------------------------------------------------------ chart details
    var tip = null;
    function showTip(el) {
        if (!tip) { tip = document.createElement('div'); tip.className = 'chart-tip'; tip.setAttribute('role', 'tooltip'); document.body.appendChild(tip); }
        tip.innerHTML = el.getAttribute('data-tip').split('|').map(function (t, i) { return i ? '<div>' + esc(t) + '</div>' : '<strong>' + esc(t) + '</strong>'; }).join('');
        tip.hidden = false;
        var r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
        var x = Math.min(Math.max(8, r.left + r.width / 2 - w / 2), window.innerWidth - w - 8);
        tip.style.left = x + 'px';
        tip.style.top = (r.top - h - 8 > 8 ? r.top - h - 8 : r.bottom + 8) + 'px';
    }
    document.addEventListener('mouseover', function (e) {
        var el = e.target.closest && e.target.closest('[data-tip]');
        if (el) showTip(el); else if (tip) tip.hidden = true;
    });
    window.addEventListener('scroll', function () { if (tip) tip.hidden = true; }, true);

    // ------------------------------------------------- detail & compare
    function showTab(id) {
        var el = $('tab-' + id);
        if (el) bootstrap.Tab.getOrCreateInstance(el).show();
    }

    /* Previous / next KV in rank order */
    function stepKv(by) {
        var ids = Array.from($('kvPick').options).filter(function (o) { return o.value; })
            .sort(function (a, b) { return a.dataset.rank - b.dataset.rank; }).map(function (o) { return o.value; });
        var i = ids.indexOf($('kvPick').value);
        openKv(ids[i < 0 ? (by > 0 ? 0 : ids.length - 1) : (i + by + ids.length) % ids.length]);
    }

    function openKv(id) {
        $('kvPick').value = String(id);
        showTab('kv');
        loader('kvDetail', 'Preparing institutional analysis…');
        engineCall('ro_kv_detail', { kv_id: +id }).then(function (res) {
            $('kvDetail').innerHTML = res.html;
            $('ro-kv').scrollIntoView({ behavior: 'smooth', block: 'start' });
        }).catch(function (e) { errorBox('kvDetail', e.message); });
    }

    function compare(ids) {
        showTab('cmp');
        ctx.compared = ids;
        loader('cmpResult', 'Comparing ' + ids.length + ' KVs on your device…');
        engineCall('ro_compare', { kv_ids: ids }).then(function (res) {
            $('cmpResult').innerHTML = res.html;
            document.querySelectorAll('#cmpResult [data-mx].active').forEach(setMatrixMetric);
            $('ro-cmp').scrollIntoView({ behavior: 'smooth', block: 'start' });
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
        var x = e.target.closest('[data-ro-export]');
        if (x) { exportFile(x); return; }
        var st = e.target.closest('[data-kv-step]');
        if (st) { stepKv(+st.getAttribute('data-kv-step')); return; }
        if (e.target.closest('[data-subj-close]')) { e.target.closest('.subj-detail').hidden = true; return; }
        var all = e.target.closest('[data-show-all]');
        if (all) {
            var open = all.parentNode.querySelector('.cut-10, .cut-12').classList.toggle('is-open');
            if (!all.dataset.label) all.dataset.label = all.textContent;
            all.textContent = open ? 'Show fewer' : all.dataset.label;
            all.setAttribute('aria-expanded', open);
        }
    });

    $('roYear').addEventListener('change', function () { updateClassLabels(); run(); });
    document.querySelectorAll('input[name="roClass"]').forEach(function (r) { r.addEventListener('change', run); });
    init();
})();
