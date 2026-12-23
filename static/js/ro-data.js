/*
 * Regional Data — the Regional Office adds the CBSE result files of the KVs of
 * its region. Each school is identified by the CBSE School Code and name printed
 * in the file (no KV master list or KV registration needed).
 *
 * Files are processed by the on-device engine, which returns KV-level aggregate
 * profiles plus the honours lists (students with 90% or more, all-A1 students
 * and subject toppers). Other student records never leave the engine and
 * nothing is uploaded to the server.
 *
 * Two-shift Vidyalayas: the RO downloads a shift-mapping workbook (prepared on
 * this device from the result file), the KV enters each student's shift, and the
 * returned workbook is added with the result file — the school is then stored
 * as two units, (S1) and (S2). The roll-number → shift mapping is held in memory
 * only while the files are processed; it is never stored.
 */
(function () {
    'use strict';
    var cfg = window.KVS_CONFIG || {}, scope = cfg.scope;
    var S = window.KVSStore, E = window.KVSEngine, R = window.KVSRegion, L = window.KVSLocal, esc = L.esc;
    var CLASS_LABEL = { CLASS_X: 'Class X', CLASS_XII: 'Class XII' };
    var data = { records: [], institutions: [], info: {}, two: {}, master: {}, corrupt: [], superseded: [] };
    var otherRegion = {}, queue = [], waitingMaps = [], seq = 0, processing = false, editing = null, announce = false;

    function $(id) { return document.getElementById(id); }
    function ay(y) { y = parseInt(y, 10); return isNaN(y) ? '' : (y - 1) + '-' + String(y).slice(-2); }
    function fmtDate(iso) { try { return new Date(iso).toLocaleDateString(); } catch (e) { return ''; } }

    function alertBox(msg, kind) {
        $('roAlert').innerHTML = '<div class="alert-custom ' + (kind === 'error' ? 'alert-error' : '') + ' mb-3" role="status"><i class="bi bi-' +
            (kind === 'error' ? 'exclamation-triangle' : 'check-circle') + ' me-2"></i><span>' + msg + '</span></div>';
        $('roAlert').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    // --------------------------------------------------------------- load
    function loadAll() {
        return Promise.all([
            R.load(),
            fetch('/api/ro/school-code-directory', { credentials: 'same-origin' }).then(function (r) { return r.ok ? r.json() : {}; }).catch(function () { return {}; })
        ]).then(function (res) {
            data = res[0];
            otherRegion = res[1] || {};
            // older copies of the same school, year and class (e.g. saved before identification by school code) are removed
            var cleanup = data.superseded.length ? S.deleteRoDatasets(data.superseded.map(function (r) { return r.id; })) : null;
            $('stKvs').textContent = data.institutions.length;
            renderStored();
            renderStorage();
            if (queue.length) renderQueue();
            return cleanup;
        }).catch(function (e) { alertBox(esc(e.message), 'error'); });
    }

    function renderStorage() {
        $('stCount').textContent = data.records.length + (data.corrupt.length ? ' (+' + data.corrupt.length + ' damaged)' : '');
        Promise.all([S.estimate(), S.isPersisted()]).then(function (r) {
            $('stUsed').textContent = r[0] ? S.formatBytes(r[0].usage) + ' of ~' + S.formatBytes(r[0].quota) : 'Not reported';
            $('stPersist').innerHTML = r[1] ? '<span class="status-pill ok">Yes</span>' : '<span class="status-pill pending">Not yet</span>';
        });
    }

    function storedFor(code, year, cls) {
        return data.records.filter(function (r) { return r.kv.school_code === code && r.exam_year === String(year) && r.class_level === cls; });
    }

    // ------------------------------------------------------------- stored
    function renderStored() {
        var years = {};
        data.records.forEach(function (r) { years[r.exam_year] = true; });
        var list = Object.keys(years).sort().reverse();
        var sel = $('stYear'), prev = sel.value;
        sel.innerHTML = list.length ? list.map(function (y) { return '<option value="' + y + '">' + ay(y) + ' (exam ' + y + ')</option>'; }).join('') : '<option value="">No data</option>';
        if (prev && years[prev]) sel.value = prev;
        $('stDelYear').disabled = !list.length;
        var y = sel.value;
        if (!y) {
            $('stCoverage').textContent = '';
            $('roStored').innerHTML = '<div class="empty-state py-4"><div class="empty-icon"><i class="bi bi-hdd-stack"></i></div><h3>No datasets stored yet</h3>' +
                '<p>Add the result files of the KVs in your region above.</p></div>' + corruptHtml();
            return;
        }
        function rec(id, cls) { return data.records.find(function (r) { return r.kv.id === id && r.exam_year === y && r.class_level === cls; }); }
        var cov = ['CLASS_X', 'CLASS_XII'].map(function (c) {
            var n = data.institutions.filter(function (i) { return rec(i.id, c); }).length;
            return '<strong>' + CLASS_LABEL[c] + '</strong>: ' + n + ' KV' + (n === 1 ? '' : 's');
        });
        $('stCoverage').innerHTML = 'Data for ' + ay(y) + ' — ' + cov.join(' · ') + ' <span class="text-muted">(' + data.institutions.length +
            ' KV' + (data.institutions.length === 1 ? '' : 's') + ' known from all stored files)</span>';
        function cell(r) {
            if (!r) return '<span class="avail no"><i class="bi bi-dash-circle"></i>No data</span>';
            return '<span class="avail yes"><i class="bi bi-check-circle-fill"></i>' + r.student_count + ' students</span>' +
                '<div class="small text-muted text-truncate" style="max-width:220px" title="' + esc(r.file_name) + '">' + esc(r.file_name) + ' · ' + fmtDate(r.uploaded_at) + '</div>' +
                '<button class="btn btn-link btn-sm p-0 text-danger" data-del="' + esc(r.id) + '"><i class="bi bi-trash me-1"></i>Delete</button>';
        }
        var h = '<div class="matrix-wrap dataset-grid" style="max-height:65vh"><table class="table table-dark-custom mb-0"><thead><tr>' +
            '<th class="sticky-col">Kendriya Vidyalaya</th><th>CBSE School Code</th><th>State</th><th>Class X</th><th>Class XII</th></tr></thead><tbody>';
        var editShown = false;
        data.institutions.forEach(function (i) {
            var nameNote = i.file_name && i.file_name !== i.base_name ? '<div class="small text-muted text-truncate" style="max-width:300px" title="' + esc(i.file_name) + '">In file: ' + esc(i.file_name) + '</div>' : '';
            h += '<tr><td class="sticky-col"><div class="fw-semibold">' + esc(i.name) + ' <button class="btn btn-link btn-sm p-0 ms-1" data-edit="' + esc(i.school_code) +
                '" title="Edit name, state and sponsoring agency" aria-label="Edit details of ' + esc(i.name) + '"><i class="bi bi-pencil-square"></i></button></div>' + nameNote + '</td><td>' + esc(i.school_code) +
                (i.shift ? ' <span class="badge bg-secondary">Shift ' + i.shift + '</span>' : '') + '</td><td>' + esc(i.state || '—') +
                (i.sponsoring_agency ? '<div class="small text-muted">' + esc(i.sponsoring_agency) + '</div>' : '') + '</td><td>' +
                cell(rec(i.id, 'CLASS_X')) + '</td><td>' + cell(rec(i.id, 'CLASS_XII')) + '</td></tr>';
            if (editing === i.school_code && !editShown) { h += editRow(i); editShown = true; }
        });
        h += '</tbody></table></div>';
        $('roStored').innerHTML = h + corruptHtml();
    }

    function editRow(i) {
        var cur = data.info[i.school_code] || {};
        return '<tr class="table-active"><td colspan="5"><div class="row g-2 align-items-end">' +
            '<div class="col-md-5"><label class="form-label-custom" for="eiName">Name shown in reports' + (i.shift ? ' (S1 / S2 added automatically)' : '') + '</label>' +
            '<input class="form-control form-control-sm" id="eiName" maxlength="120" value="' + esc(cur.name || i.base_name) + '"></div>' +
            '<div class="col-md-3"><label class="form-label-custom" for="eiState">State</label><input class="form-control form-control-sm" id="eiState" maxlength="60" value="' + esc(cur.state || i.state || '') + '"></div>' +
            '<div class="col-md-2"><label class="form-label-custom" for="eiAgency">Sponsoring agency</label><input class="form-control form-control-sm" id="eiAgency" maxlength="40" list="eiAgencies" value="' + esc(cur.agency || '') + '">' +
            '<datalist id="eiAgencies"><option>CIVIL</option><option>DEFENCE</option><option>PROJECT</option><option>IHL</option></datalist></div>' +
            '<div class="col-md-2 d-flex gap-1"><button class="btn btn-primary-custom btn-sm" data-save-info="' + esc(i.school_code) + '">Save</button>' +
            '<button class="btn btn-outline-custom btn-sm" data-reset-info="' + esc(i.school_code) + '" title="Use the name from the result file">Reset</button></div>' +
            '</div><div class="small text-muted mt-1">Applies to every year of CBSE School Code ' + esc(i.school_code) + '. Name in the result file: ' + esc(i.file_name || '—') + '.</div></td></tr>';
    }

    function corruptHtml() {
        if (!data.corrupt.length) return '';
        return '<div class="alert-custom alert-error mt-3 small"><strong>Damaged records</strong> (excluded from analysis):<ul class="msg-list err">' +
            data.corrupt.map(function (c) { return '<li>' + esc(c.id || 'unknown') + ': ' + esc(c.reason) + (c.id ? ' <button class="btn btn-link btn-sm p-0 ms-2" data-del-raw="' + esc(c.id) + '">Remove</button>' : '') + '</li>'; }).join('') + '</ul></div>';
    }

    // -------------------------------------------------------------- queue
    function addFiles(fileList) {
        var files = Array.prototype.slice.call(fileList || []);
        if (!files.length) return;
        var maps = [];
        files.forEach(function (f) {
            if (/\.xlsx$/i.test(f.name)) { maps.push(f); return; }
            var entry = { id: ++seq, name: f.name, size: f.size, status: 'pending', errors: [], warnings: [], rows: [], file: f };
            if (!/\.txt$/i.test(f.name)) { entry.status = 'error'; entry.errors.push('Unsupported file type. Add CBSE gazette .txt files (and filled shift-mapping .xlsx files).'); }
            else if (f.size > 15 * 1024 * 1024) { entry.status = 'error'; entry.errors.push('File is too large to be a CBSE gazette.'); }
            queue.push(entry);
        });
        $('roQueueCard').hidden = !queue.length && !maps.length;
        $('roAlert').innerHTML = '';
        announce = files.length > maps.length;
        renderQueue();
        if (announce) showQueue();      // the list is below the upload box: bring progress and result into view
        pump();
        maps.forEach(function (f) { readMapFile(f, null); });
    }

    function showQueue() { $('roQueueCard').scrollIntoView({ behavior: 'smooth', block: 'start' }); }

    /* What happened to the added files and what to do next, above the list */
    function renderNote(ready) {
        function files(n) { return n + ' file' + (n === 1 ? '' : 's'); }
        var total = queue.length, errs = queue.filter(function (q) { return q.status === 'error'; }).length;
        var ok = queue.filter(function (q) { return q.status === 'ready'; }).length, waiting = allRows().length - ready, head;
        $('qNote').hidden = !total;
        $('qBar').hidden = !processing;
        $('qNote').classList.toggle('alert-error', !processing && errs > 0 && !ok);
        if (processing) {
            head = 'Reading file ' + Math.min(ok + errs + 1, total) + ' of ' + total + '…';
            $('qBar').firstElementChild.style.width = Math.round(100 * (ok + errs) / total) + '%';
        } else {
            head = (ok ? files(ok) + ' read successfully' : '') + (errs ? (ok ? ', ' : '') + files(errs) + ' could not be read (reason shown below)' : '') + '.';
            if (ready) head += ' Not saved yet: click “Save ' + ready + ' ready”.';
            if (waiting) head += ' ' + waiting + ' school' + (waiting === 1 ? ' needs' : 's need') + ' your attention below.';
        }
        $('qHead').textContent = head;
    }

    function pump() {
        if (processing) return;
        var next = queue.find(function (q) { return q.status === 'pending'; });
        if (!next) {
            renderQueue();
            if (announce) { announce = false; showQueue(); }
            return;
        }
        processing = true;
        $('qProgress').textContent = 'Files are read on this device. Nothing is uploaded.';
        next.status = 'processing';
        renderQueue();
        var maps = {};
        (next.rows || []).forEach(function (r) {
            if (r.shiftMode === 'two' && r.map) maps[r.school_code] = { map: r.map, blank_as: r.blankAs || null };
        });
        var bufP = next.buf ? Promise.resolve(next.buf) : next.file.arrayBuffer();
        bufP.then(function (buf) {
            next.buf = buf;
            return (next.hash ? Promise.resolve(next.hash) : S.hashBytes(buf.slice(0))).then(function (h) {
                next.hash = h;
                return E.call('ro_process_file', { filename: next.name, class_level: next.classOverride || null, shift_maps: maps }, { file: buf.slice(0) });
            });
        }).then(function (res) {
            next.errors = res.errors || [];
            next.warnings = res.warnings || [];
            if (!res.ok) { next.status = 'error'; next.rows = []; return; }
            next.result = res;
            next.status = 'ready';
            var old = {};
            (next.rows || []).forEach(function (r) { old[r.school_code] = r; });
            next.rows = res.schools.map(function (s) {
                var base = old[s.school_code] || { shiftMode: data.two[s.school_code] ? 'two' : 'single', year: res.exam_year || '', yearOk: false,
                    classOk: res.class_source === 'header', replaceOk: false, regionOk: false, map: null, blankAs: null };
                return Object.assign(base, { fileId: next.id, school_code: s.school_code, school_name: s.school_name, count: s.count,
                    status_counts: s.status_counts, profile: s.profile, cls: res.class_level, report: s.shift_report, parts: s.parts || [] });
            });
            attachWaiting(next);
        }).catch(function (e) {
            next.status = 'error';
            next.errors = [e.message || String(e)];
        }).then(function () {
            delete next.file;
            processing = false;
            renderQueue();
            pump();
        });
    }

    function queueSummary() {
        var rows = allRows();
        var ready = rows.filter(function (r) { return rowState(r).ready; }).length;
        var errs = queue.filter(function (q) { return q.status === 'error'; }).length;
        return queue.length + ' file(s) · ' + rows.length + ' school(s) found · ' + ready + ' ready to save' + (errs ? ' · ' + errs + ' file(s) rejected' : '');
    }

    function allRows() {
        var out = [];
        queue.forEach(function (q) { (q.rows || []).forEach(function (r) { out.push(r); }); });
        return out;
    }
    function fileOf(r) { return queue.find(function (x) { return x.id === r.fileId; }) || {}; }
    function displayName(r) { return R.baseName(data.info, data.master, r.school_code, r.school_name); }

    function rowState(r) {
        var blockers = [], needs = [], q = fileOf(r), res = q.result || {};
        if (!/^\d{3,10}$/.test(String(r.school_code || ''))) blockers.push('The file does not show a CBSE School Code for this school, so it cannot be identified.');
        if (!/^\d{4}$/.test(String(r.year))) blockers.push('Select the academic year.');
        if (res.exam_year && String(r.year) !== String(res.exam_year)) needs.push('yearOk');
        if (res.class_source !== 'header') needs.push('classOk');
        var dupes = allRows().filter(function (o) { return o !== r && o.school_code === r.school_code && String(o.year) === String(r.year) && o.cls === r.cls; });
        if (dupes.length) blockers.push('Another file in this list has the same school, year and class — remove one of them.');
        if (r.shiftMode === 'two') {
            var rep = r.report || {};
            if (!r.map) blockers.push('Add the filled shift-mapping file for this school, or choose “Single shift” for now.');
            else if (rep.error) blockers.push(rep.error);
            else if (rep.needs_blank) blockers.push(rep.unmapped + ' student(s) have no shift in the mapping file — choose how to count them below.');
            else if (rep.single) blockers.push('Every student is in Shift ' + rep.single + ' — choose “Single shift” to store the school as one unit.');
            else if (!r.parts.length) blockers.push('Applying the shift mapping…');
        }
        var existing = /^\d{4}$/.test(String(r.year)) ? storedFor(r.school_code, r.year, r.cls) : [];
        if (existing.length) needs.push('replaceOk');
        if (otherRegion[r.school_code]) needs.push('regionOk');
        var ready = !blockers.length && needs.every(function (k) { return r[k]; });
        return { blockers: blockers, needs: needs, existing: existing, ready: ready };
    }

    function yearOptions(sel) {
        // From next year (device clock) back to 2015 — widened so the file's / selected year is always listed
        var h = '<option value="">Year…</option>', s = parseInt(sel, 10), top = new Date().getFullYear() + 1, low = 2015;
        if (!isNaN(s)) { top = Math.max(top, s); low = Math.min(low, s); }
        for (var y = top; y >= low; y--) h += '<option value="' + y + '"' + (String(y) === String(sel) ? ' selected' : '') + '>' + ay(y) + '</option>';
        return h;
    }

    function shiftHtml(r, ref) {
        var h = '<div class="d-flex flex-wrap gap-2 align-items-center mt-2">' +
            '<select class="form-select form-select-sm w-auto" data-shift-for="' + ref + '" aria-label="Shifts">' +
            '<option value="single"' + (r.shiftMode !== 'two' ? ' selected' : '') + '>Single shift (whole school)</option>' +
            '<option value="two"' + (r.shiftMode === 'two' ? ' selected' : '') + '>Two shifts — split into S1 / S2</option></select>';
        if (r.shiftMode === 'two') {
            h += '<button class="btn btn-outline-custom btn-sm" data-tmpl="' + ref + '"><i class="bi bi-file-earmark-arrow-down me-1"></i>Download mapping file</button>' +
                '<label class="btn btn-outline-custom btn-sm mb-0"><i class="bi bi-file-earmark-arrow-up me-1"></i>Add filled mapping file' +
                '<input type="file" accept=".xlsx" hidden data-map-for="' + ref + '"></label>';
        }
        h += '</div>';
        if (r.shiftMode !== 'two') return h;
        var rep = r.report || {};
        if (r.mapError) h += '<div class="small text-danger mt-1"><i class="bi bi-x-circle me-1"></i>' + esc(r.mapError) + '</div>';
        if (!r.map) {
            h += '<div class="small text-muted mt-1">Send the mapping file to the KV; when it comes back, add it here (or drop it together with this result file).</div>';
            return h;
        }
        h += '<div class="small mt-1"><i class="bi bi-file-earmark-check me-1 text-success"></i>' + esc(r.mapName) +
            (r.parts.length ? ' — <strong>S1: ' + r.parts[0].count + '</strong> · <strong>S2: ' + r.parts[1].count + '</strong> of ' + r.count + ' students' : '') +
            (rep.extra ? ' <span class="text-warning">· ' + rep.extra + ' roll number(s) in the mapping are not in this result</span>' : '') + '</div>';
        (r.mapWarnings || []).forEach(function (w) { h += '<div class="small text-warning">' + esc(w) + '</div>'; });
        if (rep.needs_blank || r.blankAs) {
            h += '<div class="small mt-1">' + (rep.needs_blank ? esc(rep.unmapped + ' student(s) without a shift') : 'Students without a shift') +
                (rep.unmapped_rolls && rep.unmapped_rolls.length ? ' <span class="text-muted">(e.g. ' + esc(rep.unmapped_rolls.slice(0, 5).join(', ')) + ')</span>' : '') +
                ': <label class="ms-1"><input type="radio" name="ba' + ref + '" data-blank="' + ref + '" value="1"' + (r.blankAs === 1 ? ' checked' : '') + '> count as Shift-1</label>' +
                '<label class="ms-2"><input type="radio" name="ba' + ref + '" data-blank="' + ref + '" value="2"' + (r.blankAs === 2 ? ' checked' : '') + '> count as Shift-2</label>' +
                ' <span class="text-muted">— or ask the KV to complete the file.</span></div>';
        }
        return h;
    }

    function renderQueue() {
        var h = '';
        queue.forEach(function (q) {
            var pill = { pending: '<span class="status-pill pending">Waiting</span>', processing: '<span class="status-pill info"><span class="spinner-border spinner-border-sm me-1"></span>Processing</span>',
                ready: '<span class="status-pill ok">Read</span>', error: '<span class="status-pill err">Rejected</span>' }[q.status];
            h += '<div class="fq-row" data-file="' + q.id + '"><div><div class="fq-name"><i class="bi bi-file-earmark-text me-1"></i>' + esc(q.name) + '</div>' +
                '<div class="fq-meta">' + S.formatBytes(q.size) + (q.result ? ' · ' + CLASS_LABEL[q.result.class_level] + ' · exam ' + esc(q.result.exam_year || '?') + ' · ' + q.rows.length + ' school(s)' : '') + '</div>' +
                (q.errors.length ? '<ul class="msg-list err">' + q.errors.map(function (e) { return '<li>' + esc(e) + '</li>'; }).join('') + '</ul>' : '') +
                (q.warnings.length ? '<ul class="msg-list warn">' + q.warnings.map(function (e) { return '<li>' + esc(e) + '</li>'; }).join('') + '</ul>' : '') +
                (q.result && q.result.class_source !== 'header' ? '<div class="small mt-1">Class detected from subject codes. Process as: <select class="form-select form-select-sm d-inline-block w-auto" data-reclass="' + q.id + '">' +
                    ['CLASS_X', 'CLASS_XII'].map(function (c) { return '<option value="' + c + '"' + (c === q.result.class_level ? ' selected' : '') + '>' + CLASS_LABEL[c] + '</option>'; }).join('') + '</select></div>' : '') +
                '</div><div>';
            (q.rows || []).forEach(function (r, idx) {
                var st = rowState(r), ref = q.id + ':' + idx, nm = displayName(r);
                function cb(key, label) {
                    return st.needs.indexOf(key) < 0 ? '' : '<div class="form-check small"><input class="form-check-input" type="checkbox" data-cb="' + key + '" data-row="' + ref + '"' + (r[key] ? ' checked' : '') +
                        ' id="cb' + q.id + '_' + idx + key + '"><label class="form-check-label" for="cb' + q.id + '_' + idx + key + '">' + label + '</label></div>';
                }
                h += '<div class="border rounded-3 p-2 mb-2" data-school="' + esc(r.school_code) + '">' +
                    '<div class="d-flex justify-content-between gap-2 flex-wrap"><div class="small min-w-0"><strong>' + esc(nm) + '</strong>' +
                    '<div class="text-muted">CBSE School Code ' + esc(r.school_code || '—') + ' · ' + r.count + ' candidates' +
                    (nm !== R.clean(r.school_name) ? ' · in file: ' + esc(r.school_name) : '') + '</div></div>' +
                    '<div><select class="form-select form-select-sm" style="width:130px" data-year-for="' + ref + '" aria-label="Academic year">' + yearOptions(r.year) + '</select></div></div>' +
                    shiftHtml(r, ref) +
                    (st.existing.length ? '<div class="small mt-1 text-warning"><i class="bi bi-files me-1"></i>Already stored for ' + CLASS_LABEL[r.cls] + ' ' + esc(ay(r.year)) + ': ' +
                        st.existing.map(function (e) { return esc(e.kv.name) + ' (' + e.student_count + ' students)'; }).join(', ') + '.</div>' : '') +
                    (st.blockers.length ? '<ul class="msg-list err">' + st.blockers.map(function (b) { return '<li>' + esc(b) + '</li>'; }).join('') + '</ul>' : '') +
                    cb('yearOk', 'The file header says ' + esc((q.result || {}).exam_year) + '; store it as ' + esc(ay(r.year)) + '.') +
                    cb('classOk', 'I confirm this is the ' + CLASS_LABEL[r.cls] + ' result.') +
                    cb('regionOk', 'The KV master list maps CBSE School Code ' + esc(r.school_code) + ' to Regional Office ' + esc(otherRegion[r.school_code] || '') +
                        '. I confirm this school belongs to my region.') +
                    cb('replaceOk', 'Replace the stored dataset' + (st.existing.length > 1 ? 's' : '') + '.') +
                    '</div>';
            });
            h += '</div><div class="text-end">' + pill + '<br><button class="btn btn-link btn-sm text-danger p-0 mt-1" data-remove="' + q.id + '">Remove</button></div></div>';
        });
        if (waitingMaps.length) {
            h += '<div class="alert-custom small mt-2"><i class="bi bi-hourglass-split me-1"></i><strong>Mapping files waiting for their result file:</strong> ' +
                waitingMaps.map(function (w) { return esc(w.name) + ' (CBSE School Code ' + esc(w.res.meta.school_code) + ', ' + CLASS_LABEL[w.res.meta.class_level] + ' ' + esc(w.res.meta.exam_year) + ')'; }).join('; ') +
                '. Add that school’s result file to apply them.</div>';
        }
        $('roQueue').innerHTML = h || '<div class="small text-muted">No files.</div>';
        var ready = allRows().filter(function (r) { return rowState(r).ready; }).length;
        $('qSave').disabled = !ready || processing;
        $('qSave').innerHTML = '<i class="bi bi-save me-1"></i>Save ' + ready + ' ready';
        var twoRows = allRows().filter(function (r) { return r.shiftMode === 'two'; }).length;
        $('qMaps').disabled = !twoRows;
        $('qMaps').innerHTML = '<i class="bi bi-file-earmark-zip me-1"></i>Mapping files for two-shift schools' + (twoRows ? ' (' + twoRows + ')' : '');
        renderNote(ready);
        if (!processing) $('qProgress').textContent = queueSummary();
    }

    function rowRef(ref) {
        var p = ref.split(':'), q = queue.find(function (x) { return x.id === +p[0]; });
        return q && q.rows[+p[1]];
    }

    // ------------------------------------------------------- shift mapping
    function downloadTemplates(rows, btn) {
        var files = {}, items = [], fieldOf = {};
        rows.forEach(function (r) {
            var q = fileOf(r);
            if (!q.buf) return;
            if (!fieldOf[q.id]) { fieldOf[q.id] = 'f' + q.id; files[fieldOf[q.id]] = q.buf.slice(0); }
            items.push({ field: fieldOf[q.id], school_code: r.school_code, class_level: r.cls });
        });
        if (!items.length) return;
        if (btn) btn.disabled = true;
        $('qProgress').textContent = 'Preparing ' + items.length + ' mapping file(s) on this device…';
        E.call('ro_shift_templates', { items: items, filename: '' }, files).then(function (res) {
            L.saveB64(res.file_b64, res.filename);
            alertBox('Downloaded ' + esc(res.filename) + '. It contains student names and roll numbers — send it only to the concerned KV' + (res.count > 1 ? 's' : '') +
                '. When a KV returns its file, add it here together with that KV’s result file.');
        }).catch(function (e) { alertBox(esc(e.message), 'error'); }).then(function () {
            if (btn) btn.disabled = false;
            $('qProgress').textContent = queueSummary();
        });
    }

    function readMapFile(file, row) {
        file.arrayBuffer().then(function (buf) {
            return E.call('ro_read_shift_map', { filename: file.name }, { file: buf });
        }).then(function (res) {
            if (!res.ok) { alertBox('<strong>' + esc(file.name) + '</strong>: ' + esc(res.errors.join(' ')), 'error'); return; }
            if (row) { attachMap(row, res, file.name); return; }
            if (!res.meta) {
                alertBox('<strong>' + esc(file.name) + '</strong> does not say which school it belongs to. Use “Add filled mapping file” on that school’s row.', 'error');
                return;
            }
            var target = allRows().find(function (r) { return r.school_code === res.meta.school_code && r.cls === res.meta.class_level; });
            if (target) attachMap(target, res, file.name);
            else { waitingMaps.push({ name: file.name, res: res }); $('roQueueCard').hidden = false; renderQueue(); }
        }).catch(function (e) { alertBox(esc(file.name) + ': ' + esc(e.message), 'error'); });
    }

    function mapFor(r, res) {
        var keys = Object.keys(res.maps);
        return res.maps[r.cls] || (keys.length === 1 && !res.meta ? res.maps[keys[0]] : null);
    }

    function attachMap(r, res, name) {
        var q = fileOf(r), map = mapFor(r, res);
        r.mapError = null;
        r.shiftMode = 'two';
        if (!map) r.mapError = name + ' has no ' + CLASS_LABEL[r.cls] + ' sheet.';
        else if (res.meta && res.meta.school_code && res.meta.school_code !== r.school_code) r.mapError = name + ' was prepared for CBSE School Code ' + res.meta.school_code + '.';
        else if (res.meta && res.meta.exam_year && q.result && String(res.meta.exam_year) !== String(q.result.exam_year)) r.mapError = name + ' was prepared for the ' + res.meta.exam_year + ' examination.';
        if (r.mapError) { renderQueue(); return; }
        Object.assign(r, { map: map, mapName: name, mapWarnings: res.warnings || [], blankAs: null, parts: [], report: null, replaceOk: false });
        q.status = 'pending';
        renderQueue();
        pump();
    }

    function attachWaiting(q) {
        waitingMaps = waitingMaps.filter(function (w) {
            var r = (q.rows || []).find(function (x) { return x.school_code === w.res.meta.school_code && x.cls === w.res.meta.class_level; });
            if (!r) return true;
            var map = mapFor(r, w.res);
            if (!map || String(w.res.meta.exam_year || q.result.exam_year) !== String(q.result.exam_year)) return true;
            Object.assign(r, { map: map, mapName: w.name, mapWarnings: w.res.warnings || [], shiftMode: 'two', blankAs: null, parts: [], report: null, mapError: null });
            q.status = 'pending';
            return false;
        });
    }

    // --------------------------------------------------------------- save
    function save() {
        var rows = allRows().filter(function (r) { return rowState(r).ready; });
        if (!rows.length) return;
        var now = new Date().toISOString(), recs = [], remove = [], twoChanges = {};
        rows.forEach(function (r) {
            var q = fileOf(r), base = displayName(r);
            var parts = r.shiftMode === 'two' ? r.parts : [{ shift: 0, count: r.count, status_counts: r.status_counts, profile: r.profile }];
            var newIds = [];
            parts.forEach(function (p) {
                var kid = R.kvKey(r.school_code, p.shift), id = S.roDatasetId(scope, r.year, r.cls, kid);
                newIds.push(id);
                recs.push({
                    id: id, scope: scope, schema: S.SCHEMA, exam_year: String(r.year), academic_year: ay(r.year), class_level: r.cls,
                    kv: { id: kid, name: base + R.suffix[p.shift], school_code: r.school_code, shift: p.shift },
                    school_code: r.school_code, school_name: r.school_name, format_version: q.result.format_version || '',
                    file_name: q.name, file_hash: q.hash, student_count: p.count, uploaded_at: now,
                    profile_version: p.profile.profile_version, profile: Object.assign({}, p.profile, { exam_year: String(r.year) }),
                    status_counts: p.status_counts
                });
            });
            // replace whatever was stored for this school, year and class (whole school or S1 / S2)
            storedFor(r.school_code, r.year, r.cls).forEach(function (e) { if (newIds.indexOf(e.id) < 0) remove.push(e.id); });
            twoChanges[r.school_code] = r.shiftMode === 'two';
        });
        $('qSave').disabled = true;
        S.putRoDatasets(recs).then(function () {
            return remove.length ? S.deleteRoDatasets(remove) : null;
        }).then(function () {
            return Promise.all([R.setTwoShift(twoChanges), S.persist()]);
        }).then(function () {
            var saved = new Set(rows);
            queue.forEach(function (q) { q.rows = (q.rows || []).filter(function (r) { return !saved.has(r); }); });
            queue = queue.filter(function (q) { return q.status === 'error' || q.rows.length || q.status === 'pending' || q.status === 'processing'; });
            if (!queue.length && !waitingMaps.length) $('roQueueCard').hidden = true;
            alertBox('Saved ' + recs.length + ' dataset(s) on this device' + (remove.length ? ' (replacing ' + remove.length + ')' : '') +
                '. <a href="/ro?year=' + esc(recs[0].exam_year) + '&class=' + esc(recs[0].class_level) + '">Open Regional Analysis</a> · <a href="/ro/reports?year=' +
                esc(recs[0].exam_year) + '">Result Reports</a>');
            $('stYear').value = recs[0].exam_year;
            return loadAll();
        }).catch(function (e) {
            alertBox(esc(e.message) + ' Nothing was saved; existing datasets are unchanged.', 'error');
            renderQueue();
        });
    }

    // ------------------------------------------------------------- events
    document.addEventListener('change', function (e) {
        var t = e.target, r, v;
        if ((v = t.getAttribute('data-year-for'))) { r = rowRef(v); r.year = t.value; r.yearOk = false; r.replaceOk = false; renderQueue(); }
        else if ((v = t.getAttribute('data-shift-for'))) { r = rowRef(v); r.shiftMode = t.value; r.replaceOk = false; r.mapError = null; renderQueue(); }
        else if ((v = t.getAttribute('data-map-for'))) { var f = t.files[0]; t.value = ''; if (f) readMapFile(f, rowRef(v)); }
        else if ((v = t.getAttribute('data-blank'))) {
            r = rowRef(v); r.blankAs = +t.value; r.parts = []; r.report = null;
            fileOf(r).status = 'pending'; renderQueue(); pump();
        }
        else if (t.matches('[data-cb]')) { r = rowRef(t.getAttribute('data-row')); r[t.getAttribute('data-cb')] = t.checked; renderQueue(); }
        else if (t.matches('[data-reclass]')) {
            var q = queue.find(function (x) { return x.id === +t.getAttribute('data-reclass'); });
            q.classOverride = t.value; q.status = 'pending'; renderQueue(); pump();
        }
    });

    document.addEventListener('click', function (e) {
        var b = e.target.closest('button');
        if (!b) return;
        var v;
        if ((v = b.getAttribute('data-tmpl'))) { downloadTemplates([rowRef(v)], b); }
        else if ((v = b.getAttribute('data-remove'))) { queue = queue.filter(function (q) { return q.id !== +v; }); if (!queue.length && !waitingMaps.length) $('roQueueCard').hidden = true; renderQueue(); }
        else if ((v = b.getAttribute('data-edit'))) { editing = editing === v ? null : v; renderStored(); var n = $('eiName'); if (n) n.focus(); }
        else if ((v = b.getAttribute('data-save-info'))) {
            R.saveInfo(v, { name: $('eiName').value, state: $('eiState').value, agency: $('eiAgency').value }).then(function () {
                editing = null; alertBox('Details saved for CBSE School Code ' + esc(v) + '.'); return loadAll();
            });
        } else if ((v = b.getAttribute('data-reset-info'))) {
            R.saveInfo(v, {}).then(function () { editing = null; return loadAll(); });
        } else if ((v = b.getAttribute('data-del'))) {
            var rec = data.records.find(function (x) { return x.id === v; });
            if (rec && confirm('Delete the ' + CLASS_LABEL[rec.class_level] + ' ' + rec.academic_year + ' dataset of ' + rec.kv.name + ' from this device?')) {
                S.deleteRoDatasets([v]).then(function () { alertBox('Dataset deleted.'); loadAll(); });
            }
        } else if ((v = b.getAttribute('data-del-raw'))) { S.deleteRaw('ro_datasets', v).then(loadAll); }
    });

    $('qMaps').addEventListener('click', function () {
        downloadTemplates(allRows().filter(function (r) { return r.shiftMode === 'two'; }), $('qMaps'));
    });
    $('qClear').addEventListener('click', function () {
        queue = queue.filter(function (q) { return q.status === 'processing'; });
        waitingMaps = [];
        if (!queue.length) $('roQueueCard').hidden = true;
        renderQueue();
    });
    $('qSave').addEventListener('click', save);
    $('stYear').addEventListener('change', renderStored);
    $('stDelYear').addEventListener('click', function () {
        var y = $('stYear').value;
        var ids = data.records.filter(function (r) { return r.exam_year === y; }).map(function (r) { return r.id; });
        if (ids.length && confirm('Delete all ' + ids.length + ' dataset(s) for ' + ay(y) + ' from this device? This cannot be undone.')) {
            S.deleteRoDatasets(ids).then(function () { alertBox('Deleted ' + ids.length + ' dataset(s) for ' + esc(ay(y)) + '.'); loadAll(); });
        }
    });

    $('roBackup').addEventListener('click', function () {
        window.KVSData.backup().then(function (what) {
            if (what) alertBox('Full backup downloaded (KV-level aggregates, honours lists and your settings). Keep it secure.');
            else alertBox('There is nothing to back up yet.', 'error');
        }).catch(function (err) { alertBox(esc(err.message), 'error'); });
    });
    $('roRestore').addEventListener('change', function (e) {
        var f = e.target.files[0];
        e.target.value = '';
        if (!f) return;
        window.KVSData.restore(f).then(function (msg) {
            if (!msg) return null;
            alertBox(esc(msg));
            return loadAll();
        }).catch(function (err) { alertBox(esc(err.message), 'error'); });
    });

    var drop = $('roDrop'), input = $('roFiles');
    drop.addEventListener('click', function () { input.click(); });
    input.addEventListener('click', function (e) { e.stopPropagation(); });
    input.addEventListener('change', function () { addFiles(input.files); input.value = ''; });
    drop.addEventListener('dragover', function (e) { e.preventDefault(); drop.classList.add('dragover'); });
    drop.addEventListener('dragleave', function (e) { e.preventDefault(); drop.classList.remove('dragover'); });
    drop.addEventListener('drop', function (e) { e.preventDefault(); drop.classList.remove('dragover'); addFiles(e.dataTransfer.files); });

    loadAll();
})();
