"""
The reports of one school (core/excel_export.py) as a PDF file.

The PDF is printed from the same sheets that are saved as Excel, so both files
hold the same figures. The layout is made for paper: a student is always on one
line of the page (each subject with its marks and grade is one column), the rows
of one teacher, section or subject stay together, headings are repeated on every
page, and a contents page shows where every report begins.
"""
import re

from core.pdf_writer import printable
from core.report_doc import number
from core.report_settings import clean_settings, sheet_group
from core.sheet_pdf import BREAK, FILL, NAVY, SIGN, SIZES, Cell, Printer

FILL.update({"band": "#f4f7fb", "fail": "#ffdede", "absent": "#ffeeda"})
_ROW = {"1F3864": "total", "E2EFDA": "total", "EDF2F9": "band", "FFCCCC": "fail", "FFE0CC": "absent"}      # row colours of the sheets
_HEAD = ("2E75B6", "5B9BD5")
_CLASS_LINE = "F2F2F2"
_LEFT = ("name", "student name", "teacher name", "teacher", "designation", "subject", "failed subjects", "class/stream")
_HEADINGS = {"percentage": "%", "pass%": "Pass %", "avg%": "Avg. %", "avg %": "Avg. %", "max mrk": "Max. marks", "min mrk": "Min. marks", "nxw": "N×W",
             "reg": "Regd", "abst": "Abst", "app": "App", "pass": "Pass", "comp": "Comp", "fail": "Fail", "max": "Max.", "min": "Min.",
             "failed subjects": "Failed subjects"}
_LABEL = re.compile(r"^(.+?)\s*(?:-|(?<=\]))\s*(Boys|Girls|Total)$")      # "Section A - Boys", "Class X [Main 5 Subjects] Total"
_CLASS = re.compile(r"\s*(?:[-—:]\s*)?\(?Class (?:XII|X)\)?(?=\s|$)")
CONTENTS_FROM = 4       # shorter files need no contents page

# Names on the contents page: (beginning of the sheet name, name)
_NAMES = [
    ("School_Summary", "School summary"), ("Student_Details", "Student list with marks"), ("Stream_Analysis", "Stream-wise analysis"),
    ("Section_Analysis", "Section-wise analysis"), ("SecSubject", "Section-wise subject analysis"), ("Shift_Analysis", "Shift-wise analysis"),
    ("Teacher-Subject", "Teacher-wise analysis: subjects"), ("Teacher-Section", "Teacher-wise analysis: sections"),
    ("Overall_Toppers", "Top 10 students"), ("Subject_Toppers", "Subject toppers"), ("90Plus_Main", "90% and above in main subjects"),
    ("90Plus_Best", "90% and above in best 5 subjects"), ("A1_All", "A1 in all subjects"), ("A1_Main", "A1 in main subjects"),
    ("A1_Best", "A1 in best 5 subjects"), ("Failure_Analysis", "Failure analysis"),
]


def _fill(cell):
    return cell.fill.start_color.rgb[-6:] if cell is not None and cell.fill.fill_type == "solid" else ""


def _value(cell):
    """A figure as in the Excel file; the % sign is left out because the heading has it."""
    v = cell.value
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return number(round(v * 100, 2) if cell.number_format in ("0%", "0.00%") else v)
    return "" if v is None else str(v).strip()


# ------------------------------------------------------------------ reading
class _Table:
    """One table of a worksheet: titles above it, columns and rows."""

    def __init__(self, titles, cols):
        self.titles, self.cols, self.rows = titles, cols, []      # cols: [[group, heading, column numbers]], rows: [(fill, {column: text})]

    def text(self, row, col):
        """A cell; a subject is one cell of two lines: the name, then its code, marks and grade."""
        parts = [row[1].get(c, "") for c in col[2]]
        if len(parts) == 1:
            return str(int(parts[0])) if col[1] == "Marks" and parts[0].isdigit() else parts[0]
        subject, marks, grade = parts
        name, code = re.match(r"(.*?)\s*(\(\d+\))?$", subject).groups()
        marks = str(int(marks)) if marks.isdigit() else marks
        figures = " ".join(x for x in (code, " · ".join(y for y in (marks, grade) if y)) if x)
        return BREAK.join(x for x in (name, figures) if x)

    def drop_empty(self):
        """Leave out columns that hold nothing at all, such as the stream in Class X."""
        self.cols = [c for c in self.cols if c[0] or any(self.text(r, c) for r in self.rows)]


