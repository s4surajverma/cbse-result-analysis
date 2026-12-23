"""
Formatting helpers for the Excel reports (Regional Office
reports and the KV historical comparison report).

Every sheet follows one layout: letterhead (organisation, office, address),
report title lines, a bordered multi-row header with merged cells, data rows
(optionally grouped Boys / Girls / Total), a highlighted total row and a
signature block. Sheets carry an "Index page" link back to the Index sheet,
frozen headers and print settings (landscape, fit to page width, header rows
repeated on every printed page).

Performance: the reports run inside the browser (Pyodide), so cells are
styled with registered NamedStyles (one assignment per cell) and merges skip
openpyxl's per-cell re-formatting (borders are applied before merging).
"""
import io
import zipfile

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, NamedStyle, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.cell_range import CellRange
from openpyxl.worksheet.hyperlink import Hyperlink

NAVY = "1F3864"
BLUE = "2F5597"
HEAD_FILL = PatternFill("solid", start_color="1F3864", end_color="1F3864")
SUBHEAD_FILL = PatternFill("solid", start_color="D9E2F3", end_color="D9E2F3")
TITLE_FILL = PatternFill("solid", start_color="EEF3FA", end_color="EEF3FA")
TOTAL_FILL = PatternFill("solid", start_color="E2EFDA", end_color="E2EFDA")
TOT_ROW_FILL = PatternFill("solid", start_color="F2F2F2", end_color="F2F2F2")
GOOD_FILL = PatternFill("solid", start_color="E2EFDA", end_color="E2EFDA")
BAD_FILL = PatternFill("solid", start_color="FCE4D6", end_color="FCE4D6")
_thin = Side(style="thin", color="808080")
BORDER = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)
RIGHT = Alignment(horizontal="right", vertical="center")

_FILLS = {None: None, "total": TOTAL_FILL, "totrow": TOT_ROW_FILL, "good": GOOD_FILL, "bad": BAD_FILL,
          "head": HEAD_FILL, "subhead": SUBHEAD_FILL, "title": TITLE_FILL}
_FILL_KEY = {id(v): k for k, v in _FILLS.items() if v is not None}
_LINK_FONT = Font(name="Calibri", size=9, color="0563C1", underline="single")


def safe_title(title):
    bad = '[]:*?/\\'
    t = "".join("-" if c in bad else c for c in str(title)).strip()
    return t[:31] or "Sheet"


def new_workbook():
    wb = Workbook()
    wb.remove(wb.active)
    wb._kvs_styles = set()
    return wb


def _style(wb, bold=False, fill=None, left=False, size=10, head=False, link=False):
    """Name of a registered NamedStyle for this combination (registered on first use)."""
    fkey = fill if isinstance(fill, str) or fill is None else _FILL_KEY.get(id(fill))
    name = f"kvs_{'h' if head else 'd'}{int(bold)}{fkey or ''}{'L' if left else 'C'}{size}{'k' if link else ''}"
    reg = getattr(wb, "_kvs_styles", None)
    if reg is None:
        reg = wb._kvs_styles = set()
    if name not in reg:
        ns = NamedStyle(name=name)
        if link:
            ns.font = Font(name="Calibri", size=size, bold=bold, color="0563C1", underline="single")
        else:
            ns.font = Font(name="Calibri", size=size, bold=bold or head, color="FFFFFF" if fkey == "head" else "000000")
        ns.border = BORDER
        ns.alignment = LEFT if left else CENTER
        if _FILLS.get(fkey) is not None:
            ns.fill = _FILLS[fkey]
        wb.add_named_style(ns)
        reg.add(name)
    return name


def internal_link(cell, sheet_name):
    """Hyperlink to cell A1 of another sheet of the same workbook."""
    cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'{sheet_name}'!A1")


def merge(ws, r1, c1, r2, c2):
    """Merge a range without openpyxl's per-cell clean-up (cells are already styled and empty)."""
    if r1 == r2 and c1 == c2:
        return
    # Added straight to the range set: openpyxl's add() scans every existing range and its
    # MergedCellRange re-styles edge cells — both unnecessary here.
    ws.merged_cells.ranges.add(CellRange(min_col=c1, min_row=r1, max_col=c2, max_row=r2))


def report_file(wb, stem, fmt="xlsx", footer="", names=None):
    """(file name, bytes) of a workbook made with Sheet, as "xlsx" or printed as "pdf" with the same tables."""
    if fmt == "xlsx":
        return stem + ".xlsx", workbook_bytes(wb)
    if fmt == "pdf":
        from core.sheet_pdf import pdf_bytes
        return stem + ".pdf", pdf_bytes(wb, stem.replace("_", " "), footer, names)
    raise ValueError("Unknown file type.")


