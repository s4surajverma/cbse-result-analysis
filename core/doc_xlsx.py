"""
Excel files of the analysis pages.

One table per sheet where a table is long, with the headings and the KV names
frozen on the screen and repeated on every printed page. A sheet that is too
wide for one readable page is printed over several pages, each with the KV names
and the title; it is never shrunk until it cannot be read.
"""
import textwrap

from openpyxl.chart import BarChart, Reference, ScatterChart, Series
from openpyxl.chart.series import DataPoint
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.drawing.line import LineProperties
from openpyxl.formatting.rule import DataBarRule
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.pagebreak import Break

from core.report_doc import Kv
from core.report_xlsx import NAVY, TITLE_FILL, _style, index_sheet, internal_link, merge, new_workbook, safe_title, workbook_bytes

PAGE = {"landscape": (1062, 650), "portrait": (735, 975)}      # printable A4 area in pixels at 96 dpi
PAGE_W = PAGE["landscape"][0]
READABLE = 0.62         # smallest print scale before a sheet continues on further pages
_SIGNED = {True: "+0;-0;0", False: "+0.00;-0.00;0.00"}        # by "is a whole number", as on the screen: +1, +3.30


def _lines(text, width):
    return sum(max(1, len(textwrap.wrap(p, max(4, int(width) - 1)))) for p in str(text).split("\n"))


def _flat(t):
    """(columns, rows, number of leading columns to keep in view); the group becomes the first column."""
    if t["groups"] is None:
        return t["cols"], t["rows"], t["keys"], 0
    rows = [[name, *r] for name, _, members in t["groups"] for r in members]
    return [(t["group_label"], "t"), *t["cols"]], rows, t["keys"] + 1, 1


def _tables(block):
    """The tables a block becomes in Excel."""
    kind = block["type"]
    if kind == "table":
        return [block]
    if kind == "pair":
        return [t for t in block["tables"] if t]
    if kind == "columns":
        rows = [[i["rank"], Kv(i["name"]), i["value"], round(i["value"] - block["centre"], 2)] for i in block["items"]]
        return [{**_EMPTY, "keys": 2, "cols": [("Rank", "c"), ("Kendriya Vidyalaya", "t"), ("PI", "n"), ("PI vs region", "s")], "rows": rows}]
    if kind == "points":
        return [{**_EMPTY, "cols": [("Kendriya Vidyalaya", "t"), ("PI", "n"), ("Students ≥ 90% (%)", "n")], "rows": [[Kv(i["name"]), i["x"], i["y"]] for i in block["items"]]}]
    if kind == "kpis":
        return [{**_EMPTY, "title": "At a glance", "cols": [("Figure", "t"), ("Value", "n"), ("Detail", "c")], "rows": [list(i) for i in block["items"]]}]
    return []


_EMPTY = {"type": "table", "title": "", "groups": None, "group_label": "", "note": "", "keys": 1, "bold": set(), "marks": {}, "bars": set()}


def _widths(tables):
    """Column widths in characters that suit every table on the sheet."""
    out = []
    for t in tables:
        cols, rows, _, _ = _flat(t)
        for c, (head, kind) in enumerate(cols):
            longest = max((len(str(r[c])) for r in rows if r[c] is not None), default=0)
            word = max(len(w) for w in (head or " ").split(" "))
            if any(isinstance(r[c], Kv) for r in rows):
                w = min(max(longest * 0.93 + 2, 24), 56)        # capitals; one line per KV
            elif kind == "t":
                w = min(max(longest + 2, word + 3, 12), 44)
            else:
                w = min(max(longest + 2, word + 3, 8.5, len(head) / 3 + 2), 20)
            if c < len(out):
                out[c] = max(out[c], w)
            else:
                out.append(w)
    return out or [100]


def _px(widths):
    return sum(w * 7 + 5 for w in widths)


def _page_parts(widths, keys):
    """[(first, last)] columns of each printed page and the print scale (None: fit to one page)."""
    if PAGE_W / _px(widths) >= READABLE:
        return [(1, len(widths))], None
    lead, rest = _px(widths[:keys]), list(range(keys, len(widths)))
    for n in range(2, len(rest) + 1):
        target, parts, used = _px(widths[keys:]) / n, [[]], 0
        for c in rest:
            w = _px([widths[c]])
            if parts[-1] and used + w / 2 > target and len(parts) < n:
                parts.append([])
                used = 0
            parts[-1].append(c)
            used += w
        scale = PAGE_W / max(lead + _px([widths[c] for c in p]) for p in parts) * 0.97
        if scale >= READABLE:
            break
    return [((1 if i == 0 else p[0] + 1), p[-1] + 1) for i, p in enumerate(parts)], min(scale, 0.95)


