"""Excel and PDF files of the Regional Analysis: every row and every column, whatever fits on the screen."""
import base64
import io
import json
import re
import subprocess
import sys
import zlib
from collections import Counter

import openpyxl
import pytest

from core import doc_pdf, doc_xlsx, pdf_writer, regional, ro_analysis_export as export, worker_api
from core.kv_names import add_short_names, short_name
from core.report_doc import Kv, number, signed, section, table
from tests.test_analytics import _region
from tests.test_result_reports import assert_neutral

SCOPES = [*export.SECTIONS, "all", "kv:10", "kv:all", "cmp"]
PLACES = ["AFS BIHTA PATNA", "KANKAR BAGH PATNA", "NO 2 ITI CAMPUS DARBHANGA", "O N G C ANKLESHWAR", "BSF CAMP KISHANGANJ", "ARARIA", "SAHARSA", "JAMALPUR MUNGER"]


def _state(cls="CLASS_XII", kvs=8, **kw):
    """The analysis of a region; the results of eight KVs are repeated under other names for a larger one."""
    insts, ds = _region(8, cls, **kw)
    for i, inst in enumerate(insts[:8]):
        inst["name"] = f"PM SHRI KENDRIYA VIDYALAYA {PLACES[i]} BIHAR"
        inst["kv_code"] = str(69001 + i)
    for k in range(8, kvs):
        insts.append({"id": 100 + k, "kv_code": str(69001 + k), "name": f"KENDRIYA VIDYALAYA SECTOR {k} PATNA BIHAR"})
        ds.append(dict(ds[k % 8], kv={"id": 100 + k}))
    a = regional.analyze(insts, ds, cls, "2025")
    return {"analysis": a, "profiles": {int(d["kv"]["id"]): d["profile"] for d in ds}, "authorized": [int(i["id"]) for i in insts]}


@pytest.fixture(scope="module")
def state():
    return _state()


@pytest.fixture(scope="module")
def big():
    return _state(kvs=70)


def _args(scope):
    return {"region_name": "Patna", "kv_ids": [10, 12, 15]} if scope == "cmp" else {"region_name": "Patna"}


# --------------------------------------------------------------------------- reading the files back
_SYMBOL = {code: ch for ch, (code, _) in pdf_writer._SYMBOL.items()}


def _pdf(data):
    """[[(x, y, width, text), …] for each page], y measured from the top."""
    pages, heights = [], [float(h) for h in re.findall(rb"/MediaBox \[0 0 [\d.]+ ([\d.]+)\]", data)]
    for m in re.finditer(rb"/Length (\d+) /Filter /FlateDecode >>\nstream\n", data):
        ops, items = zlib.decompress(data[m.end():m.end() + int(m.group(1))]).decode("latin-1"), []
        for line in ops.split("\n"):
            if not line.startswith("BT"):
                continue
            x, y = map(float, re.search(r"([-\d.]+) ([-\d.]+) Td", line).groups())
            text, width = "", 0
            for font, size, raw in re.findall(r"/(F\d) ([\d.]+) Tf \(((?:\\.|[^\\)])*)\) Tj", line):
                b = re.sub(r"\\(\d{3}|.)", lambda k: chr(int(k.group(1), 8)) if len(k.group(1)) == 3 else k.group(1), raw).encode("latin-1")
                run = "".join(_SYMBOL[c] for c in b) if font == "F3" else b.decode("cp1252")
                text += run
                width += pdf_writer.text_width(run, float(size), font == "F2")
            items.append((x, heights[len(pages)] - y, width, text))
        pages.append(items)
    return pages


def _words(texts):
    return Counter(w for t in texts for w in str(t).split())


def _tables(doc):
    for s in doc["sections"]:
        for b in s["blocks"]:
            yield from b["tables"] if b["type"] == "pair" else [b] if b["type"] == "table" else []


def _rows(t):
    return [r for g in t["groups"] for r in g[2]] if t["groups"] is not None else t["rows"]


def _wide(cols, rows):
    head = [("Rank", "c"), ("Kendriya Vidyalaya", "t")] + [(f"Subject {j}", "n") for j in range(cols)]
    body = [[i + 1, Kv(f"KENDRIYA VIDYALAYA PLACE{i}", f"Place{i}")] + [f"r{i}c{j}" for j in range(cols)] for i in range(rows)]
    return {"title": "Wide table", "context": "", "letterhead": {}, "footer": "", "stem": "x",
            "sections": [section("Wide", [table("Every value", head, body, keys=2, note="End of the table.")])]}


