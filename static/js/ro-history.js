/*
 * Regional Office — Historical Comparison. Compares two to five academic
 * years of one class from the KV profiles stored on this device. The server
 * only supplies the list of KVs the signed-in Regional Office is authorised for.
 */
(function () {
    'use strict';
    var cfg = window.KVS_CONFIG || {}, S = window.KVSStore, E = window.KVSEngine, L = window.KVSLocal, esc = L.esc;
    var institutions = [], regionInfo = null, records = [];

    function $(id) { return document.getElementById(id); }
    function ay(y) { y = +y; return (y - 1) + '-' + String(y).slice(-2); }
    function cls() { return document.querySelector('input[name="rhClass"]:checked').value; }
    function selected() { return Array.prototype.map.call(document.querySelectorAll('#rhYears input:checked'), function (i) { return i.value; }); }

    function drawYears() {
        var c = cls(), counts = {};
        records.forEach(function (r) { if (r.class_level === c) counts[r.exam_year] = (counts[r.exam_year] || 0) + 1; });
        var years = Object.keys(counts).sort().reverse();
        if (!years.length) {
            $('rhYears').innerHTML = '<span class="small text-muted">No ' + (c === 'CLASS_X' ? 'Class X' : 'Class XII') +
                ' data stored. <a href="/ro/data">Add result files</a>.</span>';
        } else {
            $('rhYears').innerHTML = years.map(function (y, i) {
                return '<input type="checkbox" class="btn-check" id="ry' + y + '" value="' + esc(y) + '"' + (i < 3 ? ' checked' : '') + '>' +
                    '<label class="btn btn-outline-custom btn-sm" for="ry' + y + '">' + esc(ay(y)) + ' <span class="text-muted">· ' + counts[y] + ' KVs</span></label>';
            }).join('');
        }
        validate();
    }

    function validate() {
        var n = selected().length, ok = n >= 2 && n <= 5, hint = $('rhHint');
        $('rhGo').disabled = !ok;
        document.querySelectorAll('[data-rh-export]').forEach(function (b) { b.disabled = !ok; });
        hint.className = 'small mt-2 ' + (ok ? 'text-muted' : 'text-warning');
        hint.textContent = n < 2 ? 'Select at least two academic years that have data for this class.' :
            n > 5 ? 'Select at most five academic years.' : n + ' academic years selected. Each year is analysed independently.';
    }

    function payload() {
        var c = cls(), years = selected();
        return {
            institutions: institutions, class_level: c, years: years, group_subjects: $('rhGroup').checked,
            region_name: regionInfo ? regionInfo.name : '',
            datasets: records.filter(function (r) { return r.class_level === c && years.indexOf(r.exam_year) >= 0; }).map(window.KVSRegion.forEngine)
        };
    }

    function run() {
        var out = $('rhResult');
        out.innerHTML = '<div class="local-loader glass-card-static"><div class="spinner-border text-primary"></div><div><div class="ll-title">Comparing on your device…</div>' +
            '<div class="ll-stage" id="rhStage">Preparing</div><div class="ll-note"><i class="bi bi-shield-lock"></i>Processed on this device.</div></div></div>';
        var off = E.onProgress(function (s) { var el = $('rhStage'); if (el) el.textContent = s; });
        E.call('ro_history', payload()).then(function (res) {
            off();
            out.innerHTML = res.html;
        }).catch(function (e) {
            off();
            out.innerHTML = '<div class="alert-custom alert-error">' + esc(e.message) + '</div>';
        });
    }

    function exportReport(btn) {
        var hint = $('rhHint'), fmt = btn.getAttribute('data-rh-export');
        hint.className = 'small mt-2 text-muted';
        hint.textContent = 'Preparing the ' + (fmt === 'pdf' ? 'PDF' : 'Excel') + ' report on this device…';
        window.KVSRegion.saveFile(btn, document.querySelectorAll('[data-rh-export]'), function () {
            return S.getSetting((cfg.scope || 'ro') + '|letterhead', null).then(function (lh) {
                return E.call('ro_history_export', Object.assign(payload(), { letterhead: lh || {}, format: fmt }));
            });
        }).then(function (res) {
            validate();
            hint.innerHTML = '<span class="text-success"><i class="bi bi-check-circle me-1"></i>Downloaded ' + esc(res.filename) + '.</span>';
        }).catch(function (e) {
            validate();
            hint.className = 'small mt-2 text-danger';
            hint.textContent = e.message;
        });
    }

    $('rhYears').addEventListener('change', validate);
    document.querySelectorAll('input[name="rhClass"]').forEach(function (r) { r.addEventListener('change', function () { $('rhResult').innerHTML = ''; drawYears(); }); });
    $('rhGo').addEventListener('click', run);
    document.querySelectorAll('[data-rh-export]').forEach(function (b) { b.addEventListener('click', function () { exportReport(b); }); });
    $('rhGroup').addEventListener('change', function () { if ($('rhResult').innerHTML) run(); });

    window.KVSRegion.load().then(function (d) {
        institutions = d.institutions;              // KVs identified from the stored result files
        regionInfo = d.region;
        records = d.records;
        var hasX = records.some(function (r) { return r.class_level === 'CLASS_X'; });
        var hasXII = records.some(function (r) { return r.class_level === 'CLASS_XII'; });
        if (!hasX && hasXII) $('rhXII').checked = true;
        drawYears();
        if (d.corrupt.length) $('rhHint').insertAdjacentHTML('afterend', '<div class="small text-danger mt-1">' + d.corrupt.length +
            ' damaged dataset(s) were excluded. See Regional Data.</div>');
        if (selected().length >= 2) E.warm();
    }).catch(function (e) { $('rhYears').innerHTML = '<span class="text-danger small">' + esc(e.message) + '</span>'; });
})();
