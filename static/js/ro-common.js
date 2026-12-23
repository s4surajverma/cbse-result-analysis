/*
 * Regional Office — KVs as identified by their result files.
 *
 * A KV is identified by the CBSE School Code printed in its gazette file and,
 * for a school stored shift-wise, by its shift (S1 / S2). No KV master list
 * or KV registration is needed. When the KV master list happens to contain the
 * school code, its name and state are used as defaults; the RO can rename a KV
 * and set its state and sponsoring agency (kept in this browser).
 *
 * Unit id = CBSE School Code × 10 + shift (0 = whole school, 1 = S1, 2 = S2).
 */
(function () {
    'use strict';
    var cfg = window.KVS_CONFIG || {}, S = window.KVSStore;
    var scope = cfg.scope || 'ro';
    var INFO_KEY = scope + '|kvinfo', TWO_KEY = scope + '|twoshift';
    var SUFFIX = { 0: '', 1: ' (S1)', 2: ' (S2)' };

    function clean(s) { return String(s == null ? '' : s).replace(/\s+/g, ' ').trim(); }
    function kvKey(code, shift) { return parseInt(code, 10) * 10 + (+shift || 0); }

    /* Bring a stored record to file-based identity (also upgrades records saved against the KV master list). */
    function normalise(r) {
        var code = clean(r.school_code || (r.kv && r.kv.school_code));
        if (!/^\d{3,10}$/.test(code)) return null;
        var shift = +((r.kv && r.kv.shift) || 0);
        r.kv = Object.assign({}, r.kv || {}, { id: kvKey(code, shift), school_code: code, shift: shift });
        return r;
    }

    function masterIndex() {
        return fetch('/api/ro/institutions', { credentials: 'same-origin' })
            .then(function (r) { return r.ok ? r.json() : {}; })
            .catch(function () { return {}; })
            .then(function (j) {
                var m = {};
                (j.kvs || []).forEach(function (k) { if (k.cbse_school_code) m[String(k.cbse_school_code)] = k; });
                return m;
            });
    }

    function baseName(info, master, code, fileName) {
        var i = info[code] || {}, m = master[code] || {};
        return clean(i.name) || clean(m.name) || clean(fileName) || ('School ' + code);
    }

    /*
     * load() → { records, superseded, corrupt, institutions, info, two, master, region }
     *   records      one record per unit, year and class (the latest upload)
     *   superseded   older stored copies of the same unit, year and class
     *   institutions every unit found in the stored files: {id, school_code, kv_code, shift, name, state, sponsoring_agency}
     */
    function load() {
        return Promise.all([S.listRoDatasets(scope), S.getSetting(INFO_KEY, {}), S.getSetting(TWO_KEY, {}), masterIndex()])
            .then(function (res) {
                var info = res[1] || {}, two = res[2] || {}, master = res[3] || {};
                var corrupt = res[0].corrupt.slice(), keep = {}, superseded = [];
                res[0].valid.forEach(function (r) {
                    if (!normalise(r)) { corrupt.push({ id: r.id, reason: 'no CBSE School Code — add the result file again', record: r }); return; }
                    var k = r.kv.id + '|' + r.exam_year + '|' + r.class_level, cur = keep[k];
                    if (!cur) { keep[k] = r; return; }
                    if ((cur.uploaded_at || '') < (r.uploaded_at || '')) { superseded.push(cur); keep[k] = r; } else superseded.push(r);
                });
                var records = Object.keys(keep).map(function (k) { return keep[k]; });
                var latest = {};
                records.forEach(function (r) { if (!latest[r.kv.id] || latest[r.kv.id].exam_year < r.exam_year) latest[r.kv.id] = r; });
                var units = {};
                Object.keys(latest).forEach(function (id) {
                    var r = latest[id], code = r.kv.school_code, i = info[code] || {}, m = master[code] || {};
                    units[id] = { id: +id, school_code: code, cbse_school_code: code, kv_code: code, shift: r.kv.shift,
                        name: baseName(info, master, code, r.school_name) + SUFFIX[r.kv.shift],
                        base_name: baseName(info, master, code, r.school_name), file_name: clean(r.school_name),
                        state: clean(i.state) || clean(m.state), sponsoring_agency: clean(i.agency) };
                });
                records.forEach(function (r) { r.kv.name = units[r.kv.id].name; });
                var institutions = Object.keys(units).map(function (k) { return units[k]; })
                    .sort(function (a, b) { return a.name.localeCompare(b.name); });
                return { records: records, superseded: superseded, corrupt: corrupt, institutions: institutions,
                    info: info, two: two, master: master, region: cfg.region || null };
            });
    }

    function saveInfo(code, data) {
        return S.getSetting(INFO_KEY, {}).then(function (all) {
            all = all || {};
            var d = { name: clean(data.name), state: clean(data.state), agency: clean(data.agency) };
            if (d.name || d.state || d.agency) all[code] = d; else delete all[code];
            return S.setSetting(INFO_KEY, all);
        });
    }

    function setTwoShift(changes) {
        return S.getSetting(TWO_KEY, {}).then(function (all) {
            all = all || {};
            Object.keys(changes).forEach(function (code) { if (changes[code]) all[code] = true; else delete all[code]; });
            return S.setSetting(TWO_KEY, all);
        });
    }

    /* Slim copy of a record for the on-device engine (no file metadata it does not need). */
    function forEngine(r) {
        return { kv: r.kv, class_level: r.class_level, exam_year: r.exam_year, school_code: r.school_code,
            school_name: r.school_name, file_name: r.file_name, profile: r.profile };
    }

    /* Makes one Excel or PDF file on this device and saves it. The button shows a spinner; the buttons beside it wait. */
    function saveFile(btn, buttons, make) {
        return window.KVSLocal.whileBusy(btn, buttons, function () {
            return make().then(function (res) { window.KVSLocal.saveB64(res.file_b64, res.filename); return res; });
        });
    }

    window.KVSRegion = { load: load, saveFile: saveFile, kvKey: kvKey, normalise: normalise, baseName: baseName, saveInfo: saveInfo,
        setTwoShift: setTwoShift, forEngine: forEngine, suffix: SUFFIX, clean: clean };
})();
