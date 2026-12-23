/*
 * KVS Result Analyser — wide tables.
 *
 * Any .table-responsive that does not fit gets: the naming column (subject, name, KV …) frozen at the
 * left while the rest scrolls, a line that says how many columns are out of view with scroll buttons,
 * and a "Compact view" switch (remembered in this browser) that fits more columns on the screen.
 */
(function () {
    'use strict';
    var KEY = 'kvs-tables', html = document.documentElement;
    /* Columns that do not tell what the row is about: freeze the column after them instead */
    var INDEX = /^(|#|s\.?\s*no\.?|sl\.?\s*(no\.?)?|sr\.?\s*(no\.?)?|rank|class|roll(\s*(no\.?|number))?)$/i;

    /* [{cell, from, to}] of a table section, by real column, rowspans and colspans included */
    function layout(section) {
        var busy = [], out = [];
        Array.prototype.forEach.call(section.rows, function (row, r) {
            var c = 0;
            busy[r] = busy[r] || {};
            Array.prototype.forEach.call(row.cells, function (cell) {
                while (busy[r][c]) c++;
                for (var i = 0; i < cell.rowSpan; i++) {
                    busy[r + i] = busy[r + i] || {};
                    for (var j = 0; j < cell.colSpan; j++) busy[r + i][c + j] = 1;
                }
                out.push({ cell: cell, from: c, to: c + cell.colSpan - 1 });
                c += cell.colSpan;
            });
        });
        return out;
    }

    function headText(cell) { return (cell.textContent || '').replace(/\s+/g, ' ').trim(); }

    function freeze(table) {
        table.querySelectorAll('.stick-col').forEach(function (c) { c.classList.remove('stick-col'); });
        if (!table.tHead) return;
        var heads = layout(table.tHead).filter(function (h) { return h.from === h.to; }).sort(function (a, b) { return a.from - b.from; });
        var pick = heads.filter(function (h) { return !INDEX.test(headText(h.cell)); })[0];
        var col = pick && pick.from <= 3 ? pick.from : 0;
        [table.tHead].concat(Array.prototype.slice.call(table.tBodies), table.tFoot || []).forEach(function (section) {
            layout(section).forEach(function (x) {
                if (x.from !== col || x.to !== col) return;
                x.cell.classList.add('stick-col');
                // A tinted row (Total) keeps its tint although a frozen cell must not be transparent
                var tint = getComputedStyle(x.cell.parentNode).backgroundColor;
                if (tint && tint !== 'rgba(0, 0, 0, 0)') x.cell.style.setProperty('--row-tint', tint);
            });
        });
    }

    /* Heading cells (last heading row) that are completely out of view at the right */
    function outOfView(wrap, table) {
        if (!table.tHead) return 0;
        var right = wrap.getBoundingClientRect().right, seen = {};
        layout(table.tHead).forEach(function (h) { if (h.from === h.to && h.cell.getBoundingClientRect().left >= right - 12) seen[h.from] = 1; });
        return Object.keys(seen).length;
    }

    function update(wrap) {
        var table = wrap.querySelector('table'), tools = wrap._tools;
        if (!table || !wrap.clientWidth) { if (tools) tools.hidden = true; return; }
        var wide = wrap.scrollWidth > wrap.clientWidth + 2, compact = html.classList.contains('tables-compact');
        wrap.classList.toggle('is-wide', wide);
        if (wide && !wrap._frozen) { freeze(table); wrap._frozen = true; }
        if (wide) wrap._wasWide = true;
        if (!tools) {
            if (!wide) return;
            tools = wrap._tools = document.createElement('div');
            tools.className = 'table-tools';
            tools.innerHTML = '<span class="tt-hint" role="status"></span><span class="tt-scroll"><button type="button" class="btn btn-sm" data-tt="-1" aria-label="Scroll table left"><i class="bi bi-chevron-left"></i></button>' +
                '<button type="button" class="btn btn-sm" data-tt="1" aria-label="Scroll table right"><i class="bi bi-chevron-right"></i></button></span>' +
                '<button type="button" class="btn btn-sm tt-compact" data-tt="compact"><i class="bi bi-arrows-collapse-vertical me-1"></i>Compact view</button>';
            tools._wrap = wrap;
            wrap.parentNode.insertBefore(tools, wrap);
            wrap.addEventListener('scroll', function () { position(wrap, table); }, { passive: true });
        }
        tools.hidden = !(wide || (compact && wrap._wasWide));
        tools.querySelector('.tt-compact').setAttribute('aria-pressed', compact);
        tools.querySelector('.tt-scroll').hidden = !wide;
        position(wrap, table);
    }

    function position(wrap, table) {
        var max = wrap.scrollWidth - wrap.clientWidth, n = max > 2 ? outOfView(wrap, table) : 0;
        wrap.classList.toggle('more-right', max > 2 && wrap.scrollLeft < max - 2);
        wrap.classList.toggle('more-left', wrap.scrollLeft > 2);
        var hint = wrap._tools.querySelector('.tt-hint');
        var text = max <= 2 ? 'All columns are shown.' : n ? n + ' more column' + (n === 1 ? '' : 's') + ' to the right' : wrap.scrollLeft < max - 2 ? 'Scroll sideways for more' : 'End of the table';
        if (hint.textContent !== text) hint.textContent = text;
        wrap._tools.querySelector('[data-tt="-1"]').disabled = wrap.scrollLeft <= 2;
        wrap._tools.querySelector('[data-tt="1"]').disabled = wrap.scrollLeft >= max - 2;
    }

    var sizes = 'ResizeObserver' in window ? new ResizeObserver(function (list) { list.forEach(function (e) { update(e.target); }); }) : null;
    function scan() {
        document.querySelectorAll('.table-responsive').forEach(function (wrap) {
            if (wrap._watched) { wrap._frozen = false; update(wrap); return; }
            wrap._watched = true;
            if (sizes) sizes.observe(wrap); else update(wrap);
        });
    }
    var queued = false;
    function queue() { if (!queued) { queued = true; requestAnimationFrame(function () { queued = false; scan(); }); } }

    document.addEventListener('click', function (e) {
        var b = e.target.closest && e.target.closest('[data-tt]');
        if (!b) return;
        var what = b.getAttribute('data-tt'), wrap = b.closest('.table-tools')._wrap;
        if (what === 'compact') {
            var on = html.classList.toggle('tables-compact');
            try { localStorage.setItem(KEY, on ? 'compact' : 'normal'); } catch (x) {}
            document.querySelectorAll('.table-responsive').forEach(update);
        } else wrap.scrollBy({ left: +what * wrap.clientWidth * 0.7, behavior: 'smooth' });
    });
    window.addEventListener('resize', queue);

    /* Pages are put in place by script, and rows are redrawn when sorting or searching */
    function real(n) { return n.nodeType === 1 && !n.classList.contains('table-tools') && !(n.closest && n.closest('.table-tools')); }
    new MutationObserver(function (list) {
        if (list.some(function (m) { return !(m.target.closest && m.target.closest('.table-tools')) && Array.prototype.some.call(m.addedNodes, real); })) queue();
    }).observe(document.body, { childList: true, subtree: true });
    queue();
})();