def _read(ws):
    """The tables of a worksheet, from top to bottom."""
    spans, covered = {}, set()
    for m in ws.merged_cells.ranges:
        spans[m.min_row, m.min_col] = (m.max_row - m.min_row + 1, m.max_col - m.min_col + 1)
        covered.update((r, c) for r in range(m.min_row, m.max_row + 1) for c in range(m.min_col, m.max_col + 1) if (r, c) != (m.min_row, m.min_col))
    lines = {}
    for (r, c), cell in sorted(ws._cells.items()):
        if (r, c) not in covered and cell.value not in (None, "") and r > 2:
            lines.setdefault(r, {})[c] = cell
    tables, titles, skip = [], [], 0
    for r, row in lines.items():
        if r < skip:
            continue
        first = min(row)
        fill = _fill(ws._cells.get((r, 1)))
        if spans.get((r, first), (1, 1))[1] > 3 and len(row) == 1:      # a line across the table
            if fill != _CLASS_LINE:
                titles.append(_value(row[first]))
        elif fill in _HEAD:
            depth = max(spans.get((r, c), (1, 1))[0] for c in row)
            below, cols = lines.get(r + 1, {}) if depth > 1 else {}, []
            for c, cell in row.items():
                wide, head = spans.get((r, c), (1, 1))[1], _value(cell)
                inner = [(x, _value(below[x])) for x in range(c, c + wide) if x in below]
                if [h for _, h in inner] == ["Subject", "Marks", "Grade"]:
                    cols.append(["", head, [x for x, _ in inner]])
                elif inner:
                    cols += [[head, h, [x]] for x, h in inner]
                else:
                    cols.append(["", head, [c]])
            tables.append(_Table(titles, cols))
            titles, skip = [], r + depth
        elif tables:
            tables[-1].rows.append((_ROW.get(fill, ""), {c: _value(cell) for c, cell in row.items()}))
    return tables


# ------------------------------------------------------------------ layout
def _split_labels(table, heading):
    """"Section A - Boys" becomes two columns, so that the three rows of a section are one group."""
    found = [_LABEL.match(row[1].get(1, "")) for row in table.rows]
    if not found or not all(found):
        return 0
    for (_, texts), m in zip(table.rows, found):
        texts[0], texts[1] = re.sub(rf"^(\[|{heading} )|\]$", "", m[1].strip()).replace(" [", BREAK), m[2]
    table.cols[0][1] = "B/G"
    table.cols.insert(0, ["", heading, [0]])
    return 1


class _Page:
    """A report as the printer needs it: titles, blocks of rows and signatures."""
    code, students, compact = "", None, False

    def __init__(self, name, title, head, sign=()):
        """head: [(line above the title, text size)]"""
        self.name, self.title, self.head, self.sign, self.ncols, self._blocks = name, title, head, list(sign), 0, []
        self.head_sizes = [size for _, size in head]

    @property
    def titles(self):
        return [(text, 0, True, False) for text, _ in self.head] + [(self.title, 0, True, True)]

    def cells(self):
        return (c for kind, rows in self._blocks if kind in ("head", "rows") for row in rows for c in row)

    def blocks(self):
        return self._blocks

    def add(self, kind, rows):
        self._blocks.append((kind, rows))
        if kind == "head":
            self.ncols = max(c.col + c.cols - 1 for row in rows for c in row)


def _cell(row, col, text, rows=1, cols=1, bold=False, fill="", left=False, head=False, target=None):
    return Cell(row, col, rows, cols, text, ("h" if head else "d", "1" if bold else "0", fill, "L" if left else "C", "", ""), target)


def _heading(cols):
    """One or two heading rows; neighbouring columns of a group get a common heading."""
    names = [_HEADINGS.get(h.lower(), h) for _, h, _ in cols]
    if not any(g for g, _, _ in cols):
        return [[_cell(0, i + 1, h, fill="head", head=True) for i, h in enumerate(names)]]
    top, low, i = [], [], 0
    while i < len(cols):
        g, n = cols[i][0], 1
        if not g:
            top.append(_cell(0, i + 1, names[i], rows=2, fill="head", head=True))
        else:
            while i + n < len(cols) and cols[i + n][0] == g:
                n += 1
            top.append(_cell(0, i + 1, g, cols=n, fill="head", head=True))
            low += [_cell(1, i + k + 1, names[i + k], fill="subhead", head=True) for k in range(n)]
        i += n
    return [top, low]


def _rows(table, rows, keys=0):
    """Rows that stay together; the first `keys` columns are printed once for all of them."""
    out = []
    for i, row in enumerate(rows):
        line, fill = [], row[0]
        for j, col in enumerate(table.cols):
            if j < keys and i:
                continue
            left = col[1].lower() in _LEFT or (j < keys and j == 0)
            text = table.text(row, col)
            if j < keys:
                line.append(_cell(0, j + 1, text, rows=len(rows), bold=j == 0, left=left))
            else:
                line.append(_cell(i, j + 1, text, bold=fill in ("total", "fail"), fill=fill, left=left))
        out.append(line)
    return out


