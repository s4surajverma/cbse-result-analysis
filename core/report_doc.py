"""
A report as plain data, written to Excel (core/doc_xlsx.py) or PDF (core/doc_pdf.py).

document: {"title", "context", "letterhead", "sections": [section, …]}
section:  {"title", "note", "sheet", "blocks": [block, …]}
blocks:   kpis, bullets, columns (chart), points (chart), pair (two small tables side by side), table

Both writers get the same tables, so a figure cannot differ between the Excel and the PDF file.
"""


class Kv(str):
    """A KV name in a table: the full name in Excel, the short name where space is limited."""

    def __new__(cls, full, short=""):
        s = super().__new__(cls, full)
        s.short = short or full
        return s


def number(v):
    """A figure as shown on the screen: 71, 70.50, 99.61."""
    if v is None or v == "":
        return "—" if v is None else ""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return str(v)
    return str(int(v)) if float(v) == int(v) else f"{v:.2f}"


def signed(v):
    if not isinstance(v, (int, float)):
        return number(v)
    return ("+" if v > 0 else "−" if v < 0 else "") + number(abs(v))


def table(title, cols, rows=None, *, groups=None, group_label="Group", sheet=None, note="", keys=1, bold=(), marks=None, bars=()):
    """
    cols:   [(heading, kind)] — kind t text, c short centred text, n number, s signed difference
    rows:   lists of values; None is printed as "—"
    groups: [(heading, note, rows)] instead of rows — a heading line above each group, a first column in Excel
    keys:   leading columns repeated when a wide table continues on another page
    bold:   numbers of the total rows; marks: {(row, column): "good" | "bad"}; bars: columns shown with a bar
    """
    for r in rows or [x for g in groups or [] for x in g[2]]:
        if len(r) != len(cols):
            raise ValueError(f"{title}: {len(r)} values for {len(cols)} columns")
    return {"type": "table", "title": title, "cols": list(cols), "rows": rows, "groups": groups, "group_label": group_label,
            "sheet": sheet, "note": note, "keys": keys, "bold": set(bold), "marks": marks or {}, "bars": set(bars)}


def kpis(items):
    return {"type": "kpis", "items": items}


def bullets(title, items):
    return {"type": "bullets", "title": title, "items": list(items)}


def pair(left, right):
    return {"type": "pair", "tables": [left, right]}


def section(title, blocks, note="", sheet=None):
    return {"title": title, "note": note, "sheet": sheet or title, "blocks": [b for b in blocks if b]}
