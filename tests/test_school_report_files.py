"""PDF files of a KV: the same tables as the Excel files, on pages that can be read and printed."""
import base64
import io
import json
import re
from collections import Counter

import openpyxl
import pytest

from core import local_engine as le, pdf_writer, worker_api
from core.report_settings import SHEET_GROUPS, sheet_group
from tests.fixtures.gazette_factory import make_gazette
from tests.test_result_reports import _kv_years, assert_neutral
from tests.test_ro_analysis_export import _pdf

SCHOOL = {"code": "99001", "name": "KENDRIYA VIDYALAYA R&D TEST", "n": 70, "absent": 2, "ufm": 1,
          "comp_rate": 0.12, "er_rate": 0.08, "mean": 82, "sd": 14}
TEACHERS = ["Asha Rao", "Ravi Kumar", "Suresh Prasad Singh"]
CLASSES = ["CLASS_X", "CLASS_XII"]


def _post(ws, path, **form):
    res = le.handle_api("POST", path, ws, form)
    assert res["status"] == 200, res["json"]
    return res["workspace"]


@pytest.fixture(scope="module")
def ws():
    """Both classes with three sections, two shifts and teachers."""
    w = {}
    for cls in CLASSES:
        school = {**SCHOOL, "roll_base": 22100000 if cls == "CLASS_X" else 22600000}
        status, body, w = le.upload_result(w, make_gazette(cls, 2025, "2025", schools=[school], seed=11).encode())
        assert status == 200, body
    for cls in CLASSES:
        rows = [{"roll_no": s["roll_no"], "section": "ABC"[i % 3], "shift": 1 + i % 2} for i, s in enumerate(w[cls])]
        w = _post(w, "/api/advanced-analysis/students/edit", class_level=cls, rows=json.dumps(rows))
        codes = sorted({x["subject_code"] for s in w[cls] for x in s["subjects"]})
        cells = [{"section": sec, "shift": sh, "subject_code": code, "teachers": TEACHERS[(i + j) % 3]}
                 for i, code in enumerate(codes) for j, sec in enumerate("ABC") for sh in (1, 2)]
        w = _post(w, "/api/advanced-analysis/mapping/edit", class_level=cls, rows=json.dumps(cells))
    return w


_made = {}


def _get(ws, name, **form):
    """The file as downloaded: (name, bytes). The tests only read it, so each one is made once."""
    key = (id(ws), name, *sorted(form.items()))
    if key not in _made:
        _made[key] = ws, _download(ws, name, **form)
    return _made[key][1]


def _download(ws, name, **form):
    res = le.handle_api("GET", "/api/export_combined" if name == "combined" else f"/api/export/{name}", ws, form)
    assert res["status"] == 200, res
    return res["filename"], base64.b64decode(res["file_b64"])


def _book(ws, name, **form):
    return openpyxl.load_workbook(io.BytesIO(_get(ws, name, **form)[1]))


def _pages(ws, name, **form):
    return _pdf(_get(ws, name, format="pdf", **form)[1])


def _texts(pages):
    return [t for page in pages for *_, t in page]


def _tokens(text):
    out = []
    for t in re.findall(r"[^\s\[\]()·*;]+", str(text)):
        t = t.rstrip("%:,") or t
        out.append(f"{float(t):g}" if re.fullmatch(r"\d+(\.\d+)?", t) else t)
    return out


def _figures(sheets):
    """Every number of the sheets, as it is printed."""
    out = Counter()
    for sh in sheets:
        for row in sh.iter_rows():
            for c in row:
                if isinstance(c.value, (int, float)):
                    share = "%" in re.sub(r'"[^"]*"|\\.', "", c.number_format)      # 0.75 shown as 75%
                    out[f"{float(pdf_number(c.value * (100 if share else 1))):g}"] += 1
    return out


def pdf_number(value):
    from core.report_doc import number
    return number(round(value, 6))


def _reports(pages):
    """The pages after the contents, report by report."""
    out = []
    for page in pages[1:]:
        if any("(continued)" in t for *_, t in page[:3]):
            out[-1].append(page)
        else:
            out.append([page])
    return out


# --------------------------------------------------------------------------- the same content
@pytest.mark.parametrize("name", CLASSES)
def test_pdf_holds_every_figure_of_every_excel_sheet(ws, name):
    sheets = [s for s in _book(ws, name) if not s.title.startswith("Index")]
    reports = _reports(_pages(ws, name))
    assert len(reports) == len(sheets) >= 20
    names = {t for s in ws[name] for t in s["name"].split()} | {t for n in TEACHERS for t in n.split()}
    for sheet, pages in zip(sheets, reports):
        printed = Counter(t for text in _texts(pages) for t in _tokens(text))
        lost = _figures([sheet]) - printed
        assert not lost, (sheet.title, dict(lost))
        words = {t for row in sheet.iter_rows(min_row=4, values_only=True) for v in row if isinstance(v, str) for t in _tokens(v)}
        missing = {t for t in words if t in names or re.fullmatch(r"\d{8}", t)} - set(printed)
        assert not missing, (sheet.title, missing)


