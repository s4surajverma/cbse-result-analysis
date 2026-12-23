"""
Print set-up of the single-year Excel workbooks.

Runs once over the finished workbook, so every sheet gets the same treatment:
A4 paper, one page wide, column headings repeated on every printed page, page
numbers, the school name on every sheet and a signature line. The student
sheets are too wide for one readable page and are printed two pages wide with
roll number and name repeated.
"""
import re
import textwrap

from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.pagebreak import Break

from core.report_settings import clean_settings

# A4 minus the margins set below, in pixels at 96 dpi
_PAGE_W = {"portrait": 735, "landscape": 1062}
_PAGE_H = {"portrait": 990, "landscape": 660}

# Column widths (characters) by heading; long subject names wrap instead of widening the column
_WIDTHS = {
    "roll no": 10.5, "name": 23, "student name": 26, "teacher name": 24, "section": 8, "stream": 13, "gender": 7.5,
    "status": 13, "result": 13, "subject": 17, "marks": 6.5, "grade": 6.5, "total marks": 7.5, "total": 7, "percentage": 9.5,
    "%": 8, "rank": 6, "failed subjects": 60,
}
_WIDE = ("Student_Details", "Overall_Toppers", "90Plus_", "A1_")
_BY_HEADING = _WIDE + ("Subject_Toppers", "Failure_Analysis")


def _px(ws, c1, c2):
    dims = ws.column_dimensions
    return sum((dims[get_column_letter(c)].width or 8.43) * 7 + 5 for c in range(c1, c2 + 1))


def _heading(ws, col, rows):
    """Lowest filled heading cell of a column."""
    for r in reversed(rows):
        v = ws.cell(r, col).value
        if v not in (None, ""):
            return str(v).strip().lower()
    return ""


def _lines(text, width):
    """Printed lines of a wrapped cell (Excel wraps between words)."""
    return sum(max(1, len(textwrap.wrap(part, max(4, int(width) - 1)))) for part in str(text).split("\n"))


def _grow_rows(ws, first, cols=None):
    """Row heights for wrapped text; rows are only ever made taller."""
    titles = {(m.min_row, m.min_col) for m in ws.merged_cells.ranges if m.max_col > m.min_col}   # spread over columns
    for r in range(first, ws.max_row + 1):
        need = 0
        for c in ws[r][:cols]:
            if isinstance(c.value, str) and c.value and (r, c.column) not in titles:
                n = _lines(c.value, ws.column_dimensions[get_column_letter(c.column)].width or 8.43)
                need = max(need, n * (c.font.sz or 10) * 1.35 + 2 if n > 1 else 0)
        if need > (ws.row_dimensions[r].height or 15):
            ws.row_dimensions[r].height = round(need, 1)


def _set_widths(ws, header):
    for c in range(1, ws.max_column + 1):
        w = _WIDTHS.get(_heading(ws, c, header))
        if w and ws.title.startswith("Student_Details") and _heading(ws, c, header) == "subject":
            w = 22      # two pages wide: room for the long names on two lines
        if w:
            ws.column_dimensions[get_column_letter(c)].width = w
    _grow_rows(ws, header[-1] + 1)
    if len(header) == 2:        # two-line group headings such as "Best 5 (Excl Information Technology)"
        ws.row_dimensions[header[0]].height = max(ws.row_dimensions[header[0]].height or 0, 28)


