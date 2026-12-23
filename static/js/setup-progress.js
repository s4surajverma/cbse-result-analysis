/*
 * KVS Result Analyser — how far the single-year setup has come, per class.
 *
 * Reads only the workspace stored in this browser (no engine start), so the strip on the
 * dashboard, upload, setup and export pages appears at once. Used by static/js/setup.js too.
 */
(function () {
    'use strict';
    var cfg = window.KVS_CONFIG || {};
    var CLASSES = ['CLASS_X', 'CLASS_XII'], LABEL = { CLASS_X: 'Class X', CLASS_XII: 'Class XII' };

    function text(v) { return String(v == null ? '' : v).trim(); }
    function sectionOf(v) { return text(v).toUpperCase() || 'A'; }
    function cellKey(section, shift, code) { return section + '|' + shift + '|' + code; }

    /* Subjects without marks (Work Experience, Health & Physical Education, General Studies) need no teacher. */
    function graded(cls, code) { var n = parseInt(code, 10); return cls === 'CLASS_XII' && n >= 500 && n < 600; }

    /* Stored section, shift and stream of a student, or undefined */
    function inMaster(master, roll, cls) { var m = (master || {})[roll]; return m && (!m.class_level || m.class_level === cls) ? m : undefined; }

    /*
     * One class of the workspace as the setup pages need it:
     *   total, placed         students in the result / with a section entered
     *   groups                [{section, shift, students}] from the entered sections and the stored mapping
     *   subjects              [{code, students, graded}], most students first
     *   counts                {cell: students of that section and shift who take the subject}
     *   teachers              {cell: 'Name; Name'}
     *   needed, filled        cells that need a teacher / that have one
     */
    function classState(ws, cls) {
        var results = (ws && ws[cls]) || [], master = (ws && ws.students) || {}, people = (ws && ws.teachers) || {};
        var out = { cls: cls, label: LABEL[cls], total: results.length, placed: 0, groups: [], subjects: [], counts: {}, teachers: {}, needed: 0, filled: 0 };
        var groups = {}, subjects = {};
        function group(section, shift) {
            var k = section + '|' + shift;
            return groups[k] || (groups[k] = { section: section, shift: shift, students: 0 });
        }
        results.forEach(function (s) {
            var m = inMaster(master, s.roll_no, cls), section = sectionOf(m && m.section), shift = +(m && m.shift) || 1, seen = {};
            if (m) out.placed++;
            group(section, shift).students++;
            (s.subjects || []).forEach(function (sub) {
                var code = text(sub.subject_code);
                if (!code || seen[code]) return;
                seen[code] = 1;
                subjects[code] = (subjects[code] || 0) + 1;
                var k = cellKey(section, shift, code);
                out.counts[k] = (out.counts[k] || 0) + 1;
            });
        });
        ((ws && ws.mappings) || []).forEach(function (m) {
            if (m.class_level !== cls) return;
            var section = sectionOf(m.section), shift = +m.shift || 1, code = text(m.subject_code);
            if (results.length) group(section, shift);
            if (!(code in subjects)) subjects[code] = 0;
            var k = cellKey(section, shift, code), name = text((people[m.teacher_id] || {}).name) || ('ID:' + m.teacher_id);
            var have = out.teachers[k] ? out.teachers[k].split('; ') : [];
            if (have.indexOf(name) < 0) have.push(name);
            out.teachers[k] = have.join('; ');
        });
        out.groups = Object.keys(groups).map(function (k) { return groups[k]; }).sort(function (a, b) {
            return a.shift - b.shift || a.section.localeCompare(b.section, 'en', { numeric: true });
        });
        out.subjects = Object.keys(subjects).map(function (c) { return { code: c, students: subjects[c], graded: graded(cls, c) }; })
            .sort(function (a, b) { return a.graded - b.graded || b.students - a.students || a.code.localeCompare(b.code); });
        Object.keys(out.counts).forEach(function (k) {
            if (graded(cls, k.split('|').pop())) return;
            out.needed++;
            if (out.teachers[k]) out.filled++;
        });
        return out;
    }

    /* [{id, title, state: 'done'|'part'|'todo', note}] for one class */
    function steps(st) {
        function part(have, all) { return !have ? 'todo' : have >= all ? 'done' : 'part'; }
        var sections = st.total ? part(st.placed, st.total) : 'todo';
        var teachers = st.total && st.needed ? part(st.filled, st.needed) : 'todo';
        return [
            { id: 'upload', title: 'Upload result', state: st.total ? 'done' : 'todo', note: st.total ? st.total + ' students' : 'CBSE .txt file' },
            { id: 'sections', title: 'Sections', state: sections, note: st.total ? st.placed + ' of ' + st.total + ' students' : 'and shifts' },
            { id: 'teachers', title: 'Teachers', state: teachers, note: st.total ? st.filled + ' of ' + st.needed + ' classes' : 'per section and subject' },
            { id: 'reports', title: 'Reports', state: !st.total ? 'todo' : sections === 'done' && teachers === 'done' ? 'done' : 'part',
                note: !st.total ? 'pages and Excel' : sections === 'done' && teachers === 'done' ? 'all ready' : 'ready, some incomplete' }
        ];
    }

    function icon(state) { return state === 'done' ? 'bi-check-circle-fill' : state === 'part' ? 'bi-circle-half' : 'bi-circle'; }

    window.KVSSetup = { CLASSES: CLASSES, LABEL: LABEL, classState: classState, steps: steps, icon: icon, cellKey: cellKey, inMaster: inMaster };

    // --------------------------------------------------------------- strip
    var HIDE_KEY = 'kvs-setup-strip';
    function hidden() { try { return localStorage.getItem(HIDE_KEY) === 'hidden'; } catch (e) { return false; } }

    function strip() {
        var path = location.pathname.replace(/\/+$/, '') || '/';
        if (cfg.role === 'RO' || ['/', '/upload', '/advanced-analysis', '/export'].indexOf(path) < 0 || hidden()) return;
        window.KVSStore.getWorkspace(window.KVSLocal.scope).then(function (ws) {
            var main = document.getElementById('appContent');
            if (ws.corrupt || !main) return;
            var old = document.getElementById('setupStrip');
            if (old) old.remove();
            var data = ws.data || {}, have = CLASSES.filter(function (c) { return (data[c] || []).length; });
            var rows = (have.length ? have : [null]).map(function (c) {
                var st = classState(data, c || 'CLASS_X'), list = steps(st);
                return { cls: c, list: list, open: list.filter(function (s) { return s.state !== 'done' && s.id !== 'reports'; })[0] };
            }).filter(function (r) { return r.open; });
            if (!rows.length) return;       // everything is set up
            var html = rows.map(function (r) {
                var q = r.cls ? '?class=' + r.cls : '';
                return '<div class="ss-row">' + (r.cls ? '<strong class="ss-class">' + LABEL[r.cls] + '</strong>' : '') +
                    '<ol class="ss-steps">' + r.list.map(function (s) {
                        return '<li class="is-' + s.state + '"><a href="/setup' + q + '#' + s.id + '" title="' + s.title + ': ' + s.note + '"><i class="bi ' + icon(s.state) + '" aria-hidden="true"></i>' + s.title +
                            '<span class="visually-hidden"> (' + (s.state === 'done' ? 'done' : s.state === 'part' ? 'partly done' : 'not done') + ')</span></a></li>';
                    }).join('') + '</ol><a class="btn btn-primary-custom btn-sm" href="/setup' + q + '#' + r.open.id + '">' +
                    (r.cls ? 'Continue: ' + r.open.title : 'Start guided setup') + '</a></div>';
            }).join('');
            main.insertAdjacentHTML('afterbegin', '<nav class="setup-strip" id="setupStrip" aria-label="Setup progress"><div class="ss-rows">' + html +
                '</div><button type="button" class="btn-close ss-hide" id="setupStripHide" title="Hide. Guided Setup stays in the menu." aria-label="Hide setup progress"></button></nav>');
            document.getElementById('setupStripHide').addEventListener('click', function () {
                try { localStorage.setItem(HIDE_KEY, 'hidden'); } catch (e) {}
                document.getElementById('setupStrip').remove();
            });
        }).catch(function () {});
    }
    document.addEventListener('kvs:page-rendered', strip);
})();