@pytest.mark.parametrize("part", [key for key, _, _ in SHEET_GROUPS])
def test_chosen_parts(ws, part):
    """A part on its own is the same report as in the full file; what does not exist gives the message of the Excel file."""
    for name in CLASSES if part in ("streams", "shifts") else CLASSES[:1]:
        form = {"sheets": part, "format": "pdf"}
        res = le.handle_api("GET", f"/api/export/{name}", ws, form)
        titles = [s.title for s in _book(ws, name) if not s.title.startswith("Index")]
        wanted = [i for i, t in enumerate(titles) if sheet_group(t) == part]
        if not wanted:
            assert res["status"] == 400 and "nothing to export" in res["json"]["error"], (name, part)
            assert le.handle_api("GET", f"/api/export/{name}", ws, {"sheets": part})["json"] == res["json"]
            continue
        pages = _pdf(base64.b64decode(res["file_b64"]))
        full = _reports(_pages(ws, name))
        text = Counter(t for t in _texts(pages) if not t.startswith("Page "))
        assert not Counter(t for i in wanted for t in _texts(full[i]) if not t.startswith("Page ")) - text


def test_combined_pdf_holds_both_classes(ws):
    pages = _pages(ws, "combined")
    text = _texts(pages)
    for cls in CLASSES:
        rolls = {s["roll_no"] for s in ws[cls]}
        assert rolls <= {t for x in text for t in x.split()}
    assert {"Class X", "Class XII"} <= {t for *_, t in pages[0]}, "the contents are listed class by class"


# --------------------------------------------------------------------------- readable pages
@pytest.mark.parametrize("name", [*CLASSES, "combined"])
def test_text_stays_on_the_page_and_does_not_overlap(ws, name):
    data = _get(ws, name, format="pdf")[1]
    widths = [float(w) for w in re.findall(rb"/MediaBox \[0 0 ([\d.]+) [\d.]+\]", data)]
    for n, (page, width) in enumerate(zip(_pdf(data), widths), 1):
        lines = {}
        for x, y, w, t in page:
            assert x >= 25 and x + w <= width - 25, (n, t)
            lines.setdefault(round(y, 1), []).append((x, x + w, t))
        for line in lines.values():
            line.sort()
            for a, b in zip(line, line[1:]):
                assert a[1] <= b[0] + 0.5, (n, a[2], b[2])


@pytest.mark.parametrize("name", CLASSES)
def test_contents_page_leads_to_every_report(ws, name):
    pages = _pages(ws, name)
    rows, last = [], -99
    for y, x, t in sorted((y, x, t) for x, y, _, t in pages[0]):
        if y - last > 4:
            rows.append([])
            last = y
        rows[-1].append((x, t))
    listed = [[t for _, t in sorted(r)] for r in rows]
    listed = [r for r in listed if len(r) == 3 and r[0].isdigit() and r[2].isdigit()]
    starts, n = [], 2
    for report in _reports(pages):
        starts.append(n)
        n += len(report)
    assert [int(r[2]) for r in listed] == starts
    subjects = {x["subject_code"] for s in ws[name] for x in s["subjects"]}
    assert {m[1] for r in listed if (m := re.search(r"\((\d{3})\)$", r[1]))} == subjects


@pytest.mark.parametrize("name", CLASSES)
def test_page_numbers_headings_and_signatures(ws, name):
    pages = _pages(ws, name)
    for n, page in enumerate(pages, 1):
        texts = [t for *_, t in page]
        assert f"Page {n} of {len(pages)}" in texts
        if n > 1:
            assert any(t in ("Roll No", "Category", "Teacher", "Rank", "Subject", "B/G", "Class/Stream") for t in texts), (n, texts[:12])
    signed = sum("Principal" in [t for *_, t in p] for p in pages)
    assert signed == len(_reports(pages)), "one signature line below every report"


def test_students_of_a_subject_in_order(ws):
    """The two columns of a subject page: serial numbers without a gap, each student once."""
    pages = _pages(ws, "CLASS_XII", sheets="subjects")
    page = next(p for p in pages if any("SUBJECT WISE ANALYSIS: English Core" in t for *_, t in p))
    count = int(next(re.match(r"Students: (\d+)", t)[1] for *_, t in page if t.startswith("Students: ")))
    first, rolls, i = [], [], pages.index(page)
    while len(rolls) < count:
        heads = sorted(x for x, _, _, t in pages[i] if t == "Roll No")
        for x, _, _, t in pages[i]:
            if re.fullmatch(r"\d{8}", t):
                rolls.append(t)
        first.append(len(heads))
        i += 1
    assert len(rolls) == len(set(rolls)) == count == sum(any(x["subject_code"] == "301" for x in s["subjects"]) for s in ws["CLASS_XII"])
    assert first[0] == 2, "two columns side by side"