def _groups(table, keys):
    """The rows cut where the text of the first `keys` columns changes."""
    out, last = [], None
    for row in table.rows:
        now = [table.text(row, c) for c in table.cols[:keys]]
        if now != last or out[-1][-1][0] == "total":
            out.append([])
        out[-1].append(row)
        last = now
    return out


def _section(ncols, text):
    return [[_cell(0, 1, text, cols=ncols, bold=True, fill="subhead", head=True)]]


def _summary(page, table, heading):
    keys = _split_labels(table, heading)
    page.add("head", _heading(table.cols))
    for rows in _groups(table, 1) if keys else [[r] for r in table.rows]:
        page.add("rows", _rows(table, rows, keys))


def _teachers(page, table):
    table.drop_empty()
    keys = next(i for i, c in enumerate(table.cols) if c[1] == "Category")
    page.add("head", _heading(table.cols))
    for rows in _groups(table, keys):
        page.add("rows", _rows(table, rows, keys))


def _by_section(page, tables):
    """Section-wise subject analysis: one table with the subject in the first column."""
    cols = [["", "Subject", [0]]] + tables[0].cols
    page.add("head", _heading(cols))
    for t in tables:
        for title in t.titles[:-1]:
            page.add("rows", _section(len(cols), title))
        t.cols = cols
        for fill, texts in t.rows:
            texts[0] = re.sub(r"\s*\[(\w+)\]$", r" (\1)", t.titles[-1])
        t.rows = [("", texts) for _, texts in t.rows]
        page.add("rows", _rows(t, t.rows, 1))


def _toppers(page, tables):
    """Main five and best five: two tables with the same columns."""
    used = [c for c in tables[0].cols if any(t.text(r, c) for t in tables for r in t.rows)]
    for i, t in enumerate(tables):
        t.cols = used
        if len(tables) > 1:
            title = t.titles[-1] if t.titles else page.title
            part = re.search(r"\((.+?)\)", title)
            page.add("rows", _section(len(used), part[1] if part else title))
        page.add("head", _heading(used))
        page.add("rows", _rows(t, t.rows))
        if i < len(tables) - 1:
            page.add("gap", [])
    if len(tables) > 1:
        page.title = "TOP 10 STUDENTS"


def _list(page, table, keys=0):
    table.drop_empty()
    page.add("head", _heading(table.cols))
    for rows in _groups(table, keys) if keys else [[r] for r in table.rows]:
        page.add("rows", _rows(table, rows, keys))


def _subject(page, tables):
    """The result in a subject; its students follow in two columns."""
    page.add("head", _heading(tables[0].cols))
    for row in tables[0].rows:
        page.add("rows", _rows(tables[0], [row]))
    if len(tables) > 1 and tables[1].rows:
        page.students, table = _Page("", "", []), tables[1]
        page.students.add("head", _heading(table.cols))
        page.students.add("rows", _rows(table, table.rows))
        page.students.sign, page.sign = page.sign, []


def _page(ws, head, year, sign):
    """(class, name on the contents page, page) of a worksheet."""
    name, group, tables = ws.title, sheet_group(ws.title), _read(ws)
    title = re.sub(r"\[(\w+)\]", r"(\1)", _CLASS.sub("", str(ws["A1"].value or ""))).replace(">=", "≥").strip()
    if name.startswith("School_Summary"):
        title = "SCHOOL PROFICIENCY REPORT"
    cls = str(ws["A2"].value or "").split("|")[0].strip()
    label = next((text for start, text in _NAMES if name.startswith(start)), "Subject: " + title.split(": ", 1)[-1])
    page = _Page(name, title, head + [(f"{cls} · Year {year}" if year else cls, 11)], sign)
    if name.startswith("SecSubject"):
        _by_section(page, tables)
    elif name.startswith("Overall_Toppers"):
        _toppers(page, tables)
    elif group == "subjects":
        _subject(page, tables)
    elif group == "teachers":
        _teachers(page, tables[0])
    elif group in ("summary", "sections", "shifts", "streams"):
        _summary(page, tables[0], {"summary": "Subjects counted", "sections": "Section", "shifts": "Shift"}.get(group, ""))
    else:
        page.compact = group == "students"
        _list(page, tables[0], int(name.startswith("Subject_Toppers")))
    return cls, label, page


