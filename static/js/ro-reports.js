/*
 * Result Reports (Regional Office) — result-analysis tables and the
 * Excel report set for one academic year, prepared on this device from the
 * KV profiles stored locally. The server only supplies the list of KVs the
 * signed-in Regional Office is authorised for.
 */
(function () {
    'use strict';
    var cfg = window.KVS_CONFIG || {}, S = window.KVSStore, E = window.KVSEngine, L = window.KVSLocal, esc = L.esc;
    var institutions = [], regionInfo = null, records = [], ctx = null;
    var LH_KEY = (cfg.scope || 'ro') + '|letterhead';

    function $(id) { return document.getElementById(id); }
    function ay(y) { y = +y; return (y - 1) + '-' + String(y).slice(-2); }
    function cls() { return document.querySelector('input[name="rpClass"]:checked').value; }

    function loader(target, text) {
        $(target).innerHTML = '<div class="local-loader glass-card-static"><div class="spinner-border text-primary"></div><div><div class="ll-title">' +
            esc(text) + '</div><div class="ll-stage" data-stage>Preparing</div><div class="ll-note"><i class="bi bi-shield-lock"></i>Processed on this device.</div></div></div>';
    }
    function errorBox(target, msg) {
        $(target).innerHTML = '<div class="alert-custom alert-error"><i class="bi bi-exclamation-triangle me-2"></i>' + esc(msg) + '</div>';
    }
    function slim(r) { return window.KVSRegion.forEngine(r); }

    /* Engine call that resends the data if the worker lost its cache. */
    function engineCall(cmd, extra) {
        return E.call(cmd, Object.assign({ cache_key: ctx.key }, extra)).catch(function (e) {
            if (/RO_CACHE_MISS/.test(e.message)) return E.call(cmd, Object.assign({ cache_key: ctx.key }, ctx.payload, extra));
            throw e;
        });
    }

    // --------------------------------------------------------------- setup
    function init() {
        Promise.all([window.KVSRegion.load(), S.getSetting(LH_KEY, null)]).then(function (res) {
            institutions = res[0].institutions;     // KVs identified from the stored result files
            regionInfo = res[0].region;
            records = res[0].records;
            fillLetterhead(res[1]);
            if (res[0].corrupt.length) $('rpContext').insertAdjacentHTML('beforeend',
                '<div class="text-danger">' + res[0].corrupt.length + ' damaged dataset(s) excluded — see <a href="/ro/data">Regional Data</a>.</div>');
            buildYears();
        }).catch(function (e) { errorBox('rpReport', e.message); });
    }

    function buildYears() {
        var years = {};
        records.forEach(function (r) { years[r.exam_year] = true; });
        var list = Object.keys(years).sort().reverse(), sel = $('rpYear');
        if (!list.length) {
            sel.innerHTML = '<option value="">No data stored</option>';
            $('rpReport').innerHTML = '<div class="glass-card-static empty-state"><div class="empty-icon"><i class="bi bi-hdd-stack"></i></div>' +
                '<h3>No regional data on this device yet</h3><p>Upload the result files of the KVs in your region first.</p>' +
                '<a class="btn btn-primary-custom mt-2" href="/ro/data"><i class="bi bi-cloud-arrow-up me-1"></i>Go to Regional Data</a></div>';
            return;
        }
        sel.innerHTML = list.map(function (y) { return '<option value="' + esc(y) + '">' + esc(ay(y)) + ' (board exam ' + esc(y) + ')</option>'; }).join('');
        var q = new URLSearchParams(location.search);
        if (q.get('year') && years[q.get('year')]) sel.value = q.get('year');
        if (q.get('class') === 'CLASS_XII') $('rpXII').checked = true;
        run(true);
    }

    function run(rebuild) {
        var year = $('rpYear').value, c = cls();
        var url = new URL(location.href);
        url.searchParams.set('year', year); url.searchParams.set('class', c);
        history.replaceState(null, '', url.toString());
        if (rebuild || !ctx || ctx.year !== year) {
            var yr = records.filter(function (r) { return r.exam_year === year; });
            var hist = records.filter(function (r) { return +r.exam_year === +year - 1 || +r.exam_year === +year - 2; });
            ctx = {
                year: year,
                key: ['rep', year, yr.map(function (r) { return r.id + '@' + r.uploaded_at; }).join(','),
                    hist.map(function (r) { return r.id + '@' + r.uploaded_at; }).join(',')].join('|'),
                payload: { institutions: institutions, datasets: yr.map(slim), history: hist.map(slim), exam_year: year,
                    region_name: regionInfo ? regionInfo.name : '' }
            };
            ['CLASS_X', 'CLASS_XII'].forEach(function (k) {
                var n = yr.filter(function (r) { return r.class_level === k; }).length;
                $(k === 'CLASS_X' ? 'rpXLabel' : 'rpXIILabel').textContent = (k === 'CLASS_X' ? 'Class X' : 'Class XII') + ' · ' + n + ' KV' + (n === 1 ? '' : 's');
            });
        }
        loader('rpReport', 'Preparing the ' + (c === 'CLASS_X' ? 'Class X' : 'Class XII') + ' report for ' + ay(year) + '…');
        var off = E.onProgress(function (s) { var el = document.querySelector('#rpReport [data-stage]'); if (el) el.textContent = s; });
        var first = rebuild ? E.call('ro_report_view', Object.assign({ cache_key: ctx.key, class_level: c }, ctx.payload))
            : engineCall('ro_report_view', { class_level: c });
        first.then(function (res) {
            off();
            if (res.class_level !== c) $(res.class_level === 'CLASS_X' ? 'rpX' : 'rpXII').checked = true;
            $('rpReport').innerHTML = res.html || '<div class="glass-card-static empty-state"><h3>No valid data for this year</h3></div>';
            updateDownloads(res.available);
            $('rpContextText').textContent = 'KVs with valid data — Class X: ' + res.counts.CLASS_X + ' · Class XII: ' + res.counts.CLASS_XII +
                ' (of ' + institutions.length + '). Pass % = passed ÷ appeared; P.I. from main-5 grades.';
        }).catch(function (e) { off(); errorBox('rpReport', e.message); });
    }

    // ----------------------------------------------------------- downloads
    function updateDownloads(av) {
        $('rpDownloads').hidden = false;
        document.querySelectorAll('[data-dl]').forEach(function (b) {
            var k = b.getAttribute('data-dl');
            var need = /_XII$/.test(k) ? av.CLASS_XII : /_X$/.test(k) ? av.CLASS_X : (av.CLASS_X || av.CLASS_XII);
            b.disabled = !need;
            b.title = need ? '' : 'No data for this class in ' + ay(ctx.year);
        });
    }

    function letterhead() {
        return { office: $('lhOffice').value.trim(), address: $('lhAddress').value.trim(),
            signatories: [$('lhSig1').value.trim() || 'Assistant Commissioner', $('lhSig2').value.trim() || 'Deputy Commissioner'] };
    }
    function fillLetterhead(lh) {
        lh = lh || {};
        $('lhOffice').value = lh.office || '';
        $('lhAddress').value = lh.address || '';
        var s = lh.signatories || [];
        $('lhSig1').value = s[0] || '';
        $('lhSig2').value = s[1] || '';
    }

    function download(which, btn) {
        var state = $('rpDlState');
        btn.disabled = true;
        state.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span>Preparing ' + esc(btn.querySelector('.dt-title').textContent) +
            ' on this device… <span data-dlstage></span>';
        var off = E.onProgress(function (s) { var el = state.querySelector('[data-dlstage]'); if (el) el.textContent = s; });
        engineCall('ro_report_export', { which: which, letterhead: letterhead() }).then(function (res) {
            off();
            L.saveB64(res.file_b64, res.filename);
            state.innerHTML = '<span class="text-success"><i class="bi bi-check-circle me-1"></i>Downloaded ' + esc(res.filename) + '.</span>';
        }).catch(function (e) {
            off();
            state.innerHTML = '<span class="text-danger"><i class="bi bi-exclamation-triangle me-1"></i>' + esc(e.message) + '</span>';
        }).then(function () { btn.disabled = false; });
    }

    // ------------------------------------------------------- report panes
    function showSection(id) {
        document.querySelectorAll('[data-rsec]').forEach(function (b) { b.classList.toggle('active', b.getAttribute('data-rsec') === id); });
        document.querySelectorAll('[data-rpane]').forEach(function (p) { p.hidden = p.getAttribute('data-rpane') !== id; });
    }

    function openSubject(code) {
        if (!code) return;
        showSection('kvs');
        $('rpSubject').value = code;
        $('rpSubjectDetail').innerHTML = '<div class="small text-muted"><span class="spinner-border spinner-border-sm me-2"></span>Preparing the subject on this device…</div>';
        engineCall('ro_report_subject', { class_level: cls(), code: code }).then(function (res) {
            $('rpSubjectDetail').innerHTML = res.html;
        }).catch(function (e) { errorBox('rpSubjectDetail', e.message); });
    }

    function toggleGroup(btn, attr, paneAttr) {
        var v = btn.getAttribute(attr), sec = btn.closest('section');
        sec.querySelectorAll('[' + attr + ']').forEach(function (b) { b.classList.toggle('active', b === btn); });
        sec.querySelectorAll('[' + paneAttr + ']').forEach(function (p) { p.hidden = p.getAttribute(paneAttr) !== v; });
    }

    document.addEventListener('click', function (e) {
        var t;
        if ((t = e.target.closest('[data-rsec]'))) { showSection(t.getAttribute('data-rsec')); return; }
        if ((t = e.target.closest('.subj-open'))) { e.preventDefault(); openSubject(t.getAttribute('data-code')); return; }
        if ((t = e.target.closest('[data-tstream]'))) { toggleGroup(t, 'data-tstream', 'data-tlist'); return; }
        if ((t = e.target.closest('[data-stream]'))) { toggleGroup(t, 'data-stream', 'data-streampane'); return; }
        if ((t = e.target.closest('[data-subview]'))) {
            var v = t.getAttribute('data-subview'), root = $('rpSubjectDetail');
            root.querySelectorAll('[data-subview]').forEach(function (b) { b.classList.toggle('active', b === t); });
            root.querySelectorAll('[data-subpane]').forEach(function (p) { p.hidden = p.getAttribute('data-subpane') !== v; });
            return;
        }
        if ((t = e.target.closest('[data-dl]'))) { if (!t.disabled) download(t.getAttribute('data-dl'), t); }
    });
    document.addEventListener('change', function (e) { if (e.target.id === 'rpSubject') openSubject(e.target.value); });

    $('lhSave').addEventListener('click', function () {
        S.setSetting(LH_KEY, letterhead()).then(function () { $('lhState').textContent = 'Saved. Used for every report you download from this browser.'; },
            function (e) { $('lhState').textContent = e.message; });
    });
    $('rpYear').addEventListener('change', function () { run(true); });
    document.querySelectorAll('input[name="rpClass"]').forEach(function (r) { r.addEventListener('change', function () { run(false); }); });
    init();
})();
