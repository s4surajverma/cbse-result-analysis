"""
The report sheets (core/report_xlsx.py) as a PDF file.

The PDF is printed from the same sheets that are saved as Excel, so both files
always hold the same tables. Only the layout is made for paper: column widths
follow the content, long names wrap, narrow lists use upright pages, headings
are repeated on every page, the rows of one KV stay together, and the contents
page shows page numbers.
"""
import copy
import re

from core.pdf_writer import A4, Pdf, clean, printable, text_width, wrap
from core.report_doc import number

NAVY, INK, MUTED, RULE = "#1f3864", "#1a1a1a", "#666666", "#c9ced8"
TITLE = "#eef3fa"
FILL = {"head": NAVY, "subhead": "#d9e2f3", "total": "#e2efda", "totrow": "#f2f2f2", "good": "#e2efda", "bad": "#fce4d6", "title": TITLE}
MARGIN, BOTTOM, PAD = 30, 34, 3
SIZES = (8.4, 8.0, 7.6, 7.2, 6.8, 6.4)        # the largest one with which every column fits the page
SIGN = 58                                     # room for the signatures
BREAK = "\v"                                  # a new line inside a cell (line breaks of the sheet itself count as spaces)
_STYLE = re.compile(r"kvs_([hd])([01])([a-z]*)([LC])(\d+)(k?)$")


def cell_lines(text, width, size, bold=False):
    return [ln for part in text.split(BREAK) for ln in wrap(part, width, size, bold)]


class Cell:
    __slots__ = ("row", "col", "rows", "cols", "text", "bold", "fill", "left", "head", "target", "lines")

    def __init__(self, row, col, rows, cols, text, style, target=None):
        kind, bold, fill, side, _, _ = style
        self.row, self.col, self.rows, self.cols, self.text = row, col, rows, cols, text
        self.bold, self.fill, self.left, self.head = bold == "1" or kind == "h", fill, side == "L", kind == "h"
        self.target, self.lines = target, []


class _Sheet:
    """What a worksheet holds: title lines, table rows, notes and signatures."""
    head_sizes = (13, 11, 8.5)      # text sizes of the lines above the title
    compact = False                 # a long list of wide lines: the text size that needs the least paper

    def __init__(self, ws, styles, names):
        self.name, self.titles, self.code, self.notes = ws.title, [], "", {}
        self.rows, self.ncols = {}, 0
        self.sign_row, self.sign = getattr(ws, "signature", None) or (None, [])
        self.sign = [s for s in self.sign if printable(s)]
        spans, covered = {}, set()
        for m in ws.merged_cells.ranges:
            spans[m.min_row, m.min_col] = (m.max_row - m.min_row + 1, m.max_col - m.min_col + 1)
            covered.update((r, c) for r in range(m.min_row, m.max_row + 1) for c in range(m.min_col, m.max_col + 1) if (r, c) != (m.min_row, m.min_col))
        for (r, c), cell in sorted(ws._cells.items()):
            if (r, c) in covered:
                continue
            style = styles.get(cell._style.xfId)
            if style:
                target = cell.hyperlink.location.split("'!")[0].strip("'") if cell.hyperlink else None
                text = number(cell.value) if cell.value is not None else ""
                if not printable(text):
                    text = names.get(text) or clean(text)
                self.rows.setdefault(r, []).append(Cell(r, c, *spans.get((r, c), (1, 1)), text, style, target))
                self.ncols = max(self.ncols, c)
            elif cell.value is not None and r != self.sign_row and not cell.hyperlink:
                if self.rows:
                    self.notes[r] = str(cell.value)
                elif cell.alignment.horizontal == "right":
                    self.code = str(cell.value)
                elif printable(cell.value):
                    self.titles.append((str(cell.value), cell.font.sz, cell.font.b, cell.fill.fill_type == "solid"))

        self._trim()

    def _trim(self):
        """Leave out columns at the right end that hold no text at all."""
        while self.ncols > 1 and self.rows and not any(c.text and c.cols < self.ncols and c.col + c.cols - 1 == self.ncols for c in self.cells()):
            self.ncols -= 1
            for r, row in self.rows.items():
                self.rows[r] = [c for c in row if c.col <= self.ncols]
                for c in self.rows[r]:
                    c.cols = min(c.cols, self.ncols - c.col + 1)

    def cells(self):
        return (c for row in self.rows.values() for c in row)

    def blocks(self):
        """[(kind, rows)] from top to bottom: "head" heading rows, "rows" rows that stay together, "note", "gap"."""
        out, last = [], None
        for r in sorted({**self.rows, **self.notes}):
            if last is not None and r <= last:
                continue
            if last is not None and r > last + 1:
                out.append(("gap", []))
            if r in self.notes:
                out.append(("note", self.notes[r]))
                last = r
                continue
            head, end, group = self.rows[r][0].head, r, []
            i = r
            while i in self.rows and (i <= end or (head and self.rows[i][0].head)):
                group.append(self.rows[i])
                end = max(end, i, *(c.row + c.rows - 1 for c in self.rows[i]))
                i += 1
            out.append(("head" if head else "rows", group))
            last = i - 1
        return out


