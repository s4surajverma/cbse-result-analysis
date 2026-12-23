"""Every report of the Result Reports page as Excel and PDF: the same tables in both, ready to print."""
import base64
import io
import json
import re
import zipfile
import zlib

import openpyxl
import pytest

from core import history_excel, ro_excel, ro_history, ro_reports, worker_api
from core.report_doc import number
from tests.test_result_reports import _region_data, assert_neutral
from tests.test_ro_analysis_export import PLACES, _pdf, _words

SECTIONS = {"CLASS_X": ["ov", "gr", "sb", "bg", "tp", "a1", "ls", "cm", "stp", "kvs"],
            "CLASS_XII": ["ov", "gr", "sb", "bg", "tp", "a1", "ls", "cm", "st", "stp", "kvs"]}
FILES = [*ro_excel.REPORTS, "history", *(f"{c}:{s}" for c, names in SECTIONS.items() for s in names)]


@pytest.fixture(scope="module")
def data():
    insts = [{"id": i, "kv_code": str(69000 + i), "name": f"PM SHRI KENDRIYA VIDYALAYA {PLACES[i % 8]} SHIFT {i} BIHAR", "state": "BIHAR"} for i in range(1, 11)]
    return {"institutions": insts, "datasets": _region_data("CLASS_X", 2025, range(1, 10), 31) + _region_data("CLASS_XII", 2025, range(1, 8), 32),
            "history": _region_data("CLASS_X", 2024, range(1, 9), 33) + _region_data("CLASS_X", 2023, range(2, 9), 34),
            "exam_year": "2025", "region_name": "Testpur"}


def _report(data, **kw):
    d = dict(data, **kw)
    return ro_reports.build_year_report(d["institutions"], d["datasets"], d["exam_year"], d["region_name"], history=d["history"])


@pytest.fixture(scope="module")
def report(data):
    return _report(data)


def _region_of(data, kvs):
    """The nine Class X results repeated under other names, for a larger region."""
    insts = [{"id": i, "kv_code": str(69000 + i), "name": f"KENDRIYA VIDYALAYA SECTOR {i} PATNA BIHAR", "state": "BIHAR"} for i in range(1, kvs + 1)]
    x = data["datasets"][:9]
    return _report(data, institutions=insts, datasets=[dict(x[i % 9], kv={"id": i + 1}) for i in range(kvs)], history=[])


@pytest.fixture(scope="module")
def make(data, report):
    done = {}

    def one(what, fmt):
        if (what, fmt) not in done:
            if what == "history":
                h = ro_history.compare(data["institutions"], data["datasets"] + data["history"], "CLASS_X", ["2023", "2024", "2025"], "Testpur")
                done[what, fmt] = history_excel.ro_workbook(h, {}, fmt)
            elif ":" in what:
                cls, section = what.split(":")
                done[what, fmt] = ro_excel.section_file(report, cls, section, fmt, code=report["classes"][cls]["subjects"][0]["code"])
            else:
                done[what, fmt] = ro_excel.report_files(report, what, fmt)
        return done[what, fmt]
    return one


def _book(data):
    return openpyxl.load_workbook(io.BytesIO(data))


@pytest.mark.parametrize("what", FILES)
def test_pdf_holds_everything_the_excel_file_holds(make, what):
    (excel, x), (pdf, p) = make(what, "xlsx"), make(what, "pdf")
    assert excel[:-5] == pdf[:-4] and excel.endswith(".xlsx") and pdf.endswith(".pdf") and p.startswith(b"%PDF-")
    assert_neutral(excel)
    pages = _pdf(p)
    shown = _words(t[3] for page in pages for t in page)
    for ws in _book(x):
        contents = ws.title == "Index"
        cells = [c for row in ws.iter_rows() for c in row if c.value is not None]
        last = max(c.column for c in cells)
        # links back to the index, and the column with sheet names, are of use in Excel only
        texts = [number(c.value) for c in cells if not (c.hyperlink and not contents) and not (contents and c.column == last and c.column > 2)]
        lost = {w: n for w, n in _words(texts).items() if shown[w] < n}
        assert not lost, (ws.title, lost)
    sizes = [float(s) for s in re.findall(r"/F\d ([\d.]+) Tf", _stream_text(p))]
    assert min(sizes) >= 6.4
    for (w, h), page in zip(_sizes(p), pages):
        assert all(x >= 0 and x + width <= w and 0 < y < h for x, y, width, _ in page)
        assert any(re.match(r"Page \d+ of \d+$", t[3]) for t in page)
    assert_neutral(" ".join(t[3] for page in pages for t in page), what)