def _contents(pages, head):
    """What the file holds, with page numbers that can be clicked."""
    page = _Page("Contents", "CONTENTS", head)
    page.add("head", _heading([["", h, []] for h in ("No.", "Report", "Page")]))
    classes, last = {cls for cls, _, _ in pages}, None
    for i, (cls, label, p) in enumerate(pages):
        if len(classes) > 1 and cls != last:
            page.add("rows", _section(3, cls))
            last = cls
        page.add("rows", [[_cell(0, 1, str(i + 1)), _cell(0, 2, label, left=True, target=p.name), _cell(0, 3, "000", target=p.name)]])
    return page


def _replace_unprintable(pages):
    """A name typed in Hindi cannot be shown with the letters of this PDF: a number stands for it and a note explains it."""
    known = {}
    for page in pages:
        heads, found = {}, False
        for c in page.cells():
            if c.head:
                heads[c.col] = c.text
            elif not printable(c.text):
                kind = "Teacher" if "teacher" in heads.get(c.col, "").lower() else heads.get(c.col, "Name")
                c.text = known.setdefault((kind, c.text), f"{kind} {sum(k == kind for k, _ in known) + 1}*")
                found = True
        if found:
            page.add("note", "* Typed in letters this PDF cannot show, such as Hindi. The Excel file shows them.")


# ----------------------------------------------------------------- printing
class _SchoolPrinter(Printer):
    def body(self, sh, size, w):
        super().body(sh, size, w)
        if sh.students:
            self._students(sh.students)

    def _students(self, sh, gutter=20, few=8):
        """The students of a subject in two columns, so that the wide page is used; a short list stays in one."""
        (_, head), (_, rows) = sh.blocks()
        x, width, n = self.x, self.width, len(rows)
        pair = n > few
        room, sign, best = (width - gutter) / 2, SIGN if sh.sign else 0, None
        self.y += 18
        for size in SIZES[:5]:      # a little smaller when the list and the signatures then end on this page
            w = self._needs(sh, size)[2]
            spare = room - sum(w)
            w = [v + spare / len(w) if spare > 0 else v * room / sum(w) for v in w]
            top, tall = self._measure(head, size, w), self._measure(rows, size, w)
            best = best or (size, w)
            if self.y + 7 + sum(top) + sum(tall[:(n + 1) // 2 if pair else n]) + sign <= self.limit:
                break
        else:
            size, w = best
            top, tall = self._measure(head, size, w), self._measure(rows, size, w)

        def column(right, a, b):
            y = self.y
            if a < b:
                if pair:
                    self.x, self.width = x + right * (room + gutter), room
                self._draw(head, top, size, w)
                self._draw(rows[a:b], tall[a:b], size, w)
            y, self.x, self.width, self.y = self.y, x, width, y
            return y

        def fill(a, space):
            while a < n and tall[a] <= space:
                space -= tall[a]
                a += 1
            return a

        if self.y + sum(top) + 7 + min(sum(tall[:4]), 60) > self.limit:
            self.next_page()
            self.y += 8
        self.pdf.text(x + width / 2, self.y, f"Students: {n}, highest marks first", 9.5, True, NAVY, "center")
        self.y += 7
        i = 0
        while i < n:
            space = self.limit - self.y - sum(top)
            half = i + (n - i + 1) // 2 if pair else n
            if sum(tall[i:half]) + sign <= space:       # the rest and the signatures: two columns of equal length
                self.y = max(column(0, i, half), column(1, half, n))
                break
            if pair:                                    # full columns; the signatures never stand alone on the next page
                b = min(fill(fill(i, space), space), n - 6)
                a = min(fill(i, space), b)
                if a > i:
                    self.y = max(column(0, i, a), column(1, a, b))
                    i = b
            self.next_page()
        self.signatures(sh.sign)


def pdf_bytes(wb, school="", year="", settings=None, title="Result analysis"):
    """The PDF of a workbook of core/excel_export.py, before its Excel print set-up."""
    st, year = clean_settings(settings), str(year or "").strip()
    head = [(school or "Result analysis", 13)] + [(st["address"], 9)] * bool(st["address"] and printable(st["address"]))
    sign = [s for s in st["signatories"] if printable(s)]
    pages = [_page(ws, head, year, sign) for ws in wb.worksheets if not ws.title.startswith("Index")]
    _replace_unprintable([p for _, _, p in pages])
    out = _SchoolPrinter(title, " · ".join(x for x in (school, year) if x))
    classes = {cls for cls, _, _ in pages}
    several = len(classes) > 1
    if len(pages) >= CONTENTS_FROM:
        line = " · ".join(([] if several else [c for c in classes if c]) + ([f"Year {year}"] if year else []))
        out.sheet(_contents(pages, head + [(line, 11)] * bool(line)), "Contents")
    for cls, label, page in pages:
        out.sheet(page, f"{cls}: {label}" if several else label)
    return out.finish()
