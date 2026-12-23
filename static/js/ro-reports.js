/*
 * Result Reports (Regional Office) — result-analysis tables, and every report
 * of one academic year as Excel and PDF, prepared on this device from the
 * KV profiles stored locally. The server only supplies the list of KVs the
 * signed-in Regional Office is authorised for.
 */
(function () {
    'use strict';
    var cfg = window.KVS_CONFIG || {}, S = window.KVSStore, E = window.KVSEngine, L = window.KVSLocal, esc = L.esc;
    var institutions = [], regionInfo = null, records = [], ctx = null, available = {};
    var CLASSES = ['CLASS_X', 'CLASS_XII'];
    var LH_KEY = (cfg.scope || 'ro') + '|letterhead';

    function $(id) { return document.getElementById(id); }
    function ay(y) { y = +y; return (y - 1) + '-' + String(y).slice(-2); }
    function className(c) { return c === 'CLASS_X' ? 'Class X' : 'Class XII'; }
    function cls() { return document.querySelector('input[name="rpClass"]:checked').value; }

    function loader(target, text) {
        $(target).innerHTML = '<div class="local-loader glass-card-static"><div class="spinner-border text-primary"></div><div><div class="ll-title">' +
            esc(text) + '</div><div class="ll-stage" data-stage>Preparing</div><div class="ll-note"><i class="bi bi-shield-lock"></i>Processed on this device.</div></div></div>';
    }
    function errorBox(target, msg) {
        $(target).innerHTML = '<div class="alert-custom alert-error"><i class="bi bi-exclamation-triangle me-2"></i>' + esc(msg) + '</div>';
    }
    function slim(r) { return window.KVSRegion.forEngine(r); }

    /* Engine call that sends the data only when the worker does not hold it yet. */
    function cached(cmd, key, payload, extra) {
        return E.call(cmd, Object.assign({ cache_key: key }, extra)).catch(function (e) {
            if (/RO_CACHE_MISS/.test(e.message)) return E.call(cmd, Object.assign({ cache_key: key }, payload, extra));
            throw e;
        });
    }
    function engineCall(cmd, extra) { return cached(cmd, ctx.key, ctx.payload, extra); }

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
            CLASSES.forEach(function (k) {
                var n = yr.filter(function (r) { return r.class_level === k; }).length;
                $(k === 'CLASS_X' ? 'rpXLabel' : 'rpXIILabel').textContent = className(k) + ' · ' + n + ' KV' + (n === 1 ? '' : 's');
            });
        }
        loader('rpReport', 'Preparing the ' + className(c) + ' report for ' + ay(year) + '…');
        var off = E.onProgress(function (s) { var el = document.querySelector('#rpReport [data-stage]'); if (el) el.textContent = s; });
        var first = rebuild ? E.call('ro_report_view', Object.assign({ cache_key: ctx.key, class_level: c }, ctx.payload))
            : engineCall('ro_report_view', { class_level: c });
        first.then(function (res) {
            off();
            if (res.class_level !== c) $(res.class_level === 'CLASS_X' ? 'rpX' : 'rpXII').checked = true;
            $('rpReport').innerHTML = res.html || '<div class="glass-card-static empty-state"><h3>No valid data for this year</h3></div>';
            available = res.available;
            updateDownloads();
            $('rpContextText').textContent = 'KVs with valid data — Class X: ' + res.counts.CLASS_X + ' · Class XII: ' + res.counts.CLASS_XII +
                ' (of ' + institutions.length + '). Pass % = passed ÷ appeared; P.I. from main-5 grades.';
        }).catch(function (e) { off(); errorBox('rpReport', e.message); });
    }

    // ----------------------------------------------------------- downloads
    function region() { return regionInfo ? regionInfo.name : ''; }

    /* Stored years of a class up to the year shown: two to five can be compared. */
    function yearsOf(c, year) {
        var y = {};
        records.forEach(function (r) { if (r.class_level === c && +r.exam_year <= +year) y[r.exam_year] = true; });
        return Object.keys(y).sort().slice(-5);
    }

    /* '' when the report can be made now, otherwise the reason why not. */
    function missing(key) {
        var c = cls();
        if (key === 'hist') return yearsOf(c, ctx.year).length < 2 ? 'Needs two or more years of ' + className(c) + ' results' : '';
        if (/_XII$/.test(key)) c = 'CLASS_XII';
        else if (/_X$/.test(key)) c = 'CLASS_X';
        else if (!/^(an|sec|subj):/.test(key)) return available.CLASS_X || available.CLASS_XII ? '' : 'No data for ' + ay(ctx.year);
        return available[c] ? '' : 'No ' + className(c) + ' data for ' + ay(ctx.year);
    }

    function updateDownloads() {
        var c = cls(), years = yearsOf(c, ctx.year);
        $('rpDownloads').hidden = false;
        document.querySelector('[data-class-name]').textContent = className(c);
        document.querySelector('[data-analysis-link]').href = '/ro?year=' + encodeURIComponent(ctx.year) + '&class=' + c;
        var about = { hist: className(c) + ', ' + ay(years[0]) + ' to ' + ay(ctx.year) + ', KV-wise and subject-wise',
            all: everything().length + ' files: every report above' + (available.CLASS_X && available.CLASS_XII ? ', for Class X and XII' : '') };
        document.querySelectorAll('#rpDownloads .dl-row').forEach(function (row) {
            var buttons = row.querySelectorAll('[data-dl]'), key = buttons[0].getAttribute('data-dl'), why = missing(key), sub = row.querySelector('.dl-sub');
            if (!sub.dataset.text) sub.dataset.text = sub.textContent;
            sub.textContent = why || about[key] || sub.dataset.text;
            row.classList.toggle('is-off', !!why);
            buttons.forEach(function (b) { b.disabled = !!why || !!row.querySelector('.spinner-border'); });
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
        checkHindi();
    }

    /* Asks the engine for one file; key as in the data-dl attributes, for the year and class given. */
    function make(key, fmt, x, c) {
        var part = key.split(':'), args = { format: fmt, letterhead: letterhead() }, pick;
        if (part[0] === 'an') {
            pick = records.filter(function (r) { return r.exam_year === x.year && r.class_level === c; });
            return cached('ro_analysis_export', 'an|' + c + '|' + x.key, { institutions: institutions, datasets: pick.map(slim), class_level: c, exam_year: x.year },
                Object.assign(args, { scope: part.slice(1).join(':'), region_name: region() }));
        }
        if (part[0] === 'hist') {
            var years = yearsOf(c, x.year);
            pick = records.filter(function (r) { return r.class_level === c && years.indexOf(r.exam_year) >= 0; });
            return E.call('ro_history_export', Object.assign(args, { institutions: institutions, class_level: c, years: years,
                region_name: region(), datasets: pick.map(slim) }));
        }
        if (part[0] === 'sec') Object.assign(args, { section: part[1], class_level: c });
        else if (part[0] === 'subj') Object.assign(args, { section: 'kvs', code: part[1], class_level: c });
        else args.which = key;
        return cached('ro_report_export', x.key, x.payload, args);
    }

    /* The files of "All reports together": [folder, key, class, name shown while it is made] */
    function everything() {
        var list = [['overview', 'A'], ['analysis', 'B'], ['tables', 'C'], ['subject_X', 'D'], ['subject_XII', 'E'], ['pi_X', 'F'], ['pi_XII', 'G']]
            .filter(function (r) { return !missing(r[0]); }).map(function (r) { return ['Result tables', r[0], null, 'report ' + r[1]]; });
        CLASSES.forEach(function (c) {
            if (available[c]) list.push(['Regional Analysis', 'an:all', c, 'Regional Analysis, ' + className(c)], ['Regional Analysis', 'an:kv:all', c, 'each KV, ' + className(c)]);
            if (available[c] && yearsOf(c, ctx.year).length > 1) list.push(['Comparison of years', 'hist', c, 'comparison of years, ' + className(c)]);
        });
        return list;
    }

    function makeAll(fmt, x, say) {
        var list = everything(), files = [];
        return list.reduce(function (before, item, i) {
            return before.then(function () {
                say('Preparing file ' + (i + 1) + ' of ' + list.length + ': ' + item[3] + '…');
                return make(item[1], fmt, x, item[2]);
            }).then(function (res) { files.push({ name: item[0] + '/' + res.filename, file_b64: res.file_b64 }); });
        }, Promise.resolve()).then(function () {
            say('Putting the ' + files.length + ' files together…');
            var place = (region() || 'region').toUpperCase().replace(/[^A-Z0-9]+/g, '_').replace(/^_+|_+$/g, '');
            return E.call('zip_export', { files: files, filename: x.year + '_All_Reports_' + (fmt === 'pdf' ? 'PDF' : 'Excel') + '_(RO_' + place + ').zip' });
        });
    }

    function download(btn) {
        var key = btn.getAttribute('data-dl'), fmt = btn.getAttribute('data-fmt'), row = btn.closest('.dl-row'), x = ctx, c = cls();
        var state = $('rpDlState');
        function say(text, kind, icon) {
            if (row) state.innerHTML = '<span class="' + (kind || 'text-muted') + '">' + (icon ? '<i class="bi ' + icon + ' me-1"></i>' : '') + esc(text) + '</span>';
        }
        say('Preparing ' + (row ? row.querySelector('.dl-title').textContent : '') + ' on this device…');
        window.KVSRegion.saveFile(btn, btn.closest('.btn-group').querySelectorAll('button'), function () {
            return key === 'all' ? makeAll(fmt, x, say) : make(key, fmt, x, c);
        }).then(function (res) {
            say('Downloaded ' + res.filename, 'text-success', 'bi-check-circle');
        }).catch(function (e) {
            if (row) say(e.message, 'text-danger', 'bi-exclamation-triangle'); else alert(e.message);
        }).then(updateDownloads);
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
        if ((t = e.target.closest('[data-dl]')) && !t.disabled) download(t);
    });
    document.addEventListener('change', function (e) { if (e.target.id === 'rpSubject') openSubject(e.target.value); });

    function checkHindi() { $('lhNote').hidden = !/[\u0900-\u097F]/.test(['lhOffice', 'lhAddress', 'lhSig1', 'lhSig2'].map(function (i) { return $(i).value; }).join('')); }
    $('rpLetterhead').addEventListener('input', checkHindi);
    $('lhSave').addEventListener('click', function () {
        S.setSetting(LH_KEY, letterhead()).then(function () { $('lhState').textContent = 'Saved. Used for every report you download from this browser.'; },
            function (e) { $('lhState').textContent = e.message; });
    });
    $('rpYear').addEventListener('change', function () { run(true); });
    document.querySelectorAll('input[name="rpClass"]').forEach(function (r) { r.addEventListener('change', function () { run(false); }); });
    init();
})();
