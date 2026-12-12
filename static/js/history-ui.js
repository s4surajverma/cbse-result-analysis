/*
 * Interactions shared by the historical comparison results (KV and Regional
 * Office): section navigation, metric toggles, subject drill-down, year
 * switches and KV filters. Works on HTML rendered by the on-device engine.
 */
(function () {
    'use strict';

    function showSection(root, id) {
        root.querySelectorAll('[data-hsec]').forEach(function (b) { b.classList.toggle('active', b.getAttribute('data-hsec') === id); });
        root.querySelectorAll('[data-hpane]').forEach(function (p) { p.hidden = p.getAttribute('data-hpane') !== id; });
    }

    function toggleMetric(btn, attr) {
        var m = btn.getAttribute(attr), sec = btn.closest('section');
        sec.querySelectorAll('[' + attr + ']').forEach(function (x) { x.classList.toggle('active', x === btn); });
        sec.querySelectorAll('[data-m]').forEach(function (x) { x.hidden = x.getAttribute('data-m') !== m; });
    }

    function openDrill(row) {
        var slug = row.getAttribute('data-drill'), root = row.closest('[data-hpane]') || document;
        var pane = root.querySelector('[data-drillpane="' + slug + '"]');
        if (!pane) return;
        var open = !pane.hidden;
        root.querySelectorAll('[data-drillpane]').forEach(function (p) { p.hidden = true; });
        root.querySelectorAll('.subject-row').forEach(function (r) { r.classList.remove('open'); });
        if (!open) {
            pane.hidden = false;
            row.classList.add('open');
            pane.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
    }

    function filterKvs() {
        var q = (document.getElementById('rhSearch') || {}).value || '';
        var st = (document.getElementById('rhStatus') || {}).value || '';
        q = q.toLowerCase().trim();
        document.querySelectorAll('#rhKvTable tbody tr').forEach(function (tr) {
            tr.hidden = !((!q || tr.dataset.name.indexOf(q) >= 0) && (!st || tr.dataset.status === st));
        });
    }

    document.addEventListener('click', function (e) {
        var t;
        if ((t = e.target.closest('[data-hsec]'))) { showSection(t.closest('.report-layout').parentNode, t.getAttribute('data-hsec')); return; }
        if ((t = e.target.closest('[data-subj-metric]'))) { toggleMetric(t, 'data-subj-metric'); return; }
        if ((t = e.target.closest('[data-kvm]'))) { toggleMetric(t, 'data-kvm'); return; }
        if ((t = e.target.closest('[data-syear]'))) {
            var y = t.getAttribute('data-syear'), sec = t.closest('section');
            sec.querySelectorAll('[data-syear]').forEach(function (b) { b.classList.toggle('active', b === t); });
            sec.querySelectorAll('[data-syearpane]').forEach(function (p) { p.hidden = p.getAttribute('data-syearpane') !== y; });
            return;
        }
        if ((t = e.target.closest('tr[data-drill]'))) { openDrill(t); }
    });
    document.addEventListener('keydown', function (e) {
        var t = e.target.closest && e.target.closest('tr[data-drill]');
        if (t && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openDrill(t); }
    });
    document.addEventListener('input', function (e) { if (e.target.id === 'rhSearch') filterKvs(); });
    document.addEventListener('change', function (e) { if (e.target.id === 'rhStatus') filterKvs(); });
})();