def _signature(ws, names, last_col):
    row = ws.max_row + 4
    n = len(names)
    span = max(1, last_col // n)
    for i, name in enumerate(names):
        c1 = 1 + i * span
        c2 = last_col if i == n - 1 else c1 + span - 1
        cell = ws.cell(row, c1, name)
        cell.font = Font(name="Calibri", size=11, bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="bottom")
        if c2 > c1:
            ws.merge_cells(start_row=row, start_column=c1, end_row=row, end_column=c2)


def _name_the_school(ws, school, address, year):
    """
    The line below every title reads "School, address | Class X | Year 2026".
    Returns the title rows of further tables on the sheet (toppers: main five, best five).
    """
    head = ", ".join(x for x in (school, address) if x)
    old = str(ws["A2"].value or "")
    text = old if not year or "Year" in old else " | ".join(x for x in (old, f"Year {year}") if x)
    new = " | ".join(x for x in (head, text) if x)
    more = []
    for r in range(2, ws.max_row + 1):
        c = ws.cell(r, 1)
        if r == 2 or (old and c.value == old):
            c.value = new
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            if r > 2:
                more.append(r - 1)
    return more


def _split_titles(ws, name_col, split, last_col, class_line, school_line):
    """Student sheet, two pages wide: each page gets the complete title above its own columns."""
    title = ws["A1"].value
    for rng in [m for m in ws.merged_cells.ranges if m.max_row <= 2]:
        ws.unmerge_cells(str(rng))
    for r, first, rest in ((1, title, school_line), (2, class_line, title)):
        font, fill = ws.cell(r, 1).font.copy(), ws.cell(r, 1).fill.copy()
        for c1, c2, text in ((1, name_col, first), (name_col + 1, split - 1, rest), (split, last_col, rest)):
            for c in range(c1, c2 + 1):
                ws.cell(r, c).fill = fill
            cell = ws.cell(r, c1, text)
            cell.font = font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.merge_cells(start_row=r, start_column=c1, end_row=r, end_column=c2)


def _break_before_blocks(ws, scale, orientation):
    """Section-wise subject sheet: start a new page instead of splitting a subject's table."""
    limit = _PAGE_H[orientation] / scale
    starts = [r for r in range(4, ws.max_row + 1)
              if re.search(r"\[\w+\]\s*$", str(ws.cell(r, 1).value or "")) or
              str(ws.cell(r, 1).value or "").strip().startswith("Shift ")]
    # a "Shift 1" heading stays with the first subject below it
    starts = [r for i, r in enumerate(starts) if i == 0 or starts[i - 1] != r - 1]
    height = lambda a, b: sum((ws.row_dimensions[r].height or 15) * 96 / 72 for r in range(a, b))
    used = height(1, starts[0]) if starts else 0
    for i, r in enumerate(starts):
        h = height(r, starts[i + 1] if i + 1 < len(starts) else ws.max_row + 1)
        if used + h > limit and used:
            ws.row_breaks.append(Break(id=r - 1))
            used = 0
        used += h


def finish_workbook(wb, school_name="", exam_year="", settings=None):
    st = clean_settings(settings)
    school = str(school_name or "").strip()
    footer_name = " · ".join(x for x in (school, str(exam_year or "").strip()) if x).replace("&", "&&")
    for ws in wb.worksheets:
        name = ws.title
        first = int(re.sub(r"\D", "", str(ws.freeze_panes or "A4"))) or 4      # first data row
        blocks = name.startswith("SecSubject")
        header = [] if blocks else list(range(4 if first > 4 else 3, first))
        last_col = ws.max_column
        if header and name.startswith(_BY_HEADING):
            _set_widths(ws, header)
        if ws["B4"].value == "No. of students":      # summary sheets: the row label is the long column
            ws.column_dimensions["A"].width = 34
            _grow_rows(ws, first, 1)
        class_line = str(ws["A2"].value or "")
        tables = _name_the_school(ws, school, st["address"], exam_year)
        if not name.startswith("Index"):
            _signature(ws, st["signatories"], last_col)

        width = _px(ws, 1, last_col)
        orientation = "portrait" if width <= _PAGE_W["portrait"] * 1.25 else "landscape"
        page = _PAGE_W[orientation]
        ws.page_setup.orientation = orientation
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_margins.left = ws.page_margins.right = 0.3
        ws.page_margins.top, ws.page_margins.bottom = 0.45, 0.6
        ws.page_margins.header = ws.page_margins.footer = 0.3
        ws.print_options.horizontalCentered = True
        ws.print_area = f"A1:{get_column_letter(last_col)}{ws.max_row}"
        if header and not tables:       # several tables: each has its own headings
            ws.print_title_rows = f"{header[0]}:{header[-1]}"

        name_col = next((c for c in range(1, min(6, last_col) + 1) if header and _heading(ws, c, header) == "name"), 0)
        split = 0
        if name.startswith("Student_Details") and name_col and page / width < 0.6:
            # two pages wide: break between two three-column groups, as evenly as possible
            groups = [c for c in range(name_col + 1, last_col + 1) if _heading(ws, c, header) in ("subject", "total marks")]
            keys = _px(ws, 1, name_col)
            split = min(groups, key=lambda c: max(_px(ws, 1, c - 1), keys + _px(ws, c, last_col)), default=0)
        if split:
            widest = max(_px(ws, 1, split - 1), _px(ws, 1, name_col) + _px(ws, split, last_col))
            ws.page_setup.scale = max(10, min(100, int(page / widest * 96)))
            ws.col_breaks.append(Break(id=split - 1))
            ws.print_title_cols = f"A:{get_column_letter(name_col)}"
            ws.page_setup.pageOrder = "overThenDown"
            _split_titles(ws, name_col, split, last_col, class_line, ", ".join(x for x in (school, st["address"]) if x))
        elif blocks or tables:
            scale = min(1.0, page / width * 0.96)
            ws.page_setup.scale = int(scale * 100)
            if blocks:
                _break_before_blocks(ws, scale, orientation)
            for r in tables:        # every table on its own page, below its own title and headings
                ws.row_breaks.append(Break(id=r - 1))
        else:
            ws.sheet_properties.pageSetUpPr.fitToPage = True
            ws.page_setup.fitToWidth = 1
            ws.page_setup.fitToHeight = 0

        if name_col:
            ws.freeze_panes = f"{get_column_letter(name_col + 1)}{first}"
        for part, text in ((ws.oddFooter.left, footer_name), (ws.oddFooter.center, "Page &P of &N"), (ws.oddFooter.right, "&A")):
            part.text = text
            part.size = 8
