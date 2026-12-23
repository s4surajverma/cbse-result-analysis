/*
 * KVS Result Analyser — Guided Setup: upload → sections → teachers → reports.
 *
 * The section table and the teacher grid are edited here and saved through the on-device
 * engine (core/local_engine.py: edit_students, edit_mapping), which applies the same rules
 * as the Excel files of Advanced Analysis. Nothing is sent to the server.
 */
(function () {
    'use strict';
    var P = window.KVSSetup, S = window.KVSStore, L = window.KVSLocal, esc = L.esc;
    var STREAMS = ['Science', 'Commerce', 'Humanities', 'Vocational'];
    var STEP_IDS = ['upload', 'sections', 'teachers', 'reports'];
    var ws = {}, cls = null, step = null, st = null;
    var draft = {};                     // unsaved changes: roll number or cell key → value
    var ticked = {}, lastTicked = null; // section table

    function $(id) { return document.getElementById(id); }
    function dirty() { return Object.keys(draft).length; }
    function plural(n, one, many) { return n + ' ' + (n === 1 ? one : (many || one + 's')); }
    function subjectName(code) { return (window.KVS_SUBJECTS[cls] || {})[code] || code; }

    function say(msg, bad) {
        $('suAlert').innerHTML = msg ? '<div class="alert-custom ' + (bad ? 'alert-error' : '') + ' mb-3" role="status"><i class="bi bi-' +
            (bad ? 'exclamation-triangle' : 'check-circle') + ' me-2"></i><span>' + esc(msg) + '</span></div>' : '';
    }

    function post(url, fields) {
        var fd = new FormData();
        Object.keys(fields).forEach(function (k) { fd.append(k, fields[k]); });
        return window.fetch(url, { method: 'POST', body: fd }).then(function (r) {
            return r.json().then(function (j) { return { ok: r.ok, status: r.status, json: j }; });
        });
    }

    // ---------------------------------------------------------- navigation
    function go(newStep, newCls) {
        if (dirty() && !confirm('You have ' + plural(dirty(), 'unsaved change') + '. Leave without saving?')) return;
        draft = {}; ticked = {}; lastTicked = null;
        if (newCls) cls = newCls;
        if (newStep) step = newStep;
        history.replaceState(null, '', '/setup?class=' + cls + '#' + step);
        say('');
        render();
        window.scrollTo({ top: 0, behavior: 'smooth' });
    }

    function load() {
        return S.getWorkspace(L.scope).then(function (w) {
            if (w.corrupt) throw new Error('The locally stored data is damaged (' + w.corrupt + '). Open the Dashboard to delete it.');
            ws = w.data || {};
            L.updateChrome(w);
            window.KVSData.updateButtons();
        });
    }

    function render() {
        st = P.classState(ws, cls);
        var list = P.steps(st);
        if (!st.total && step !== 'upload') step = 'upload';
        $('suClass').innerHTML = P.CLASSES.map(function (c) {
            return '<button type="button" class="btn ' + (c === cls ? 'btn-primary' : 'btn-outline-primary') + '" data-class="' + c + '" aria-pressed="' + (c === cls) + '">' + P.LABEL[c] + '</button>';
        }).join('');
        $('suSteps').innerHTML = list.map(function (s, i) {
            var on = s.id === step;
            return '<li class="is-' + s.state + (on ? ' is-current' : '') + '"><button type="button" data-step="' + s.id + '"' + (on ? ' aria-current="step"' : '') +
                (!st.total && s.id !== 'upload' ? ' disabled' : '') + '><span class="su-num">' + (s.state === 'done' ? '<i class="bi bi-check-lg"></i>' : i + 1) +
                '</span><span class="min-w-0"><span class="su-title">' + s.title + '</span><span class="su-note">' + esc(s.note) + '</span></span></button></li>';
        }).join('');
        ({ upload: uploadPanel, sections: sectionsPanel, teachers: teachersPanel, reports: reportsPanel })[step]();
        var i = STEP_IDS.indexOf(step);
        $('suNav').innerHTML = (i ? '<button class="btn btn-outline-custom btn-sm" type="button" data-step="' + STEP_IDS[i - 1] + '"><i class="bi bi-arrow-left me-1"></i>' + list[i - 1].title + '</button>' : '<span></span>') +
            (i < 3 && st.total ? '<button class="btn btn-primary-custom btn-sm" type="button" data-step="' + STEP_IDS[i + 1] + '">Next: ' + list[i + 1].title + '<i class="bi bi-arrow-right ms-1"></i></button>' : '');
        saveBar();
        document.dispatchEvent(new CustomEvent('kvs:tables-changed'));
    }

    function saveBar() {
        var n = dirty();
        $('suSaveBar').hidden = !n;
        $('suSaveText').textContent = plural(n, 'unsaved change');
    }

    // -------------------------------------------------------- 1. the result
    function uploadPanel() {
        var rows = P.CLASSES.filter(function (c) { return (ws[c] || []).length; }).map(function (c) {
            return '<div class="kv-row"><span class="k"><i class="bi bi-check-circle-fill text-success me-2"></i>' + P.LABEL[c] + '</span><span class="v">' + ws[c].length + ' students</span></div>';
        }).join('');
        var meta = ws.meta || {};
        $('suPanel').innerHTML = '<div class="card-head"><h2><i class="bi bi-cloud-arrow-up"></i>Upload the CBSE result file</h2></div>' +
            (rows ? '<div class="mb-3"><p class="small text-muted mb-1">Stored in this browser' + (meta.school_name ? ': ' + esc(meta.school_name) + (meta.exam_year ? ', ' + esc(meta.exam_year) : '') : '') + '</p>' + rows + '</div>' : '') +
            '<label class="upload-zone d-block" id="suDrop" style="cursor:pointer" tabindex="0"><input type="file" id="suFile" accept=".txt,text/plain" multiple class="visually-hidden">' +
            '<span class="upload-icon d-block"><i class="bi bi-file-earmark-arrow-up"></i></span><span class="upload-text d-block" id="suFileText">Click or drag &amp; drop the .txt file' + (rows ? ' to replace a class or add the other one' : '') + '</span>' +
            '<span class="upload-hint d-block">You can choose the Class X and Class XII files together. The class is recognised from the file.</span>' +
            '<span class="upload-hint d-block mt-1"><i class="bi bi-shield-lock me-1"></i>The file is read inside your browser and never uploaded to the server.</span></label>';
        var drop = $('suDrop');
        $('suFile').addEventListener('change', function () { uploadFiles(this.files); });
        drop.addEventListener('dragover', function (e) { e.preventDefault(); drop.classList.add('dragover'); });
        drop.addEventListener('dragleave', function () { drop.classList.remove('dragover'); });
        drop.addEventListener('drop', function (e) { e.preventDefault(); drop.classList.remove('dragover'); uploadFiles(e.dataTransfer.files); });
        drop.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $('suFile').click(); } });
    }

    var uploading = false;
    function uploadFiles(files) {
        files = Array.prototype.slice.call(files || []);
        if (!files.length || uploading) return;
        uploading = true;
        var done = [], failed = [], lastClass = null;
        function one(file, confirmed) {
            $('suFileText').innerHTML = '<span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>Reading ' + esc(file.name) + '…';
            if (!/\.txt$/i.test(file.name)) { failed.push(file.name + ': only .txt result files are accepted.'); return Promise.resolve(); }
            var f = { file: file };
            if (confirmed) f.confirmed = '1';
            return post('/api/upload/result', f).then(function (r) {
                if (r.ok && r.json.success) { done.push(r.json.message); lastClass = r.json.class_level || lastClass; return null; }
                if (r.status === 409 && r.json.needs_confirmation) {
                    if (confirm('Please check ' + file.name + '. ' + r.json.student_count + ' students were read.\n\n• ' + r.json.warnings.join('\n• ') + '\n\nUse this file anyway?')) return one(file, true);
                    failed.push(file.name + ' was not used.');
                    return null;
                }
                failed.push(file.name + ': ' + (r.json.error || 'could not be read.'));
                return null;
            });
        }
        files.reduce(function (p, f) { return p.then(function () { return one(f); }); }, Promise.resolve())
            .catch(function (e) { failed.push(e.message); })
            .then(load).then(function () {
                uploading = false;
                if (lastClass && !(files.length > 1 && (ws[cls] || []).length)) cls = lastClass;
                if (done.length && !failed.length) step = 'sections';
                history.replaceState(null, '', '/setup?class=' + cls + '#' + step);
                render();
                say(done.concat(failed).join(' '), !!failed.length);
            }).catch(function (e) { uploading = false; say(e.message, true); });
    }

    // ---------------------------------------------------------- 2. sections
    var filter = { text: '', section: '' };

    function stored(roll) { return P.inMaster(ws.students, roll, cls); }
    function rowOf(s) {
        var m = stored(s.roll_no), d = draft[s.roll_no] || {};
        function val(k, dflt) { return d[k] !== undefined ? d[k] : (m && m[k]) || dflt; }
        return { roll: String(s.roll_no), name: (m && m.name) || s.name || '', gender: (m && m.gender) || s.gender || '',
            section: val('section', ''), shift: +val('shift', 1), stream: val('stream', '') };
    }

    function edit(roll, change) {
        var s = (ws[cls] || []).find(function (x) { return String(x.roll_no) === roll; });
        if (!s) return;
        var now = Object.assign(rowOf(s), change), m = stored(roll) || {};
        now.section = String(now.section).replace(/[<>|]/g, '').replace(/\s+/g, ' ').trim().toUpperCase().slice(0, 10);
        if (now.section === (m.section || '') && now.shift === (+m.shift || 1) && now.stream === (m.stream || '')) delete draft[roll];
        else draft[roll] = { section: now.section, shift: now.shift, stream: now.stream };
    }

    function shownRows() {
        var q = filter.text.toLowerCase();
        return (ws[cls] || []).map(rowOf).filter(function (r) {
            return (!q || r.roll.indexOf(q) >= 0 || r.name.toLowerCase().indexOf(q) >= 0) &&
                (!filter.section || (filter.section === '-' ? !r.section : r.section + '|' + r.shift === filter.section));
        }).sort(function (a, b) { return a.roll.localeCompare(b.roll, 'en', { numeric: true }); });
    }

    function sectionCounts() {
        var c = {}, none = 0;
        (ws[cls] || []).forEach(function (s) {
            var r = rowOf(s);
            if (!r.section) { none++; return; }
            var k = r.section + '|' + r.shift;
            c[k] = (c[k] || 0) + 1;
        });
        return { list: Object.keys(c).sort(function (a, b) {
            var x = a.split('|'), y = b.split('|');
            return x[1] - y[1] || x[0].localeCompare(y[0], 'en', { numeric: true });
        }).map(function (k) { return { key: k, n: c[k], label: 'Section ' + k.split('|')[0] + (k.split('|')[1] === '2' ? ', Shift 2' : '') }; }), none: none };
    }

    function options(list, value) {
        return list.map(function (o) { return '<option value="' + esc(o[0]) + '"' + (String(o[0]) === String(value) ? ' selected' : '') + '>' + esc(o[1]) + '</option>'; }).join('');
    }
    function streamOptions(value) {
        var list = [['', 'From subjects']].concat(STREAMS.map(function (s) { return [s, s]; }));
        if (value && STREAMS.indexOf(value) < 0) list.push([value, value]);
        return options(list, value);
    }

    function sectionsPanel() {
        var xii = cls === 'CLASS_XII';
        $('suPanel').innerHTML = '<div class="card-head flex-wrap gap-2"><h2><i class="bi bi-people"></i>Sections' + (xii ? ', shifts and streams' : ' and shifts') + ' of ' + P.LABEL[cls] + '</h2>' +
            '<a class="link" href="/advanced-analysis?tab=students"><i class="bi bi-file-earmark-excel me-1"></i>Use an Excel file instead</a></div>' +
            '<p class="small text-muted">The CBSE file does not say which section a student is in. Type the section in the table, or set it for many students at once. ' +
            'You can also copy the roll number and section columns from Excel and paste them into any Section cell; a single column of sections fills downwards.</p>' +
            '<div class="bulk-bar" id="suBulk"><label>Set for<select class="form-select form-select-sm" id="bkWho"><option value="shown">all students shown</option><option value="ticked">ticked students</option><option value="range">roll numbers from … to …</option></select></label>' +
            '<label data-range hidden>From<input class="form-control form-control-sm" id="bkFrom" inputmode="numeric" size="9"></label><label data-range hidden>To<input class="form-control form-control-sm" id="bkTo" inputmode="numeric" size="9"></label>' +
            '<label>Section<input class="form-control form-control-sm" id="bkSection" size="5" maxlength="10" list="suSectionNames" placeholder="A"></label>' +
            '<label>Shift<select class="form-select form-select-sm" id="bkShift"><option value="">no change</option><option value="1">1</option><option value="2">2</option></select></label>' +
            (xii ? '<label>Stream<select class="form-select form-select-sm" id="bkStream"><option value="-">no change</option>' + streamOptions('-') + '</select></label>' : '') +
            '<button class="btn btn-outline-custom btn-sm" type="button" id="bkApply">Apply</button></div>' +
            '<div class="d-flex flex-wrap gap-2 align-items-center mb-2"><input class="form-control form-control-sm" id="flText" type="search" placeholder="Search roll no. or name" aria-label="Search roll number or name" style="max-width:220px" value="' + esc(filter.text) + '"><span id="flChips" class="d-flex flex-wrap gap-1"></span></div>' +
            '<div class="table-responsive edit-table" id="secWrap"><table class="table table-sm align-middle" id="secTable"><thead><tr><th><input class="form-check-input" type="checkbox" id="tkAll" aria-label="Tick all students shown"></th><th>Roll No</th><th>Name</th><th>Gender</th><th>Section</th><th>Shift</th>' + (xii ? '<th>Stream</th>' : '') + '</tr></thead><tbody></tbody></table></div>';
        $('bkWho').addEventListener('change', function () { var r = this.value === 'range'; document.querySelectorAll('[data-range]').forEach(function (el) { el.hidden = !r; }); });
        $('bkApply').addEventListener('click', applyBulk);
        $('flText').addEventListener('input', function () { filter.text = this.value.trim(); sectionRows(); });
        $('tkAll').addEventListener('change', function () { var on = this.checked; shownRows().forEach(function (r) { if (on) ticked[r.roll] = 1; else delete ticked[r.roll]; }); sectionRows(); });
        sectionRows();
    }

    function chips() {
        var c = sectionCounts();
        function chip(key, label, n, cl) {
            return '<button type="button" class="filter-chip ' + (cl || '') + '" data-filter="' + esc(key) + '" aria-pressed="' + (filter.section === key) + '">' + esc(label) + ' <b>' + n + '</b></button>';
        }
        if (filter.section && filter.section !== '-' && !c.list.some(function (x) { return x.key === filter.section; })) filter.section = '';
        $('flChips').innerHTML = chip('', 'All', (ws[cls] || []).length) + (c.none ? chip('-', 'No section', c.none, 'warn') : '') + c.list.map(function (x) { return chip(x.key, x.label, x.n); }).join('');
        $('suSectionNames').innerHTML = c.list.map(function (x) { return x.key.split('|')[0]; }).filter(function (v, i, a) { return a.indexOf(v) === i; }).map(function (v) { return '<option value="' + esc(v) + '">'; }).join('');
    }

    function sectionRows() {
        chips();
        var xii = cls === 'CLASS_XII', rows = shownRows();
        $('secTable').querySelector('tbody').innerHTML = rows.map(function (r) {
            var who = esc(r.name + ', roll ' + r.roll);
            return '<tr data-roll="' + esc(r.roll) + '"' + (draft[r.roll] ? ' class="is-changed"' : '') + '><td><input class="form-check-input" type="checkbox" data-tick' + (ticked[r.roll] ? ' checked' : '') + ' aria-label="Tick ' + who + '"></td>' +
                '<td class="tabular">' + esc(r.roll) + '</td><td>' + esc(r.name) + '</td><td>' + esc(r.gender) + '</td>' +
                '<td><input class="form-control form-control-sm" data-f="section" value="' + esc(r.section) + '" maxlength="10" size="5" list="suSectionNames" autocomplete="off" aria-label="Section of ' + who + '"></td>' +
                '<td><select class="form-select form-select-sm" data-f="shift" aria-label="Shift of ' + who + '">' + options([[1, '1'], [2, '2']], r.shift) + '</select></td>' +
                (xii ? '<td><select class="form-select form-select-sm" data-f="stream" aria-label="Stream of ' + who + '">' + streamOptions(r.stream) + '</select></td>' : '') + '</tr>';
        }).join('') || '<tr><td colspan="7" class="text-center text-muted py-4">No student matches.</td></tr>';
        $('tkAll').checked = rows.length > 0 && rows.every(function (r) { return ticked[r.roll]; });
        saveBar();
    }

    function applyBulk() {
        var who = $('bkWho').value, rows = shownRows(), change = {};
        if (who === 'ticked') rows = (ws[cls] || []).map(rowOf).filter(function (r) { return ticked[r.roll]; });
        if (who === 'range') {
            var from = parseInt($('bkFrom').value, 10), to = parseInt($('bkTo').value, 10);
            if (!from || !to || from > to) { say('Enter the first and the last roll number of the range.', true); return; }
            rows = (ws[cls] || []).map(rowOf).filter(function (r) { return +r.roll >= from && +r.roll <= to; });
        }
        if ($('bkSection').value.trim()) change.section = $('bkSection').value;
        if ($('bkShift').value) change.shift = +$('bkShift').value;
        if ($('bkStream') && $('bkStream').value !== '-') change.stream = $('bkStream').value;
        if (!Object.keys(change).length) { say('Enter a section, or choose a shift' + ($('bkStream') ? ' or stream' : '') + ', to set.', true); return; }
        if (!rows.length) { say(who === 'ticked' ? 'Tick at least one student first.' : 'No student is in this selection.', true); return; }
        rows.forEach(function (r) { edit(r.roll, change); });
        ticked = {};
        say(plural(rows.length, 'student') + ' set. Save to keep the change.');
        sectionRows();
    }

    // ---------------------------------------------------------- 3. teachers
    function names(v) {
        var out = [];
        String(v || '').split(';').forEach(function (n) {
            n = n.replace(/[<>|]/g, '').replace(/\s+/g, ' ').trim().slice(0, 80);
            if (n && out.indexOf(n) < 0) out.push(n);
        });
        return out.join('; ');
    }
    function cellValue(k) { return draft[k] !== undefined ? draft[k] : (st.teachers[k] || ''); }
    function setCell(k, v) { v = names(v); if (v === (st.teachers[k] || '')) delete draft[k]; else draft[k] = v; }

    function teachersPanel() {
        var html = '<div class="card-head flex-wrap gap-2"><h2><i class="bi bi-person-workspace"></i>Teachers of ' + P.LABEL[cls] + '</h2>' +
            '<a class="link" href="/advanced-analysis?tab=mapping"><i class="bi bi-file-earmark-excel me-1"></i>Use an Excel file instead</a></div>';
        if (!st.placed) {
            $('suPanel').innerHTML = html + '<div class="alert-custom alert-error mb-0"><i class="bi bi-exclamation-triangle me-2"></i><span>Enter the sections first. Without them every student counts as Section A. <a href="#sections" data-step="sections">Go to Sections</a></span></div>';
            return;
        }
        html += '<p class="small text-muted">Type the teacher of each section and subject. If two teachers share a section, separate the names with a semicolon (;). ' +
            'The small number is how many students take the subject. You can also paste a block of names copied from Excel.' +
            (st.placed < st.total ? ' <strong>' + (st.total - st.placed) + ' students have no section yet and are counted in Section A.</strong>' : '') + '</p>' +
            '<div id="suReplace"></div><div class="table-responsive edit-table" id="tchWrap"><table class="table table-sm align-middle" id="tchTable"><thead><tr><th>Section</th>' +
            st.subjects.map(function (s) { return '<th title="' + esc(s.code) + '">' + esc(subjectName(s.code)) + '<span class="su-code">' + esc(s.code) + (s.graded ? ', optional' : '') + '</span></th>'; }).join('') + '</tr></thead><tbody>' +
            st.groups.map(function (g) {
                var label = g.section + (st.groups.some(function (x) { return x.shift !== 1; }) ? ' (Shift ' + g.shift + ')' : '');
                return '<tr><th scope="row">' + esc(label) + '<span class="su-code">' + plural(g.students, 'student') + '</span></th>' + st.subjects.map(function (s) {
                    var k = P.cellKey(g.section, g.shift, s.code), n = st.counts[k] || 0, v = cellValue(k);
                    if (!n && !v) return '<td class="is-none"><span class="visually-hidden">No student takes this subject</span></td>';
                    return '<td class="' + (draft[k] !== undefined ? 'is-changed ' : '') + (n && !s.graded ? 'is-needed' : '') + '"><input class="form-control form-control-sm" data-cell="' + esc(k) + '" value="' + esc(v) + '" list="suTeacherNames" autocomplete="off" aria-label="Teacher of ' +
                        esc(subjectName(s.code) + ', Section ' + label) + '"><span class="su-count" title="' + plural(n, 'student') + '">' + n + '</span></td>';
                }).join('') + '</tr>';
            }).join('') + '</tbody></table></div>';
        $('suPanel').innerHTML = html;
        teacherNames();
    }

    function teacherNames() {
        var seen = {};
        Object.keys(ws.teachers || {}).forEach(function (id) { var n = (ws.teachers[id] || {}).name; if (n) seen[n] = 1; });
        Object.keys(draft).forEach(function (k) { draft[k].split('; ').forEach(function (n) { if (n) seen[n] = 1; }); });
        $('suTeacherNames').innerHTML = Object.keys(seen).sort().map(function (n) { return '<option value="' + esc(n) + '">'; }).join('');
    }

    function cellChanged(input) {
        var k = input.getAttribute('data-cell'), before = cellValue(k);
        setCell(k, input.value);
        input.value = cellValue(k);
        input.closest('td').classList.toggle('is-changed', draft[k] !== undefined);
        teacherNames();
        saveBar();
        offerReplace(before, input.value);
    }

    /* A corrected spelling usually applies to every section of the teacher */
    function offerReplace(from, to) {
        var box = $('suReplace');
        box.innerHTML = '';
        if (!from || !to || from === to || /;/.test(from + to)) return;
        var cells = Array.prototype.filter.call(document.querySelectorAll('#tchTable [data-cell]'), function (el) { return cellValue(el.getAttribute('data-cell')).split('; ').indexOf(from) >= 0; });
        if (!cells.length) return;
        box.innerHTML = '<div class="alert-custom mb-2"><i class="bi bi-arrow-left-right me-2"></i><span>“' + esc(from) + '” is still in ' + plural(cells.length, 'other cell') + '. </span><button type="button" class="btn btn-outline-custom btn-sm ms-2" id="suReplaceAll">Change to “' + esc(to) + '” there too</button></div>';
        $('suReplaceAll').addEventListener('click', function () {
            cells.forEach(function (el) {
                var k = el.getAttribute('data-cell');
                setCell(k, cellValue(k).split('; ').map(function (n) { return n === from ? to : n; }).join('; '));
                el.value = cellValue(k);
                el.closest('td').classList.toggle('is-changed', draft[k] !== undefined);
            });
            box.innerHTML = '';
            teacherNames();
            saveBar();
        });
    }

    // ----------------------------------------------------------- 4. reports
    function reportsPanel() {
        var base = '/analysis/' + cls, list = P.steps(st), sections = list[1].state === 'done', teachers = list[2].state === 'done';
        function item(href, icon, title, ok, why) {
            return '<a class="report-link" href="' + href + '"><i class="bi ' + icon + '"></i><span class="min-w-0"><strong>' + title + '</strong><span class="small ' + (ok ? 'text-muted' : 'text-warning-emphasis') + '">' + (ok ? 'Ready' : why) + '</span></span></a>';
        }
        $('suPanel').innerHTML = '<div class="card-head flex-wrap gap-2"><h2><i class="bi bi-file-earmark-bar-graph"></i>Reports of ' + P.LABEL[cls] + '</h2>' +
            '<div class="d-flex align-items-center gap-2"><span class="small text-muted">Full report</span><div class="btn-group btn-group-sm" role="group" aria-label="Download the full report" id="suExport">' +
            '<button class="btn btn-primary-custom btn-sm" type="button" data-fmt="xlsx"><i class="bi bi-file-earmark-excel me-1"></i>Excel</button>' +
            '<button class="btn btn-primary-custom btn-sm" type="button" data-fmt="pdf"><i class="bi bi-file-earmark-pdf me-1"></i>PDF</button></div></div></div>' +
            '<div class="report-links">' + item(base, 'bi-graph-up', 'KV Summary', true) + item(base + '/subjects', 'bi-book', 'Subject Analysis', true) +
            item(base + '/toppers/subjects', 'bi-trophy', 'Subject Toppers', true) + item(base + '/failures', 'bi-exclamation-triangle', 'Failure Analysis', true) +
            item(base + '/sections', 'bi-grid-3x3-gap', 'Section Analysis', sections, st.placed ? 'Some sections missing' : 'Needs sections') +
            item(base + '/shifts', 'bi-clock-history', 'Shift Analysis', sections, st.placed ? 'Some sections missing' : 'Needs sections') +
            item(base + '/teachers', 'bi-person-workspace', 'Teacher Analysis', teachers, st.filled ? 'Some teachers missing' : 'Needs teachers') +
            item('/export', 'bi-printer', 'Choose parts, add address and signatures', true) + '</div>';
        var files = Array.prototype.slice.call($('suExport').querySelectorAll('button')), full = '/api/export/' + cls;
        files.forEach(function (b) {
            b.addEventListener('click', function () { L.whileBusy(b, files, function () { return L.download(full + '?format=' + b.getAttribute('data-fmt')); }); });
        });
    }

    // ------------------------------------------------------- shared editing
    function save() {
        var url, rows;
        if (step === 'sections') {
            url = '/api/advanced-analysis/students/edit';
            rows = Object.keys(draft).map(function (r) { return Object.assign({ roll_no: r }, draft[r]); });
            var blank = rows.filter(function (r) { return !r.section && !stored(r.roll_no); }).length;
            if (blank === rows.length) { say('Enter a section for these students before saving.', true); return; }
        } else {
            url = '/api/advanced-analysis/mapping/edit';
            rows = Object.keys(draft).map(function (k) { var p = k.split('|'); return { section: p[0], shift: +p[1], subject_code: p[2], teachers: draft[k] }; });
        }
        $('suSave').disabled = true;
        $('suSaveText').textContent = 'Saving…';
        post(url, { class_level: cls, rows: JSON.stringify(rows) }).then(function (r) {
            if (!r.ok) throw new Error(r.json.error || 'Could not save.');
            return load().then(function () { draft = {}; ticked = {}; render(); say(r.json.message); });
        }).catch(function (e) { say(e.message, true); saveBar(); }).then(function () { $('suSave').disabled = false; });
    }

    /* Paste a column (sections) or block (teachers) copied from Excel, starting at the focused cell */
    function paste(e) {
        var el = e.target, t = (e.clipboardData || window.clipboardData).getData('text').replace(/\r/g, '').replace(/\n$/, '');
        if (!el.matches || !el.matches('[data-f="section"], [data-cell]') || !/[\n\t]/.test(t)) return;
        e.preventDefault();
        var grid = t.split('\n').map(function (l) { return l.split('\t'); }), n = 0;
        if (el.matches('[data-cell]')) {
            var row = el.closest('tr'), at = Array.prototype.indexOf.call(row.children, el.closest('td'));
            for (var i = 0; row && i < grid.length; i++, row = row.nextElementSibling) {
                grid[i].forEach(function (v, j) {
                    var c = row.children[at + j], input = c && c.querySelector('[data-cell]');
                    if (input) { setCell(input.getAttribute('data-cell'), v); n++; }
                });
            }
            teachersPanel();
        } else {
            // Roll number and section copied together: match by roll number, whatever the order of the list
            var byRoll = /^\d{5,}$/.test(grid[0][0].trim()) && grid[0].length > 1, known = {};
            if (byRoll) {
                (ws[cls] || []).forEach(function (x) { known[x.roll_no] = 1; });
                grid.forEach(function (g) { var r = g[0].trim(); if (known[r] && g[1]) { edit(r, { section: g[1] }); n++; } });
            }
            var tr = byRoll ? null : el.closest('tr');
            for (var k = 0; tr && k < grid.length; k++, tr = tr.nextElementSibling) { edit(tr.getAttribute('data-roll'), { section: grid[k][0] }); n++; }
            sectionRows();
        }
        saveBar();
        say(plural(n, 'cell') + ' filled. Check them, then save.');
        document.dispatchEvent(new CustomEvent('kvs:tables-changed'));
    }

    $('suPanel').addEventListener('paste', paste);
    $('suPanel').addEventListener('change', function (e) {
        var el = e.target;
        if (el.matches('[data-cell]')) { cellChanged(el); return; }
        var tr = el.closest('tr[data-roll]');
        if (!tr) return;
        var roll = tr.getAttribute('data-roll'), f = el.getAttribute('data-f');
        if (!f) return;
        var change = {};
        change[f] = f === 'shift' ? +el.value : el.value;
        edit(roll, change);
        if (f === 'section') el.value = String(el.value).replace(/[<>|]/g, '').trim().toUpperCase();
        tr.classList.toggle('is-changed', !!draft[roll]);
        chips();
        saveBar();
    });
    $('suPanel').addEventListener('click', function (e) {
        var chip = e.target.closest('[data-filter]');
        if (chip) { filter.section = chip.getAttribute('data-filter'); sectionRows(); return; }
        if (e.target.matches('[data-tick]')) {
            var trs = Array.prototype.slice.call(document.querySelectorAll('#secTable tr[data-roll]')), at = trs.indexOf(e.target.closest('tr')), on = e.target.checked;
            var from = e.shiftKey && lastTicked != null ? Math.min(at, lastTicked) : at, to = e.shiftKey && lastTicked != null ? Math.max(at, lastTicked) : at;
            for (var i = from; i <= to && i < trs.length; i++) {
                trs[i].querySelector('[data-tick]').checked = on;
                if (on) ticked[trs[i].getAttribute('data-roll')] = 1; else delete ticked[trs[i].getAttribute('data-roll')];
            }
            lastTicked = at;
            if (on) { $('bkWho').value = 'ticked'; $('bkWho').dispatchEvent(new Event('change')); }
        }
    });
    /* Enter moves down the column, as in a spreadsheet */
    $('suPanel').addEventListener('keydown', function (e) {
        if (e.key !== 'Enter' || !e.target.matches('[data-f], [data-cell]')) return;
        e.preventDefault();
        var td = e.target.closest('td'), tr = td.parentNode, col = Array.prototype.indexOf.call(tr.children, td);
        while ((tr = e.shiftKey ? tr.previousElementSibling : tr.nextElementSibling)) {
            var next = tr.children[col] && tr.children[col].querySelector('input, select');
            if (next) { next.focus(); if (next.select) next.select(); return; }
        }
        e.target.blur();
    });
    document.addEventListener('click', function (e) {
        var b = e.target.closest('#suSteps [data-step], #suNav [data-step], #suPanel [data-step], #suClass [data-class]');
        if (!b) return;
        e.preventDefault();
        go(b.getAttribute('data-step'), b.getAttribute('data-class'));
    });
    $('suSave').addEventListener('click', save);
    $('suDiscard').addEventListener('click', function () { draft = {}; ticked = {}; say(''); render(); });
    window.addEventListener('beforeunload', function (e) { if (dirty()) { e.preventDefault(); e.returnValue = ''; } });
    window.addEventListener('hashchange', function () { var h = location.hash.slice(1); if (STEP_IDS.indexOf(h) >= 0 && h !== step) go(h); });

    load().then(function () {
        var q = new URLSearchParams(location.search).get('class'), have = P.CLASSES.filter(function (c) { return (ws[c] || []).length; });
        cls = P.CLASSES.indexOf(q) >= 0 ? q : have[0] || 'CLASS_X';
        step = location.hash.slice(1);
        if (STEP_IDS.indexOf(step) < 0) {
            var open = P.steps(P.classState(ws, cls)).filter(function (s) { return s.state !== 'done'; })[0];
            step = open ? open.id : 'reports';
        }
        render();
        (window.requestIdleCallback || setTimeout)(function () { window.KVSEngine.warm(); });
    }).catch(function (e) { $('suPanel').innerHTML = ''; say(e.message, true); });
})();