def workbook_bytes(wb):
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def zip_bytes(files):
    """files: [(filename, bytes)] → bytes of a .zip archive."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(name, data)
    return buf.getvalue()


class Sheet:
    """A worksheet written top to bottom with a row cursor."""

    def __init__(self, wb, title, ncols, letterhead=None, titles=(), code="", index_link=True):
        self.wb = wb
        self.ws = wb.create_sheet(safe_title(title))
        self.ncols = max(2, ncols)
        self.row = 1
        self.header_rows = None
        lh = letterhead or {}
        right = []
        if code:
            right.append(code)
        if index_link and "Index" in wb.sheetnames:
            right.append("__index__")
        lines = [x for x in ((lh.get("org", ""), 13, True), (lh.get("office", ""), 12, True),
                             (lh.get("address", ""), 10, False)) if x[0]]
        for i, (text, size, bold) in enumerate(lines):
            has_tag = i < len(right) and self.ncols > 4
            self._merged_line(text, Font(name="Calibri", size=size, bold=bold, color=NAVY), self.ncols - 2 if has_tag else self.ncols)
            if has_tag:
                self._right_tag(right[i])
            self.row += 1
        for tag in right[len(lines) if self.ncols > 4 else 0:]:
            self._right_tag(tag)
            self.row += 1
        for t in titles:
            if t:
                c = self._merged_line(t, Font(name="Calibri", size=11, bold=True, color="000000"), self.ncols)
                c.fill = TITLE_FILL
                self.row += 1
        self.row += 1

    # ------------------------------------------------------------------ basics
    def _merged_line(self, text, font, width):
        ws = self.ws
        c = ws.cell(self.row, 1, text)
        c.font = font
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        if width > 1:
            merge(ws, self.row, 1, self.row, width)
        ws.row_dimensions[self.row].height = 18
        return c

    def _right_tag(self, tag):
        ws = self.ws
        col = max(1, self.ncols - 1)
        if tag == "__index__":
            c = ws.cell(self.row, col, "Index page")
            internal_link(c, "Index")
            c.font = _LINK_FONT
        else:
            c = ws.cell(self.row, col, tag)
            c.font = Font(name="Calibri", size=9, bold=True, color=BLUE)
        c.alignment = Alignment(horizontal="right", vertical="center")
        merge(ws, self.row, col, self.row, self.ncols)

    def note(self, text, italic=True, bold=False, size=9):
        c = self.ws.cell(self.row, 1, text)
        c.font = Font(name="Calibri", size=size, italic=italic, bold=bold, color="404040")
        c.alignment = LEFT
        merge(self.ws, self.row, 1, self.row, self.ncols)
        self.row += 1

    def blank(self, n=1):
        self.row += n

    # ------------------------------------------------------------------ header
    def header(self, rows, fill="head"):
        """
        rows: list of header rows; each a list of cells — text, or (text, colspan, rowspan).
        Laid out like an HTML table header (row spans reserve cells below).
        """
        ws = self.ws
        style = _style(self.wb, bold=True, fill="head" if fill in ("head", HEAD_FILL) else "subhead", head=True)
        start = self.row
        taken = set()
        for ri, cells in enumerate(rows):
            r = start + ri
            col = 1
            for cell in cells:
                text, cs, rs = (cell, 1, 1) if not isinstance(cell, tuple) else (cell + (1, 1))[:3]
                while (r, col) in taken:
                    col += 1
                for rr in range(r, r + rs):
                    for cc in range(col, col + cs):
                        taken.add((rr, cc))
                        ws.cell(rr, cc).style = style
                ws.cell(r, col).value = text
                if cs > 1 or rs > 1:
                    merge(ws, r, col, r + rs - 1, col + cs - 1)
                col += cs
            ws.row_dimensions[r].height = 30 if ri == 0 else 22
        self.header_rows = (start, start + len(rows) - 1)
        self.row = start + len(rows)

    # -------------------------------------------------------------------- rows
    def data(self, values, bold=False, fill=None, left_cols=(), size=10, link=None, fills=None):
        """
        Write one bordered data row. left_cols: 1-based columns aligned left.
        fills: optional {col: fill} overriding the row fill for single cells.
        """
        ws, wb = self.ws, self.wb
        r = self.row
        center = _style(wb, bold, fill, False, size)
        left = _style(wb, bold, fill, True, size)
        for i, v in enumerate(values, start=1):
            c = ws.cell(r, i, v)
            if fills and i in fills:
                c.style = _style(wb, bold, fills[i], i in left_cols, size)
            else:
                c.style = left if i in left_cols else center
        for i in range(len(values) + 1, self.ncols + 1):
            ws.cell(r, i).style = center
        if link:
            col, target = link
            c = ws.cell(r, col)
            internal_link(c, target)
            c.style = _style(wb, bold, fill, col in left_cols, size, link=True)
        self.row += 1
        return r

    def full_row(self, text, bold=True, fill=None, left=False):
        ws = self.ws
        st = _style(self.wb, bold, fill, left)
        for i in range(1, self.ncols + 1):
            ws.cell(self.row, i).style = st
        ws.cell(self.row, 1).value = text
        merge(ws, self.row, 1, self.row, self.ncols)
        self.row += 1

    def merge_down(self, cols, first_row, nrows):
        if nrows < 2:
            return
        for c in cols:
            merge(self.ws, first_row, c, first_row + nrows - 1, c)

    def group(self, lead, rows, lead_left=(), fill_last=True, total=False, lead_block=False):
        """
        Write rows that share leading cells (e.g. Sl. No. / KV name over B, G, Tot rows).
        lead: values of the shared leading columns; rows: the remaining values of each row.
        lead_block: merge all leading columns into one block (used for region total labels);
        otherwise each leading column is merged down separately.
        """
        first = self.row
        n = len(lead)
        for i, vals in enumerate(rows):
            is_last = i == len(rows) - 1
            fill = "total" if total else ("totrow" if (is_last and fill_last and len(rows) > 1) else None)
            self.data((list(lead) if i == 0 else [None] * n) + list(vals), bold=total or (is_last and len(rows) > 1),
                      fill=fill, left_cols=lead_left)
        if lead_block and (n > 1 or len(rows) > 1):
            merge(self.ws, first, 1, first + len(rows) - 1, n)
        else:
            self.merge_down(range(1, n + 1), first, len(rows))

    def signature(self, signatories, gap=2):
        if not signatories:
            return
        self.row += gap
        ws = self.ws
        ws.signature = (self.row, list(signatories))          # read by core/sheet_pdf.py
        n = len(signatories)
        span = max(1, self.ncols // n)
        for i, s in enumerate(signatories):
            col = 1 + i * span
            end = self.ncols if i == n - 1 else col + span - 1
            c = ws.cell(self.row, col, s)
            c.font = Font(name="Calibri", size=10, bold=True)
            c.alignment = Alignment(horizontal="center", vertical="bottom")
            if end > col:
                merge(ws, self.row, col, self.row, end)
        ws.row_dimensions[self.row].height = 30
        self.row += 1

    # ------------------------------------------------------------------ finish
    def finish(self, widths, freeze_cols=0, landscape=True):
        ws = self.ws
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        if self.header_rows:
            first_data = self.header_rows[1] + 1
            ws.freeze_panes = f"{get_column_letter(freeze_cols + 1)}{first_data}"
            ws.print_title_rows = f"{self.header_rows[0]}:{self.header_rows[1]}"
        ws.page_setup.orientation = "landscape" if landscape else "portrait"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_options.horizontalCentered = True
        ws.page_margins.left = ws.page_margins.right = 0.3
        ws.page_margins.top = ws.page_margins.bottom = 0.5
        ws.oddFooter.center.text = "Page &P of &N"
        ws.oddFooter.center.size = 8
        ws.sheet_view.zoomScale = 90
        return ws


def index_sheet(wb, letterhead, titles, entries, ncols=3, columns=("Sl. No.", "Report", "Sheet")):
    """
    First sheet: letterhead, titles and a hyperlinked list of the report sheets.
    entries: [(label, sheet_name)] or [(label, sheet_name, extra)].
    """
    sh = Sheet(wb, "Index", ncols, letterhead, titles, index_link=False)
    wb.move_sheet(sh.ws, offset=-wb.index(sh.ws))
    sh.header([list(columns)[:ncols]])
    for i, e in enumerate(entries, 1):
        label, target = e[0], e[1]
        extra = list(e[2:]) if len(e) > 2 else [target]
        sh.data([i, label] + extra, left_cols=(2,), link=(2, target))
    return sh


def fmt_num(v):
    if v is None:
        return None
    if isinstance(v, float):
        r = round(v, 2)
        return int(r) if r == int(r) else r
    return v