def test_no_forbidden_wording(ws):
    for name in ("combined", *CLASSES):
        for t in _texts(_pages(ws, name)):
            assert_neutral(t, f"{name} pdf")


# --------------------------------------------------------------------------- names, settings, Hindi
def test_file_names(ws):
    assert _get(ws, "CLASS_X", format="pdf")[0] == "Result_Analysis_CLASS_X.pdf"
    assert _get(ws, "CLASS_X")[0] == "Result_Analysis_CLASS_X.xlsx"
    assert _get(ws, "CLASS_X", format="pdf", sheets="teachers")[0] == "Result_Analysis_CLASS_X_teachers.pdf"
    assert _get(ws, "CLASS_X", format="pdf", sheets="teachers,toppers")[0] == "Result_Analysis_CLASS_X_selected.pdf"
    assert _get(ws, "combined", format="pdf")[0] == "Result_Analysis_Combined.pdf"
    assert _get(ws, "CLASS_X", format="docx")[0].endswith(".xlsx"), "any other format is Excel"


def test_no_result_gives_the_same_message_for_both_formats():
    for path in ("/api/export/CLASS_X", "/api/export_combined"):
        a, b = (le.handle_api("GET", path, {}, form) for form in ({}, {"format": "pdf"}))
        assert a["status"] == b["status"] == 400 and a["json"] == b["json"]


def test_address_and_signatories(ws):
    w = _post(json.loads(json.dumps(ws)), "/api/report-settings", address="Sector 5, Testpur", signatory1="Class Teacher", signatory2="Vice Principal")
    text = _texts(_pages(w, "CLASS_X", sheets="summary"))
    assert {"Sector 5, Testpur", "Class Teacher", "Vice Principal"} <= set(text) and "Principal" not in text


def test_text_in_hindi_is_replaced_and_explained(ws):
    """The letters of the PDF have no Devanagari: a name becomes a number with a note, never question marks."""
    w = _post(json.loads(json.dumps(ws)), "/api/report-settings", address="सेक्टर 5", signatory1="परीक्षा प्रभारी", signatory2="Principal")
    code = min(x["subject_code"] for s in w["CLASS_X"] for x in s["subjects"])
    w = _post(w, "/api/advanced-analysis/mapping/edit", class_level="CLASS_X",
              rows=json.dumps([{"section": "A", "shift": 1, "subject_code": code, "teachers": "आशा राव"}]))
    text = _texts(_pages(w, "CLASS_X", sheets="teachers"))
    assert "Teacher 1*" in text and any("The Excel file shows them" in t for t in text)
    assert "Principal" in text and not any("?" in t for t in text)
    assert any(c.value == "आशा राव" for s in _book(w, "CLASS_X", sheets="teachers") for row in s.iter_rows() for c in row)


# --------------------------------------------------------------------------- comparison of years
def _history(**kw):
    worker_api.init("templates")
    args = {"class_level": "CLASS_X", "datasets": _kv_years(), "group_subjects": True, "kv_name": "KV Testpur", **kw}
    res = json.loads(worker_api.dispatch("kv_history_export", json.dumps(args)))
    return res["filename"], base64.b64decode(res["file_b64"])


def test_comparison_of_years_as_pdf():
    (xname, xlsx), (pname, pdf) = _history(), _history(format="pdf")
    assert pname == xname.replace(".xlsx", ".pdf") and pname.startswith("Historical_Comparison_KV_Testpur_Class_X_")
    pages = _pdf(pdf)
    printed = Counter(t for text in _texts(pages) for t in _tokens(text))
    lost = _figures(s for s in openpyxl.load_workbook(io.BytesIO(xlsx)) if s.title != "Index") - printed
    assert not lost, dict(lost)
    for t in _texts(pages):
        assert_neutral(t, "KV history pdf")


def test_every_page_of_the_subject_detail_names_its_subject():
    """A subject that goes on over the page: its name and the years are printed again."""
    pages = [p for p in _pdf(_history(format="pdf")[1]) if any("SUBJECT-WISE DETAIL" in t for *_, t in p)]
    assert len(pages) > 1
    for page in pages:
        below = sorted((y, x, t) for x, y, _, t in page)
        table = [t for *_, t in below if t != "KENDRIYA VIDYALAYA SANGATHAN"]
        name = next(i for i, t in enumerate(table) if re.search(r"\[\d{3}.*\]( \(continued\))?$", t))
        assert name < table.index("Measure"), table[:8]