# --------------------------------------------------------------------------- tables wider and longer than a page
@pytest.mark.parametrize("cols,rows", [(40, 130), (24, 45), (7, 300), (60, 3)])
def test_pdf_holds_every_cell_of_a_large_table(cols, rows):
    pages = _pdf(doc_pdf.pdf_bytes(_wide(cols, rows)))
    cells = Counter(t for p in pages for *_, t in p if re.fullmatch(r"r\d+c\d+", t))
    assert cells == Counter(f"r{i}c{j}" for i in range(rows) for j in range(cols)), "each value once, none missing"
    for page in pages:
        on = [t for *_, t in page]
        if any(re.fullmatch(r"r\d+c\d+", t) for t in on):
            assert "Rank" in on and "Vidyalaya" in " ".join(on), "headings on every page"
            for x, y, w, t in page:       # the KV's name stands on the same line as its values
                m = re.fullmatch(r"r(\d+)c\d+", t)
                if m:
                    assert any(n == f"Place{m.group(1)}" and abs(ny - y) < 0.6 for _, ny, _, n in page)


@pytest.mark.parametrize("cols,rows", [(40, 130), (24, 45), (60, 3)])
def test_excel_prints_every_column_of_a_large_table(cols, rows):
    wb = openpyxl.load_workbook(io.BytesIO(doc_xlsx.xlsx_bytes(_wide(cols, rows))))
    ws = wb.active
    cells = Counter(c.value for r in ws.iter_rows() for c in r if isinstance(c.value, str) and re.fullmatch(r"r\d+c\d+", c.value))
    assert cells == Counter(f"r{i}c{j}" for i in range(rows) for j in range(cols))
    area = openpyxl.utils.range_boundaries(ws.print_area.split("!")[-1].replace("$", ""))
    assert area[2] >= cols + 2 and area[3] >= rows + 1, "the whole table is inside the print area"
    # the columns of one printed page, with the repeated name column, fit the paper at the chosen size
    scale = (ws.page_setup.scale or 100) / 100
    width = [doc_xlsx._px([ws.column_dimensions[openpyxl.utils.get_column_letter(c)].width]) for c in range(1, area[2] + 1)]
    keys, cuts = sum(width[:2]), [0, *sorted(b.id for b in ws.col_breaks.brk), area[2]]
    assert len(cuts) > 2 or ws.sheet_properties.pageSetUpPr.fitToPage
    for i, (a, b) in enumerate(zip(cuts, cuts[1:])):
        if len(cuts) > 2:
            assert (sum(width[a:b]) + (keys if i else 0)) * scale <= doc_xlsx.PAGE["landscape"][0] * 1.01
    assert ws.print_title_cols and ws.print_title_rows and ws.freeze_panes


# --------------------------------------------------------------------------- the real sections
@pytest.mark.parametrize("scope", SCOPES)
def test_every_figure_is_in_both_files(state, scope):
    doc = export.build(state, scope, **_args(scope))
    name, pdf = export.export(state, scope, "pdf", **_args(scope))
    pages = _pdf(pdf)
    have = _words(t for p in pages for *_, t in p)
    want = _words(pdf_writer.clean(doc_pdf._cell(v, k)) for t in _tables(doc) for r in _rows(t) for v, (_, k) in zip(r, t["cols"]))
    assert not want - have, f"missing in the PDF: {list((want - have).items())[:5]}"
    for page in pages:
        for x, y, w, t in page:
            assert x >= 0 and x + w <= pdf_writer.A4[1] + 0.5 and 0 <= y <= pdf_writer.A4[0], f"outside the page: {t}"
    _, data = export.export(state, scope, "xlsx", **_args(scope))
    wb = openpyxl.load_workbook(io.BytesIO(data))
    have = Counter(number(c.value) for ws in wb for r in ws.iter_rows() for c in r if c.value is not None)
    for t in _tables(doc):
        for r in _rows(t):
            for v in r:
                if v not in (None, ""):
                    assert number(v) in have, f"{t['title']}: {v!r} missing in Excel"
    assert_neutral(name + " " + " ".join(t for p in pages for *_, t in p), f"PDF {scope}")
    assert_neutral(" ".join(wb.sheetnames) + " ".join(str(c.value) for ws in wb for r in ws.iter_rows() for c in r if c.value), f"Excel {scope}")


def test_subject_matrix_of_seventy_kvs(big):
    """Each PI stands in the row of its KV and the column of its subject, on whichever page it falls."""
    a, found = big["analysis"], {}
    doc = export.build(big, "sb", region_name="Patna")
    doc["sections"][0]["blocks"] = [b for b in doc["sections"][0]["blocks"] if b["type"] == "table" and b["title"].endswith(": PI")]
    assert len(doc["sections"][0]["blocks"]) == 1
    names = {"Region": 0, **{r["short"]: r["kv_id"] for r in a["rankings"]}}
    assert len(names) == 70 + 1
    for page in _pdf(doc_pdf.pdf_bytes(doc)):
        heads = [(x + w / 2, re.search(r"\((\d{3})\)", t).group(1)) for x, y, w, t in page if re.search(r"\((\d{3})\)$", t)]
        rows = [(y, names[t]) for x, y, w, t in page if t in names]
        for x, y, w, t in page:
            kv = [k for ry, k in rows if abs(ry - y) < 0.6]
            col = [c for hx, c in heads if abs(hx - x - w / 2) < 1]
            if kv and col:
                assert (kv[0], col[0]) not in found
                found[kv[0], col[0]] = t
    pi = {(int(k), s["code"]): number(s["pi"]) for k, subs in {0: a["subjects"], **a["kv_subjects"]}.items() for s in subs}
    assert len(found) == (70 + 1) * len(a["subjects"])
    assert {k: v for k, v in found.items() if v != "—"} == pi