def _add_pages(sh):
    """The contents page: page numbers instead of the names of the Excel sheets."""
    last = max(sh.rows[min(sh.rows)], key=lambda c: c.col)
    replace = last.text == "Sheet"
    col = last.col if replace else last.col + 1
    for r, row in sh.rows.items():
        target = next((c.target for c in row if c.target), None)
        cell = Cell(r, col, 1, 1, "Page" if row[0].head else "000", ("h", "1", "head", "C", "10", "") if row[0].head else ("d", "0", "", "C", "10", ""), target)
        sh.rows[r] = [c for c in row if not (replace and c.col == col)] + [cell]
    sh.ncols = col


class Printer:
    def __init__(self, title, footer):
        self.title, self.footer = title, footer
        self.pdf = Pdf()
        self.first = {}             # sheet name → index of its first page
        self.later = []             # page numbers of the contents page, known at the end

    # ------------------------------------------------------------ widths
    def _needs(self, sh, size):
        """(narrowest, comfortable, full) width of every column at a text size."""
        n = sh.ncols
        least, easy, full = [16.0] * n, [16.0] * n, [16.0] * n
        spanning = []
        for c in sh.cells():
            if not c.text or c.cols == n:
                continue
            parts = [clean(p) for p in c.text.split(BREAK)]
            word = max(text_width(w, size, c.bold) for p in parts for w in p.split(" ")) + 2 * PAD
            if c.cols > 1:
                spanning.append((c, word))
                continue
            i, whole = c.col - 1, max(text_width(p, size, c.bold) for p in parts) + 2 * PAD
            if c.head:
                w = word
                while len(cell_lines(c.text, w - 2 * PAD, size, True)) > 3 + (c.rows > 1):
                    w += 2
                a = b = f = w
            elif len(parts) > 1 and not c.left:     # a name with its figures below: the figures stay on one line
                a = max(word, text_width(parts[-1], size, c.bold) + 2 * PAD)
                b, f = a, whole
            elif c.left and sh.compact:             # the lines of such a list have room for a name of two lines
                a, b, f = word, max(word, whole * 0.6), whole
            elif c.left:
                a, f = word, whole
                b = max(word, min(whole / (3 if c.rows > 2 else 2) * 1.2 + 2 * PAD, 260)) if whole > 90 else whole
            elif whole < 90 and not re.search("[A-Za-z]", c.text):
                a = b = f = whole
            else:
                a, b, f = word, max(word, min(whole / 3 * 1.2, 160)), min(whole, 160)
            least[i], easy[i], full[i] = max(least[i], a), max(easy[i], b), max(full[i], f)
        for c, word in spanning:
            part = range(c.col - 1, c.col - 1 + c.cols)
            for w in (least, easy, full):
                short = word - sum(w[i] for i in part)
                if short > 0:
                    for i in part:
                        w[i] += short / c.cols
        return least, easy, [max(a, b) for a, b in zip(easy, full)]

    def _layout(self, sh, landscape=None):
        """(landscape, text size, column widths)"""
        upright, wide = A4[0] - 2 * MARGIN, A4[1] - 2 * MARGIN
        _, easy, full = self._needs(sh, SIZES[0])
        if landscape is None:
            landscape = sum(min(f, 330) for f in full) + 4 * sh.ncols > upright
        room = wide if landscape else upright
        if sh.compact:
            rows = [rows for kind, rows in sh.blocks() if kind == "rows"]
            tries = [(size, self._widths(sh, size, room)) for size in SIZES if size >= 6.8]
            heights = [sum(sum(self._measure(r, size, w)) for r in rows) for size, (fits, w) in tries]
            size, w = next((size, w) for (size, (_, w)), h in zip(tries, heights) if h <= min(heights) * 1.06)
            return landscape, size, w
        for size in SIZES:
            fits, w = self._widths(sh, size, room)
            if fits:
                break
        return landscape, size, w

    def _widths(self, sh, size, room):
        """(whether every column has a comfortable width, column widths) at a text size"""
        least, easy, full = self._needs(sh, size)
        fits = sum(easy) <= room
        w = easy if fits else [x * min(1, room / sum(least)) for x in least]
        left = room - sum(w)
        wish = [max(0, f - x) for f, x in zip(full, w)]
        if left > 0 and sum(wish):
            share = min(1, left / sum(wish))
            w = [x + g * share for x, g in zip(w, wish)]
            left = room - sum(w)
        if left > 0:
            each = left / sh.ncols
            w = [x + min(each, 26) for x in w]
        return fits, w

    # ------------------------------------------------------------- pages
    def start(self, sh, landscape):
        pdf = self.pdf
        pdf.turn(landscape)
        self.sh, self.x, self.width, self.limit = sh, MARGIN, pdf.w - 2 * MARGIN, pdf.h - BOTTOM
        self.first[sh.name] = pdf.new_page() - 1
        self.y = MARGIN - 4
        mid = pdf.w / 2
        if sh.code:
            pdf.text(self.x + self.width, self.y + 10, sh.code, 8.5, True, NAVY, "right")
        heads = [t for t in sh.titles if not t[3]]
        for (text, size, bold, _), shown in zip(heads, sh.head_sizes):
            for ln in wrap(text, self.width - (120 if shown > 9 else 0), shown, bold):
                self.y += shown
                pdf.text(mid, self.y, ln, shown, bold, NAVY, "center")
                self.y += 3.5
        self.y += 5
        for text, *_ in (t for t in sh.titles if t[3]):
            lines = wrap(text, self.width - 12, 9.5, True)
            pdf.box(self.x, self.y, self.width, len(lines) * 12 + 3.5, TITLE)
            for ln in lines:
                self.y += 12
                pdf.text(mid, self.y - 1, ln, 9.5, True, INK, "center")
            self.y += 3.5
        self.y += 7

    def next_page(self):
        sh, pdf = self.sh, self.pdf
        pdf.new_page()
        name = next((t[0] for t in reversed(sh.titles)), sh.name)
        pdf.text(self.x, 24, f"{name} (continued)", 7.5, True, color=MUTED)
        if sh.code:
            pdf.text(self.x + self.width, 24, sh.code, 7.5, True, color=MUTED, align="right")
        pdf.line(self.x, 28, self.x + self.width, 28, RULE)
        self.y = 34

    # -------------------------------------------------------------- rows
    def _measure(self, rows, size, w):
        """Heights of the rows; every cell gets its lines."""
        lead, h = size * 1.2, []
        for row in rows:
            tall = 1
            for c in row:
                c.lines = cell_lines(c.text, sum(w[c.col - 1:c.col - 1 + c.cols]) - 2 * PAD + 0.01, size, c.bold) if c.text else []
                if c.rows == 1:
                    tall = max(tall, len(c.lines))
            h.append(tall * lead + 3.2)
        top = rows[0][0].row
        for row in rows:
            for c in row:
                if c.rows > 1:
                    a = c.row - top
                    short = len(c.lines) * lead + 3.2 - sum(h[a:a + c.rows])
                    if short > 0:
                        for i in range(a, min(a + c.rows, len(h))):
                            h[i] += short / c.rows
        return h

    def _draw(self, rows, heights, size, w, spread=()):
        """Rows at the current position; `spread`: cells that began on an earlier page."""
        pdf, lead, grid = self.pdf, size * 1.2, []
        left, top = self.x + (self.width - sum(w)) / 2, rows[0][0].row if rows[0] else spread[0][1]
        xs, ys = [left], [self.y]
        for v in w:
            xs.append(xs[-1] + v)
        for v in heights:
            ys.append(ys[-1] + v)
        items = [(c, c.row, c.rows) for row in rows for c in row] + list(spread)
        texts = []
        for c, row, count in items:
            a, b = row - top, min(row - top + count, len(heights))
            x, y, cw, ch = xs[c.col - 1], ys[a], xs[c.col - 1 + c.cols] - xs[c.col - 1], ys[b] - ys[a]
            if c.fill in FILL:
                pdf.box(x, y, cw, ch, FILL[c.fill])
            grid.append((x, y, cw, ch))
            if c.target:
                self.later.append((len(pdf.pages) - 1, x, y, cw, ch, c.target, size if c.text == "000" else None))
                if c.text == "000":
                    continue
            color = "#ffffff" if c.fill == "head" else NAVY if c.head else INK
            base = y + (ch - len(c.lines) * lead) / 2 + lead * 0.78
            for j, ln in enumerate(c.lines):
                texts.append((x + PAD if c.left else x + cw / 2, base + j * lead, ln, size, c.bold, color, "left" if c.left else "center"))
        pdf.grid(grid)
        for t in texts:
            pdf.text(*t)
        self.y = ys[-1]

    def _long(self, rows, heights, size, w, head):
        """A group that is longer than a page: its shared cells are printed again on every page."""
        i, spread = 0, []
        while i < len(rows):
            j, used = i, 0
            while j < len(rows) and (j == i or self.y + used + heights[j] <= self.limit):
                used += heights[j]
                j += 1
            row = rows[0][0].row + i
            spread = [(c, row, c.row + c.rows - row) for part in rows[:i] for c in part if c.row + c.rows > row]
            self._draw(rows[i:j], heights[i:j], size, w, spread)
            i = j
            if i < len(rows):
                self.next_page()
                head()

    def sheet(self, sh, label):
        landscape, size, w = self._layout(sh)
        self.size = min(getattr(self, "size", 99), size * min(1, (A4[landscape] - 2 * MARGIN) / sum(w)))
        self.start(sh, landscape)
        self.pdf.bookmark(label, 0)
        self.body(sh, size, w)

    def body(self, sh, size, w):
        """The table, its notes and the signatures from the current position on."""
        blocks, current = sh.blocks(), []       # current: the section line and the headings that apply, in their order
        sizes = {id(rows): self._measure(rows, size, w) for kind, rows in blocks if kind in ("head", "rows")}
        page = self.limit - 34

        def is_section(kind, rows):
            """A shaded line over the whole table that names the rows below it."""
            return kind == "rows" and len(rows) == 1 and rows[0][0].cols == sh.ncols and bool(rows[0][0].fill)

        def heading():
            for kind, rows in current:
                if kind == "rows":
                    line = copy.copy(rows[0][0])
                    line.text += " (continued)"
                    rows = [[line]]
                    self._draw(rows, self._measure(rows, size, w), size, w)
                else:
                    self._draw(rows, sizes[id(rows)], size, w)

        def tail(i):
            """Height of what must follow block i on the same page."""
            h = 0
            for kind, rows in blocks[i:]:
                if kind == "head" or is_section(kind, rows):
                    h += sum(sizes[id(rows)])
                elif kind == "rows":        # rows that move to the next page as a whole take their headings along
                    rest = sum(sizes[id(rows)])
                    return h + (rest if h + rest <= page * 0.95 else page * 0.4)
                else:
                    return h
            return h

        closing = (SIGN if sh.sign else 0) + sum(len(wrap(t, self.width, 7.5)) * 9.5 + 4 for k, t in blocks if k == "note")
        final = max((i for i, (k, _) in enumerate(blocks) if k == "rows"), default=-1)
        ending = final                  # the last rows and the signatures share a page; the total never stands alone
        while ending > max(final - 3, 0) and blocks[ending - 1][0] == "rows" and len(blocks[ending - 1][1]) <= 3:
            ending -= 1

        def headed(i):
            """Whether block i is, or leads to, a heading of its own."""
            for kind, rows in blocks[i:]:
                if kind == "head":
                    return True
                if not is_section(kind, rows):
                    return False
            return False

        for i, (kind, rows) in enumerate(blocks):
            if kind == "gap":
                self.y += 9
                current[:] = [b for b in current if b[0] == "head"]
                continue
            if kind == "note":
                for ln in wrap(rows, self.width, 7.5):
                    if self.y + 12 > self.limit:
                        self.next_page()
                    self.y += 9.5
                    self.pdf.text(self.x, self.y, ln, 7.5, color=MUTED)
                self.y += 4
                continue
            height = sum(sizes[id(rows)])
            section = is_section(kind, rows)
            need = tail(i) if section or kind == "head" else height
            if kind == "rows" and ending <= i <= final:
                need = sum(sum(sizes[id(r)]) for _, r in blocks[i:final + 1]) + closing
            if self.y + need > self.limit and self.y > 60 and not (need > page and self.y + sum(sizes[id(rows)][:2]) < self.limit):
                self.next_page()
                if not headed(i):
                    if section:
                        current[:] = [b for b in current if b[0] == "head"]
                    heading()
            if section or kind == "head":
                current[:] = [b for b in current if b[0] != kind] + [(kind, rows)]
            if height > page * 0.6 and self.y + height > self.limit:
                self._long(rows, sizes[id(rows)], size, w, heading)
            else:
                self._draw(rows, sizes[id(rows)], size, w)
        self.signatures(sh.sign)

    def signatures(self, names):
        if not names:
            return
        if self.y + SIGN > self.limit:
            self.next_page()
        self.y += SIGN - 8
        for i, name in enumerate(names):
            self.pdf.text(self.x + self.width * (i + 0.5) / len(names), self.y, name, 9, True, align="center")

    def finish(self):
        pdf = self.pdf
        for page, x, y, w, h, target, size in self.later:
            if target in self.first:
                pdf.link(x, y, w, h, self.first[target], page)
                if size:
                    pdf.text(x + w / 2, y + h / 2 + size * 0.35, str(self.first[target] + 1), size, align="center", page=page)
        total = len(pdf.pages)
        for p, (w, h) in enumerate(pdf.sizes):
            pdf.line(MARGIN, h - 26, w - MARGIN, h - 26, RULE, page=p)
            pdf.text(MARGIN, h - 16, self.footer, 7, color=MUTED, page=p)
            pdf.text(w - MARGIN, h - 16, f"Page {p + 1} of {total}", 7, color=MUTED, align="right", page=p)
        return pdf.output(self.title)


def pdf_bytes(wb, title="", footer="", names=None):
    """
    The PDF of a workbook made with core.report_xlsx.Sheet.
    names: what to print for a name in letters this PDF cannot show, {name: "KV 69001"}
    """
    styles = {i: m.groups() for i, m in ((i, _STYLE.match(n)) for i, n in enumerate(wb._named_styles.names)) if m}
    sheets = [_Sheet(ws, styles, names or {}) for ws in wb.worksheets]
    labels = {}
    for sh in sheets:
        if sh.name == "Index":
            labels = {c.target: c.text for c in sh.cells() if c.target}
            _add_pages(sh)
    out = Printer(title, footer)
    for sh in sheets:
        out.sheet(sh, "Contents" if sh.name == "Index" else labels.get(sh.name, sh.name))
    return out.finish()