class _Page:
    def __init__(self, wb, name, blocks, doc, title, note):
        self.wb, self.ws = wb, wb.create_sheet(name)
        self.tables = [t for b in blocks for t in _tables(b)]
        self.widths = _widths(self.tables)
        self.single = len(self.tables) == 1 and all(b["type"] not in ("kpis", "bullets") for b in blocks)
        self.keys = _flat(self.tables[0])[2] if self.single else 1
        if not self.single:         # room for the sentences above and between the tables
            self.widths[0] = max(self.widths[0], 30)
            if (short := 95 - sum(self.widths)) > 0:
                self.widths = [w + short / len(self.widths) for w in self.widths]
        self.parts, self.scale = _page_parts(self.widths, self.keys) if self.single else ([(1, len(self.widths))], None)
        self.row, self.head, self.extra, self.starts = 1, None, 0, []
        self.titles(doc, title, note)
        for b in blocks:
            (self.bullets if b["type"] == "bullets" else self.add_tables)(b)
        self.signature((doc["letterhead"] or {}).get("signatories") or [])
        self.finish(doc)

    # ------------------------------------------------------------ text rows
    def line(self, text, size=10, bold=False, color="000000", fill=None, center=False, italic=False):
        """A text over the columns of every printed page; the row grows with the text."""
        ws, height = self.ws, 0
        for i, (c1, c2) in enumerate(self.parts):
            if len(self.parts) > 1 and i == 0:
                c1 = self.keys + 1          # the KV column is printed on every page and stays free
            cell = ws.cell(self.row, c1, text)
            cell.font = Font(name="Calibri", size=size, bold=bold, italic=italic, color=color)
            cell.alignment = Alignment(horizontal="center" if center else "left", vertical="center", wrap_text=True)
            if fill:
                for c in range(c1, c2 + 1):
                    ws.cell(self.row, c).fill = fill
            merge(ws, self.row, c1, self.row, c2)
            height = max(height, _lines(text, sum(self.widths[c1 - 1:c2]) * 12 / size) * size * 1.35 + 3)
        ws.row_dimensions[self.row].height = round(height, 1)
        self.row += 1

    def titles(self, doc, title, note):
        lh = doc["letterhead"] or {}
        for key, size, bold in (("org", 13, True), ("office", 12, True), ("address", 10, False)):
            if lh.get(key):
                self.line(lh[key], size, bold, NAVY, center=True)
        self.line(f"{doc['title']}: {title}" if title != doc["title"] else title, 11, True, fill=TITLE_FILL, center=True)
        self.line(doc["context"], 10, fill=TITLE_FILL, center=True)
        if "Index" in self.wb.sheetnames:
            c = self.ws.cell(self.row, 1, "Index page")
            internal_link(c, "Index")
            c.font = Font(name="Calibri", size=9, color="0563C1", underline="single")
        self.row += 1
        if note:
            self.line(note, 9, color="404040", italic=True)

    def signature(self, names):
        if not names:
            return
        ws, last = self.ws, self.parts[0][1]
        start = self.keys + 1 if len(self.parts) > 1 else 1      # not in the columns that every page repeats
        self.row += 3
        span = max(1, (last - start + 1) // len(names))
        for i, name in enumerate(names):
            c1 = min(start + i * span, last)
            c2 = last if i == len(names) - 1 else c1 + span - 1
            c = ws.cell(self.row, c1, name)
            c.font = Font(name="Calibri", size=10, bold=True)
            c.alignment = Alignment(horizontal="center", vertical="bottom", wrap_text=True)
            merge(ws, self.row, c1, self.row, max(c1, c2))
        ws.row_dimensions[self.row].height = 30
        self.row += 1

    # --------------------------------------------------------------- blocks
    def bullets(self, b):
        if b["items"]:
            self.starts.append(self.row)
            self.row += 1
            self.line(b["title"], 11, True)
            for item in b["items"]:
                self.line("•  " + item, 10)

    def add_tables(self, b):
        if b["type"] in ("columns", "points"):
            self.line(b["title"], 11, True)
            if b["note"]:
                self.line(b["note"], 9, color="404040", italic=True)
        for t in _tables(b):
            self.table(t)
            if b["type"] in ("columns", "points"):
                self.chart(b, len(t["rows"]))

    def table(self, t):
        ws, wb = self.ws, self.wb
        cols, rows, _, shift = _flat(t)
        if not rows:
            return
        if not self.single:
            self.starts.append(self.row)
            self.row += 1
        if t["title"]:
            self.line(t["title"], 11, True)
        head = _style(wb, bold=True, fill="head", head=True)
        for c, (text, _) in enumerate(cols, 1):
            cell = ws.cell(self.row, c, text)
            cell.style = head
        ws.row_dimensions[self.row].height = max(_lines(h, self.widths[c]) for c, (h, _) in enumerate(cols)) * 13.5 + 6
        first = self.row + 1
        self.head = self.row
        for n, r in enumerate(rows):
            self.row += 1
            bold, tall = n in t["bold"], 1
            for c, v in enumerate(r, 1):
                kind = cols[c - 1][1]
                if v is None:
                    v = "—"
                elif isinstance(v, str):
                    v = str(v)
                    if cols[c - 1][0] == "School Code" and v.isdigit() and v[0] != "0":
                        v = int(v)
                    else:
                        tall = max(tall, _lines(v, self.widths[c - 1] * 1.12 + 1) if v else 1)
                mark = t["marks"].get((n, c - 1 - shift))
                cell = ws.cell(self.row, c, v)
                cell.style = _style(wb, bold, mark or ("totrow" if bold else None), kind == "t")
                if isinstance(v, (int, float)):
                    whole = float(v) == int(v)
                    if kind == "s":
                        cell.number_format = _SIGNED[whole]
                    elif not whole:
                        cell.number_format = "0.00"
            if tall > 1:
                ws.row_dimensions[self.row].height = tall * 13.5 + 3
        for c in t["bars"]:
            col = get_column_letter(c + 1 + shift)
            ws.conditional_formatting.add(f"{col}{first}:{col}{self.row}", DataBarRule("num", 0, "max", color="9DC3E6"))
        plain = len(rows) - len(t["bold"])
        if self.single and plain > 1 and all(b >= plain for b in t["bold"]):
            ws.auto_filter.ref = f"A{first - 1}:{get_column_letter(len(cols))}{first + plain - 1}"
        self.row += 1
        if t["note"]:
            self.line(t["note"], 9, color="404040", italic=True)

    # --------------------------------------------------------------- charts
    def chart(self, b, n):
        """An Excel chart to the right of the table with its figures (n rows from the row after the headings)."""
        ws, first = self.ws, self.head + 1
        ref = lambda col: Reference(ws, min_col=col, min_row=first, max_row=first + n - 1)  # noqa: E731
        if b["type"] == "columns":
            ch = BarChart()
            ch.type, ch.gapWidth = "col", 45
            sr = Series(ref(4), title="PI vs region")
            sr.graphicalProperties.solidFill = "2F6FD0"
            sr.invertIfNegative = False
            for i, it in enumerate(b["items"]):
                if it["value"] < b["centre"]:
                    pt = DataPoint(idx=i)
                    pt.graphicalProperties.solidFill = "D07A1C"
                    pt.invertIfNegative = False
                    sr.dPt.append(pt)
            ch.append(sr)
            ch.set_categories(ref(1))
            ch.x_axis.title, ch.y_axis.title = "Rank", "PI, points from the region"
            ch.x_axis.tickLblPos = "low"
        else:
            ch = ScatterChart()
            ch.style, ch.scatterStyle = 13, "lineMarker"
            sr = Series(ref(3), ref(2), title="KVs")
            sr.marker.symbol, sr.marker.size = "circle", 7
            sr.marker.graphicalProperties.solidFill = "2F6FD0"
            sr.marker.graphicalProperties.line.solidFill = "FFFFFF"
            sr.graphicalProperties.line.noFill = True
            ch.append(sr)
            xs = [i["x"] for i in b["items"]]
            ch.x_axis.scaling.min, ch.x_axis.scaling.max = int(min(xs) // 5 * 5), int(max(xs) // 5 * 5 + 5)
            ch.y_axis.scaling.min = 0
            ch.x_axis.majorGridlines = None
            ch.x_axis.title, ch.y_axis.title = b["x"], "Students ≥ 90% (%)"
        ch.x_axis.delete = ch.y_axis.delete = False
        ch.y_axis.majorGridlines.spPr = GraphicalProperties(ln=LineProperties(solidFill="D9D9D9", w=6350))
        ch.title, ch.legend = b["title"], None
        for title in (ch.title, ch.x_axis.title, ch.y_axis.title):
            title.overlay = False
        ch.width, ch.height = 19, 10.5
        ws.add_chart(ch, f"{get_column_letter(len(self.widths) + 2)}{first + 1}")
        self.extra = 13         # default columns covered by the chart, for the print area

    def _breaks(self, page):
        """Start a new printed page where a table or text would otherwise be cut in two."""
        ws = self.ws
        height = lambda a, b: sum((ws.row_dimensions[r].height or 15) * 96 / 72 for r in range(a, b))  # noqa: E731
        used = height(1, self.starts[0]) if self.starts else 0
        for a, b in zip(self.starts, self.starts[1:] + [self.row]):
            h = height(a, b)
            if used + h > page and used:
                ws.row_breaks.append(Break(id=a - 1))
                used = 0
            used = (used + h) % page

    def finish(self, doc):
        ws = self.ws
        for i, w in enumerate(self.widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        width = _px(self.widths) + self.extra * 64
        side = "portrait" if width <= 800 else "landscape"
        ws.page_setup.orientation = side
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_margins.left = ws.page_margins.right = 0.3
        ws.page_margins.top, ws.page_margins.bottom = 0.45, 0.6
        ws.page_margins.header = ws.page_margins.footer = 0.3
        ws.print_options.horizontalCentered = True
        ws.print_area = f"A1:{get_column_letter(len(self.widths) + self.extra)}{max(self.row, 30) if self.extra else self.row}"
        if self.single:
            ws.print_title_rows = f"{self.head}:{self.head}"
            ws.freeze_panes = f"{get_column_letter(self.keys + 1)}{self.head + 1}"
        if self.scale:
            ws.page_setup.scale = int(self.scale * 100)
            ws.print_title_cols = f"A:{get_column_letter(self.keys)}"
            ws.page_setup.pageOrder = "overThenDown"
            for c1, _ in self.parts[1:]:
                ws.col_breaks.append(Break(id=c1 - 1))
        elif not self.single:
            scale = min(1, PAGE[side][0] / width * 0.97)
            ws.page_setup.scale = int(scale * 100)
            self._breaks(PAGE[side][1] / scale)
        else:
            ws.sheet_properties.pageSetUpPr.fitToPage = True
            ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        for part, text in ((ws.oddFooter.left, doc.get("footer", "").replace("&", "&&")), (ws.oddFooter.center, "Page &P of &N"), (ws.oddFooter.right, "&A")):
            part.text, part.size = text, 8
        ws.sheet_view.zoomScale = 90


def _plan(doc):
    """[(sheet name, section, blocks)] in reading order; blocks with the same sheet name share a sheet."""
    order = {}
    for s in doc["sections"]:
        for b in s["blocks"]:
            name = b.get("sheet") or s["sheet"]
            order.setdefault(safe_title(name), (s, []))[1].append(b)
    return [(name, s, blocks) for name, (s, blocks) in order.items() if any(_tables(b) for b in blocks) or any(b.get("items") for b in blocks)]


def xlsx_bytes(doc):
    wb = new_workbook()
    plan = _plan(doc)
    lh = {k: v for k, v in (doc["letterhead"] or {}).items() if k != "signatories"}
    if len(plan) > 1:
        def contents(section, blocks):
            titles = [t["title"] for b in blocks for t in _tables(b) if t["title"]] or [b["title"] for b in blocks if b.get("title")]
            return titles[0] if len(titles) == 1 else section["title"]
        ix = index_sheet(wb, lh, [doc["title"], doc["context"]], [(contents(s, blocks), name) for name, s, blocks in plan],
                         columns=("Sl. No.", "Contents", "Sheet"))
        ix.finish([9, 70, 32], 0, landscape=False)
    for name, s, blocks in plan:
        _Page(wb, name, blocks, doc, s["title"], s["note"])
    return workbook_bytes(wb)
