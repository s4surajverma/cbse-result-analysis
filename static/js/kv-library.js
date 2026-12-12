/*
 * KV Results Library — manage up to five academic years of results stored
 * in this browser. Files are read and validated by the on-device engine and
 * are never sent to the server.
 */
(function () {
    'use strict';
    var cfg = window.KVS_CONFIG || {};
    var scope = cfg.scope;
    var kv = cfg.kv || {};
    var MAX_YEARS = 5;
    var esc = window.KVSLocal.esc;
    var S = window.KVSStore;
    var state = { records: [], corrupt: [], pending: null };
    var CLASS_LABEL = { CLASS_X: 'Class X', CLASS_XII: 'Class XII' };

    function $(id) { return document.getElementById(id); }

    function alertBox(msg, kind) {
        var el = $('libAlert');
        el.innerHTML = '<div class="alert-custom ' + (kind === 'error' ? 'alert-error' : '') + ' mb-3" role="status">' +
            '<i class="bi bi-' + (kind === 'error' ? 'exclamation-triangle' : 'check-circle') + ' me-2"></i>' + msg + '</div>';
        el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    function ayLabel(y) { y = parseInt(y, 10); return isNaN(y) ? '' : (y - 1) + '-' + String(y).slice(-2); }
    function fmtDate(iso) { try { return new Date(iso).toLocaleString(); } catch (e) { return iso || ''; } }

    function storedYears() {
        var ys = {};
        state.records.forEach(function (r) { ys[r.exam_year] = true; });
        return Object.keys(ys).sort().reverse();
    }

    function findRec(year, cls) {
        return state.records.find(function (r) { return r.exam_year === String(year) && r.class_level === cls; });
    }

    // ------------------------------------------------------------ listing
    function load() {
        return S.listKvYears(scope).then(function (res) {
            state.records = res.valid;
            state.corrupt = res.corrupt;
            renderTable();
            renderCapacity();
            if (state.pending) renderReview();
        }).catch(function (e) {
            $('libTable').innerHTML = '<div class="alert-custom alert-error">' + esc(e.message) + '</div>';
        });
    }

    function renderCapacity() {
        var n = storedYears().length;
        $('capText').textContent = n + ' / ' + MAX_YEARS;
        Array.prototype.forEach.call($('capMeter').children, function (s, i) { s.className = i < n ? 'used' : ''; });
        Promise.all([S.estimate(), S.isPersisted()]).then(function (r) {
            $('storageUsed').textContent = r[0] ? S.formatBytes(r[0].usage) + ' of ~' + S.formatBytes(r[0].quota) : 'Not reported by this browser';
            $('storagePersist').innerHTML = r[1] ? '<span class="status-pill ok">Yes</span>' :
                '<span class="status-pill pending" title="The browser may clear data under storage pressure">Not yet</span>';
        });
    }

    function cell(rec) {
        if (!rec) return '<span class="avail no"><i class="bi bi-dash-circle"></i>Not stored</span>';
        return '<span class="avail yes"><i class="bi bi-check-circle-fill"></i>' + rec.student_count + ' students</span>' +
            '<div class="small text-muted">' + esc(rec.file_name) + ' · ' + (rec.format_version === '2026' ? 'marks-only format' : 'marks + grades') +
            '<br>Saved ' + esc(fmtDate(rec.uploaded_at)) + '</div>' +
            '<div class="mt-1 d-flex gap-1 flex-wrap">' +
            '<button class="btn btn-outline-custom btn-sm" data-open="' + esc(rec.id) + '"><i class="bi bi-bar-chart-line me-1"></i>Analyse</button>' +
            '<button class="btn btn-danger-custom btn-sm" data-del="' + esc(rec.id) + '"><i class="bi bi-trash"></i></button></div>';
    }

    function renderTable() {
        var ys = storedYears();
        $('libSummary').textContent = ys.length ? ys.length + ' of ' + MAX_YEARS + ' academic years' : '';
        var h = '';
        if (!ys.length) {
            h = '<div class="empty-state py-4"><div class="empty-icon"><i class="bi bi-archive"></i></div><h3>No academic years stored yet</h3>' +
                '<p>Add the CBSE gazette (.txt) files for Class X and Class XII. Up to five academic years can be kept.</p></div>';
        } else {
            h = '<div class="table-responsive dataset-grid"><table class="table table-dark-custom mb-0"><thead><tr>' +
                '<th>Academic year</th><th>Class X</th><th>Class XII</th><th class="text-end">Year actions</th></tr></thead><tbody>';
            ys.forEach(function (y) {
                h += '<tr><td><div class="fw-semibold">' + esc(ayLabel(y)) + '</div><div class="small text-muted">Board exam ' + esc(y) + '</div></td>' +
                    '<td>' + cell(findRec(y, 'CLASS_X')) + '</td><td>' + cell(findRec(y, 'CLASS_XII')) + '</td>' +
                    '<td class="text-end"><button class="btn btn-outline-custom btn-sm mb-1" data-open-year="' + esc(y) + '"><i class="bi bi-box-arrow-up-right me-1"></i>Open year in single-year analysis</button><br>' +
                    '<button class="btn btn-danger-custom btn-sm" data-del-year="' + esc(y) + '"><i class="bi bi-trash me-1"></i>Delete academic year</button></td></tr>';
            });
            h += '</tbody></table></div>';
        }
        if (state.corrupt.length) {
            h += '<div class="alert-custom alert-error mt-3"><strong>Damaged records found</strong> — they are excluded from analysis.<ul class="msg-list err">' +
                state.corrupt.map(function (c) {
                    return '<li>' + esc(c.id || 'unknown record') + ': ' + esc(c.reason) +
                        (c.id ? ' <button class="btn btn-link btn-sm p-0 ms-2" data-del-raw="' + esc(c.id) + '">Remove</button>' : '') + '</li>';
                }).join('') + '</ul></div>';
        }
        $('libTable').innerHTML = h;
    }

    // ------------------------------------------------------------ upload
    function chooseFile(file) {
        state.pending = null;
        $('libReview').innerHTML = '';
        if (!file) return;
        $('libFileName').innerHTML = '<strong class="text-success"><i class="bi bi-file-earmark-text me-1"></i>' + esc(file.name) + '</strong>';
        if (!/\.txt$/i.test(file.name)) { reviewError(['Unsupported file type. Only CBSE gazette .txt files are accepted.']); return; }
        if (file.size > 15 * 1024 * 1024) { reviewError(['File is too large to be a CBSE gazette text file.']); return; }
        $('libReview').innerHTML = '<div class="small text-muted"><span class="spinner-border spinner-border-sm me-2"></span>Reading the file on this device…</div>';
        var off = window.KVSEngine.onProgress(function (st) {
            var r = $('libReview'); if (r && r.querySelector('.spinner-border')) r.querySelector('.small').lastChild.textContent = st;
        });
        file.arrayBuffer().then(function (buf) {
            return S.hashBytes(buf.slice(0)).then(function (hash) {
                return window.KVSEngine.call('inspect_gazette', { filename: file.name }, { file: buf }).then(function (res) {
                    off();
                    if (!res.ok) { reviewError(res.errors, res.warnings); return; }
                    var schools = res.schools || [];
                    state.pending = {
                        file_name: file.name, hash: hash, res: res,
                        cls: res.class_level, year: res.exam_year || '',
                        school: schools.length ? schools[0].school_code : '',
                        confirmKv: false, confirmYear: false, confirmClass: res.class_source === 'header', confirmReplace: false
                    };
                    renderReview();
                });
            });
        }).catch(function (e) { off(); reviewError([e.message || String(e)]); });
    }

    function reviewError(errors, warnings) {
        $('libReview').innerHTML = '<div class="alert-custom alert-error"><strong>This file was not accepted.</strong> Nothing was stored.' +
            '<ul class="msg-list err">' + (errors || []).map(function (e) { return '<li>' + esc(e) + '</li>'; }).join('') + '</ul>' +
            ((warnings || []).length ? '<ul class="msg-list warn">' + warnings.map(function (w) { return '<li>' + esc(w) + '</li>'; }).join('') + '</ul>' : '') +
            '</div>';
    }

    function assessPending() {
        var p = state.pending, res = p.res, issues = [], blockers = [], needs = [];
        var school = (res.schools || []).find(function (s) { return s.school_code === p.school; }) || {};
        // institutional association — CBSE School Code is NOT the KV Code
        var mapped = kv.cbse_school_code || '';
        var assoc;
        if (mapped) {
            if (school.school_code === mapped) assoc = { ok: true, text: 'The file’s CBSE School Code ' + mapped + ' matches the code mapped to your Vidyalaya.' };
            else {
                assoc = { ok: false, text: 'This file is for CBSE School Code ' + (school.school_code || 'unknown') + ', but your Vidyalaya is mapped to CBSE School Code ' + mapped + '.' };
                blockers.push('The file belongs to a different school and cannot be stored in your library.');
            }
        } else {
            assoc = { ok: null, text: p.confirmedCode ? (school.school_code === p.confirmedCode ?
                'Matches the CBSE School Code you confirmed earlier (' + p.confirmedCode + ').' :
                'Different from the CBSE School Code you confirmed earlier (' + p.confirmedCode + '). Check that this is your Vidyalaya’s file.') :
                'Your Vidyalaya has no CBSE School Code mapped yet. Confirm that this file belongs to your Vidyalaya.' };
            needs.push('confirmKv');
        }
        if (!/^\d{4}$/.test(String(p.year))) blockers.push('Select the examination year.');
        if (res.exam_year && String(p.year) !== String(res.exam_year)) needs.push('confirmYear');
        if (res.class_source !== 'header') needs.push('confirmClass');
        if (!p.cls) blockers.push('Select the class.');
        var existing = findRec(p.year, p.cls);
        var dupSame = existing && existing.file_hash === p.hash && existing.school_code === p.school;
        if (existing) needs.push('confirmReplace');
        var isNewYear = storedYears().indexOf(String(p.year)) < 0;
        if (isNewYear && storedYears().length >= MAX_YEARS) {
            blockers.push('Five academic years are already stored. Delete an academic year before adding another.');
        }
        return { school: school, assoc: assoc, blockers: blockers, needs: needs, existing: existing, dupSame: dupSame, issues: issues };
    }

    function renderReview() {
        var p = state.pending;
        if (!p) return;
        S.getSetting(scope + '|confirmed_school_code', '').then(function (code) {
            p.confirmedCode = code;
            drawReview();
        });
    }

    function drawReview() {
        var p = state.pending, res = p.res, a = assessPending();
        // From next year (device clock) back to 2015 — widened so the file's / selected year is always listed
        var sel = parseInt(p.year, 10), top = new Date().getFullYear() + 1, low = 2015, yearOpts = '';
        if (!isNaN(sel)) { top = Math.max(top, sel); low = Math.min(low, sel); }
        for (var y = top; y >= low; y--) yearOpts += '<option value="' + y + '"' + (String(y) === String(p.year) ? ' selected' : '') + '>' + ayLabel(y) + ' (exam ' + y + ')</option>';
        var counts = res.status_counts || {};
        var h = '<div class="border rounded-3 p-3">' +
            '<div class="row g-2 small">' +
            '<div class="col-sm-6"><label class="form-label-custom">Class</label><select class="form-select form-select-sm" id="rvClass">' +
            ['CLASS_X', 'CLASS_XII'].map(function (c) { return '<option value="' + c + '"' + (c === p.cls ? ' selected' : '') + '>' + CLASS_LABEL[c] + '</option>'; }).join('') +
            '</select><div class="text-muted mt-1">' + (res.class_source === 'header' ? 'Detected from the file header.' : 'Detected from subject codes — please confirm.') + '</div></div>' +
            '<div class="col-sm-6"><label class="form-label-custom">Academic year</label><select class="form-select form-select-sm" id="rvYear"><option value="">Select…</option>' + yearOpts + '</select>' +
            '<div class="text-muted mt-1">' + (res.exam_year ? 'File header: examination ' + esc(res.exam_year) + '.' : 'Year not found in the file.') + '</div></div>' +
            '</div>';
        if ((res.schools || []).length > 1) {
            h += '<div class="mt-2 small"><label class="form-label-custom">This file contains ' + res.schools.length + ' schools. Choose your Vidyalaya’s records:</label>' +
                '<select class="form-select form-select-sm" id="rvSchool">' + res.schools.map(function (s) {
                    return '<option value="' + esc(s.school_code) + '"' + (s.school_code === p.school ? ' selected' : '') + '>CBSE School Code ' +
                        esc(s.school_code) + ' — ' + esc(s.school_name) + ' (' + s.count + ' students)</option>';
                }).join('') + '</select></div>';
        }
        h += '<div class="kv-row mt-2"><span class="k">From the file</span><span class="v">CBSE School Code ' + esc(a.school.school_code || '—') + ' · ' + esc(a.school.school_name || '') + '</span></div>' +
            '<div class="kv-row"><span class="k">Your registered Vidyalaya</span><span class="v">' + esc(kv.name || '') + ' · KV Code ' + esc(kv.kv_code || '') + '</span></div>' +
            '<div class="kv-row"><span class="k">Students</span><span class="v">' + (a.school.count || 0) + ' · ' + Object.keys(counts).map(function (k) { return esc(k) + ' ' + counts[k]; }).join(', ') + '</span></div>' +
            '<div class="small mt-2 ' + (a.assoc.ok === false ? 'text-danger' : a.assoc.ok ? 'text-success' : 'text-warning') + '"><i class="bi bi-' +
            (a.assoc.ok === false ? 'x-circle' : a.assoc.ok ? 'check-circle' : 'info-circle') + ' me-1"></i>' + esc(a.assoc.text) + '</div>';
        if ((res.warnings || []).length) h += '<ul class="msg-list warn">' + res.warnings.map(function (w) { return '<li>' + esc(w) + '</li>'; }).join('') + '</ul>';
        if (a.existing) {
            h += '<div class="alert-custom mt-2 small"><i class="bi bi-files me-1"></i>' + (a.dupSame ? 'This exact file is already stored for ' : 'A dataset is already stored for ') +
                esc(ayLabel(p.year)) + ' ' + CLASS_LABEL[p.cls] + ' (' + esc(a.existing.file_name) + ', ' + a.existing.student_count + ' students, saved ' + esc(fmtDate(a.existing.uploaded_at)) + ').</div>';
        }
        if (a.blockers.length) h += '<ul class="msg-list err mt-2">' + a.blockers.map(function (b) { return '<li>' + esc(b) + '</li>'; }).join('') + '</ul>';
        function cb(key, label) {
            return a.needs.indexOf(key) < 0 ? '' : '<div class="form-check mt-2 small"><input class="form-check-input" type="checkbox" id="rv_' + key + '"' + (p[key] ? ' checked' : '') +
                '><label class="form-check-label" for="rv_' + key + '">' + label + '</label></div>';
        }
        h += cb('confirmKv', 'I confirm this result file belongs to <strong>' + esc(kv.name || '') + '</strong> (registered KV Code ' + esc(kv.kv_code || '') + ').');
        h += cb('confirmYear', 'The file header says ' + esc(res.exam_year) + '. I confirm it should be stored as ' + esc(ayLabel(p.year)) + '.');
        h += cb('confirmClass', 'I confirm this is the ' + CLASS_LABEL[p.cls] + ' result file.');
        h += cb('confirmReplace', a.dupSame ? 'Store it again anyway (replaces the stored copy).' : 'Replace the existing ' + CLASS_LABEL[p.cls] + ' dataset for ' + esc(ayLabel(p.year)) + '.');
        var ready = !a.blockers.length && a.needs.every(function (k) { return p[k]; });
        h += '<div class="d-flex gap-2 mt-3"><button class="btn btn-primary-custom" id="rvSave"' + (ready ? '' : ' disabled') + '><i class="bi bi-save me-1"></i>Save to library</button>' +
            '<button class="btn btn-outline-custom" id="rvCancel">Cancel</button></div></div>';
        $('libReview').innerHTML = h;
        $('rvClass').onchange = function (e) { p.cls = e.target.value; p.confirmReplace = false; drawReview(); };
        $('rvYear').onchange = function (e) { p.year = e.target.value; p.confirmReplace = false; p.confirmYear = false; drawReview(); };
        if ($('rvSchool')) $('rvSchool').onchange = function (e) { p.school = e.target.value; drawReview(); };
        ['confirmKv', 'confirmYear', 'confirmClass', 'confirmReplace'].forEach(function (k) {
            var el = $('rv_' + k); if (el) el.onchange = function () { p[k] = el.checked; drawReview(); };
        });
        $('rvCancel').onclick = function () { state.pending = null; $('libReview').innerHTML = ''; $('libFile').value = ''; resetDrop(); };
        $('rvSave').onclick = function () { save(a); };
    }

    function resetDrop() { $('libFileName').textContent = 'Click or drag & drop a CBSE gazette .txt file'; }

    function save(a) {
        var p = state.pending, res = p.res;
        var students = res.students.filter(function (s) { return (s.school_code || '') === (p.school || ''); });
        var rec = {
            id: S.kvYearId(scope, p.year, p.cls), scope: scope, schema: S.SCHEMA,
            exam_year: String(p.year), academic_year: ayLabel(p.year), class_level: p.cls,
            kv: { id: kv.id, kv_code: kv.kv_code, name: kv.name },
            school_code: p.school, school_name: a.school.school_name || '', format_version: res.format_version || '',
            file_name: p.file_name, file_hash: p.hash, student_count: students.length, uploaded_at: new Date().toISOString(),
            warnings: res.warnings || [], status_counts: res.status_counts || {}, students: students
        };
        $('rvSave').disabled = true;
        S.putKvYear(rec).then(function () {
            var tasks = [S.persist()];
            if (!kv.cbse_school_code && p.school) tasks.push(S.setSetting(scope + '|confirmed_school_code', p.school));
            return Promise.all(tasks);
        }).then(function () {
            state.pending = null;
            $('libReview').innerHTML = '';
            $('libFile').value = '';
            resetDrop();
            alertBox('Saved ' + CLASS_LABEL[rec.class_level] + ' ' + esc(rec.academic_year) + ' (' + rec.student_count + ' students) to your library on this device.');
            return load();
        }).catch(function (e) {
            $('rvSave').disabled = false;
            alertBox(esc(e.message) + ' Your existing datasets were not changed.', 'error');
        });
    }

    // ------------------------------------------------------------ actions
    function openInAnalysis(recs) {
        return S.getWorkspace(scope).then(function (ws) {
            var data = ws.corrupt ? {} : Object.assign({}, ws.data);
            if ((data.CLASS_X || data.CLASS_XII) && !confirm('This replaces the results currently open in single-year analysis on this device. Continue?')) return;
            delete data.CLASS_X; delete data.CLASS_XII; delete data.meta;
            recs.forEach(function (r) {
                data[r.class_level] = r.students;
                data.meta = { school_name: r.school_name, exam_year: r.exam_year, school_code: r.school_code, format_version: r.format_version || '2025' };
            });
            return S.saveWorkspace(scope, data).then(function () {
                location.href = '/analysis/' + recs[0].class_level;
            });
        }).catch(function (e) { alertBox(esc(e.message), 'error'); });
    }

    document.addEventListener('click', function (e) {
        var t = e.target.closest('button');
        if (!t) return;
        var id;
        if ((id = t.getAttribute('data-open'))) {
            var r = state.records.find(function (x) { return x.id === id; });
            if (r) openInAnalysis([r]);
        } else if ((id = t.getAttribute('data-open-year'))) {
            openInAnalysis(state.records.filter(function (x) { return x.exam_year === id; }));
        } else if ((id = t.getAttribute('data-del'))) {
            var rec = state.records.find(function (x) { return x.id === id; });
            if (rec && confirm('Delete the ' + CLASS_LABEL[rec.class_level] + ' dataset for ' + rec.academic_year + ' from this device? This cannot be undone.')) {
                S.deleteKvYear(id).then(function () { alertBox('Deleted ' + CLASS_LABEL[rec.class_level] + ' ' + esc(rec.academic_year) + '.'); load(); });
            }
        } else if ((id = t.getAttribute('data-del-year'))) {
            if (confirm('Delete all stored data (Class X and Class XII) for ' + ayLabel(id) + ' from this device? This cannot be undone.')) {
                var ids = state.records.filter(function (x) { return x.exam_year === id; }).map(function (x) { return x.id; });
                Promise.all(ids.map(S.deleteKvYear)).then(function () { alertBox('Deleted academic year ' + esc(ayLabel(id)) + '.'); load(); });
            }
        } else if ((id = t.getAttribute('data-del-raw'))) {
            S.deleteRaw('kv_years', id).then(load);
        }
    });

    // ------------------------------------------------------ backup/restore
    $('backupBtn').addEventListener('click', function () {
        S.makeBackup(scope, 'kv').then(function (b) {
            if (!b.records.length) { alertBox('There is nothing to back up yet.', 'error'); return; }
            window.KVSLocal.saveBlob(new Blob([JSON.stringify(b)], { type: 'application/json' }),
                'kvs-results-library-' + (kv.kv_code || 'kv') + '-' + new Date().toISOString().slice(0, 10) + '.json');
            alertBox('Backup downloaded. It contains student-level results — keep it secure.');
        });
    });

    $('restoreInput').addEventListener('change', function (e) {
        var f = e.target.files[0];
        e.target.value = '';
        if (!f) return;
        f.text().then(function (txt) {
            var obj;
            try { obj = JSON.parse(txt); } catch (x) { throw new Error('The backup file is not valid JSON.'); }
            var r = S.readBackup(scope, 'kv', obj);
            if (r.errors.length) throw new Error(r.errors.slice(0, 5).join(' '));
            var foreign = r.records.filter(function (x) { return x.kv.id !== kv.id; });
            if (foreign.length) throw new Error('This backup belongs to a different Vidyalaya and cannot be restored into this account.');
            var years = {};
            storedYears().forEach(function (y) { years[y] = true; });
            r.records.forEach(function (x) { years[x.exam_year] = true; });
            if (Object.keys(years).length > MAX_YEARS) throw new Error('Restoring would exceed five academic years. Delete some years first.');
            var overlap = r.records.filter(function (x) { return findRec(x.exam_year, x.class_level); }).length;
            if (!confirm('Restore ' + r.records.length + ' dataset(s)' + (overlap ? ', replacing ' + overlap + ' stored dataset(s)' : '') + '?')) return null;
            return S.putMany('kv_years', r.records).then(function () { alertBox('Restored ' + r.records.length + ' dataset(s).'); return load(); });
        }).catch(function (err) { alertBox(esc(err.message), 'error'); });
    });

    // ------------------------------------------------------------- wiring
    var drop = $('libDrop'), input = $('libFile');
    drop.addEventListener('click', function () { input.click(); });
    input.addEventListener('click', function (e) { e.stopPropagation(); });
    input.addEventListener('change', function () { chooseFile(input.files[0]); });
    drop.addEventListener('dragover', function (e) { e.preventDefault(); drop.classList.add('dragover'); });
    drop.addEventListener('dragleave', function (e) { e.preventDefault(); drop.classList.remove('dragover'); });
    drop.addEventListener('drop', function (e) { e.preventDefault(); drop.classList.remove('dragover'); chooseFile(e.dataTransfer.files[0]); });

    load();
})();