def test_all_six_subject_figures_and_every_kv_page(big):
    titles = [t["title"] for t in _tables(export.build(big, "sb", region_name="Patna"))]
    for what in ("PI", "Pass %", "Failure rate", "Failures", "Appeared", "Rank"):
        assert any(t.lower().endswith(": " + what.lower()) or f": {what.lower()}" in t.lower() for t in titles), what
    _, data = export.export(big, "kv:all", "xlsx", region_name="Patna")
    assert len(openpyxl.load_workbook(io.BytesIO(data)).sheetnames) == 70 + 1       # one sheet for each KV, and the index


@pytest.mark.parametrize("cls", ["CLASS_X", "CLASS_XII"])
def test_downloads_through_the_engine(cls):
    insts, ds = _region(4, cls)
    payload = {"cache_key": f"x-{cls}", "institutions": insts, "datasets": ds, "class_level": cls, "exam_year": "2025"}
    worker_api.dispatch("ro_analyze", json.dumps(payload))
    ask = {"cache_key": f"x-{cls}", "region_name": "Patna", "letterhead": {"signatories": ["Assistant Commissioner", "Deputy Commissioner"]}}
    for fmt, magic in (("pdf", b"%PDF-"), ("xlsx", b"PK")):
        res = json.loads(worker_api.dispatch("ro_analysis_export", json.dumps(dict(ask, scope="all", format=fmt))))
        data = base64.b64decode(res["file_b64"])
        assert data.startswith(magic) and res["filename"].endswith(f"_Complete_(RO_PATNA).{fmt}")
        if fmt == "pdf":
            assert "Deputy Commissioner" in " ".join(t for *_, t in _pdf(data)[-1])
    for bad in ({"scope": "kv:555"}, {"scope": "cmp", "kv_ids": [10, 555]}):
        with pytest.raises(regional.RegionAuthorizationError):
            worker_api.dispatch("ro_analysis_export", json.dumps(dict(ask, format="pdf", **bad)))


def test_pdf_needs_no_excel_package():
    code = "import sys; from core import ro_analysis_export, doc_pdf; sys.exit(any(m.split('.')[0] in ('openpyxl', 'pandas') for m in sys.modules))"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


def test_pdf_pages_open_in_order():
    """The table of page positions in the file is exact, so every PDF reader opens it."""
    data = doc_pdf.pdf_bytes(_wide(30, 50))
    start = int(data.rsplit(b"startxref\n", 1)[1].split(b"\n")[0])
    assert data[start:start + 4] == b"xref"
    for i, m in enumerate(re.findall(rb"(\d{10}) 00000 n", data[start:]), 1):
        assert data[int(m):].startswith(b"%d 0 obj" % i)
    assert len(re.findall(rb"/Type /Page ", data)) == len(_pdf(data))


# --------------------------------------------------------------------------- short names
def test_short_names():
    assert short_name("PM SHRI KENDRIYA VIDYALAYA A F S BIHTA PATNA BIHAR") == "AFS Bihta Patna"
    assert short_name("K V NO 2 ITI CAMPUS RAMNGR DARBHANGA BIHAR") == "KV No 2 ITI Campus Ramngr Darbhanga"
    rows = add_short_names([{"name": "KENDRIYA VIDYALAYA ARARIA BR"}, {"name": "PM SHRI KENDRIYA VIDYALAYA ARARIA BIHAR"}, {"name": ""}])
    assert rows[0]["short"] != rows[1]["short"], "two KVs never look the same"
    assert rows[2]["short"] == ""


def test_names_of_kvs_are_never_cut(state):
    doc = export.build(state, "rk", region_name="Patna")
    text = " ".join(t for p in _pdf(doc_pdf.pdf_bytes(doc)) for *_, t in p)
    for r in state["analysis"]["rankings"]:
        assert r["short"] in text


def test_excel_shows_figures_as_the_screen_does(state):
    _, data = export.export(state, "rk", "xlsx", region_name="Patna")
    ws = openpyxl.load_workbook(io.BytesIO(data)).active
    shown = {c.number_format for r in ws.iter_rows() for c in r if isinstance(c.value, float) and c.value != int(c.value)}
    assert shown == {"0.00", "+0.00;-0.00;0.00"}


def test_findings_say_how_many_more(big):
    notes = big["analysis"]["insights"]
    listed = [o for o in notes["observations"] + notes["review"] if " more." in o]
    assert listed and all(re.search(r" and \d+ more\.$", o) for o in listed)
    assert not any("KV(s)" in o or "…" in o for o in notes["observations"] + notes["review"])
    assert signed(-1.5) == "−1.50"