def _sizes(p):
    return [(float(w), float(h)) for w, h in re.findall(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", p)]


def _stream_text(p):
    return "\n".join(zlib.decompress(p[m.end():m.end() + int(m.group(1))]).decode("latin-1")
                     for m in re.finditer(rb"/Length (\d+) /Filter /FlateDecode >>\nstream\n", p))


@pytest.mark.parametrize("what", ["tables", "CLASS_XII:tp"])
def test_contents_page_names_the_right_pages(make, what):
    p = make(what, "pdf")[1]
    pages, first = _pdf(p), {}
    for x, y, _, text in pages[0]:
        first.setdefault(round(y), []).append((x, text))
    rows = {label.split(":")[0]: int(page) for label, page in
            ((sorted(r)[1][1], sorted(r)[-1][1]) for r in first.values() if len(r) >= 3) if re.match(r"1[02] \w", label) and page.isdigit()}
    assert len(rows) >= 5
    for code, page in rows.items():
        assert f"TABLE {code}" in [t[3] for t in pages[page - 1]], (code, page)
    kids = [int(k) for k in re.findall(rb"(\d+) 0 R", re.search(rb"/Kids \[([^]]*)\]", p).group(1))]
    targets = {kids.index(int(k)) + 1 for k in re.findall(rb"/Dest \[(\d+) 0 R /Fit\]", p)}
    assert set(rows.values()) <= targets                 # a click on the contents opens the page


@pytest.mark.parametrize("kvs", [27, 28, 40, 41, 42, 43, 44, 45, 46, 47, 60])
def test_total_never_stands_alone_and_groups_stay_together(data, kvs):
    rep = _region_of(data, kvs)
    pages = _pdf(ro_excel.section_file(rep, "CLASS_X", "bg", "pdf")[1])
    assert sum("SECTOR" in t[3] for page in pages for t in page) == kvs
    assert sum("SECTOR" in t[3] for t in pages[-1]) >= 3 and any(t[3] == "KVS RO TESTPUR" for t in pages[-1])
    for page in _pdf(ro_excel.section_file(rep, "CLASS_X", "ov", "pdf")[1]):
        texts = [t[3] for t in page]
        assert texts.count("B") == texts.count("G") == texts.count("Tot") > 0
        assert "Name of the KV" in texts                 # headings on every page


def test_one_table_has_the_columns_of_the_screen(report):
    def sheets(cls, section):
        code = report["classes"][cls]["subjects"][0]["code"]
        return {ws.title: [c.value for row in ws.iter_rows() for c in row if c.value is not None] for ws in _book(ro_excel.section_file(report, cls, section, code=code)[1])}
    XII = report["classes"]["CLASS_XII"]
    everyone = next(v for k, v in sheets("CLASS_XII", "tp").items() if k == "12 E")
    assert any("Stream" in str(v) for v in everyone) and all(any(t["name"] in str(v) for v in everyone) for t in XII["toppers"])
    lists = sheets("CLASS_X", "ls")
    assert "vs region" in next(iter(sheets("CLASS_X", "kvs").values()))
    assert all("Pass %" in v for k, v in lists.items() if re.match(r"10 [G-K]", k)) and "12 N" in lists
    assert "Marks in %" in " ".join(str(v) for v in next(iter(sheets("CLASS_X", "a1").values())))


def test_names_in_hindi_do_not_leave_gaps_in_the_pdf(data):
    insts = [dict(i) for i in data["institutions"]]
    insts[0]["name"] = "केन्द्रीय विद्यालय क्रमांक १ पटना"
    rep = _report(data, institutions=insts)
    rep = worker_api._with_letterhead(rep, {"address": "सिगरा, वाराणसी", "signatories": ["सहायक आयुक्त", "Deputy Commissioner"]})
    words = [t[3] for page in _pdf(ro_excel.section_file(rep, "CLASS_X", "bg", "pdf")[1]) for t in page]
    assert "KV 69001" in words and "Deputy Commissioner" in words and "," not in words
    ws = _book(ro_excel.section_file(rep, "CLASS_X", "bg")[1]).worksheets[0]
    values = [c.value for row in ws.iter_rows() for c in row]
    assert insts[0]["name"] in values and "सिगरा, वाराणसी" in values


def _call(cmd, **args):
    return json.loads(worker_api.dispatch(cmd, json.dumps(args)))


def test_downloads_through_the_engine(data, report):
    worker_api.init("templates")
    code = report["classes"]["CLASS_X"]["subjects"][0]["code"]
    _call("ro_report_view", cache_key="files", class_level="CLASS_X", **data)
    files = [_call("ro_report_export", cache_key="files", format=fmt, **args) for fmt in ("xlsx", "pdf") for args in (
        {"which": "tables"}, {"section": "ov", "class_level": "CLASS_XII"}, {"section": "kvs", "code": code, "class_level": "CLASS_X"})]
    files += [_call("ro_history_export", format=fmt, class_level="CLASS_X", years=["2024", "2025"], region_name="Testpur",
                    institutions=data["institutions"], datasets=data["datasets"] + data["history"]) for fmt in ("xlsx", "pdf")]
    names = [f["filename"] for f in files]
    assert len(set(names)) == 8 and names[1].startswith("2025_XII_Overall_Result") and code in names[2]
    for f in files:
        assert base64.b64decode(f["file_b64"])[:4] == (b"%PDF" if f["filename"].endswith(".pdf") else b"PK\x03\x04")
    z = _call("zip_export", filename="2025_All_Reports.zip", files=[{"name": "Result tables/" + f["filename"], "file_b64": f["file_b64"]} for f in files])
    packed = zipfile.ZipFile(io.BytesIO(base64.b64decode(z["file_b64"])))
    assert z["filename"] == "2025_All_Reports.zip" and packed.namelist() == ["Result tables/" + n for n in names] and packed.testzip() is None


def test_what_cannot_be_made_is_refused_with_a_reason(data):
    rep = _report(data, datasets=data["datasets"][:9])          # Class X only
    for call in (lambda: ro_excel.report_files(rep, "subject_XII"), lambda: ro_excel.section_file(rep, "CLASS_XII", "ov"),
                 lambda: ro_excel.section_file(rep, "CLASS_X", "nothing"), lambda: ro_excel.section_file(rep, "CLASS_X", "kvs", code="999"),
                 lambda: ro_excel.report_files(rep, "nothing"), lambda: ro_excel.report_files(rep, "overview", "docx")):
        with pytest.raises(ValueError):
            call()
    for which in ("overview", "analysis", "tables"):            # these hold what there is
        assert ro_excel.report_files(rep, which, "pdf")[1].startswith(b"%PDF")
