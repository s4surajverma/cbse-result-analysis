"""Every sheet of the single-year workbooks must come out of a printer ready to use."""
import base64
import io
import pathlib
import re
import subprocess
import sys

import openpyxl
import pytest
from openpyxl.utils import get_column_letter

from core import excel_export, local_engine as le
from core.report_settings import clean_settings
from tests.fixtures.gazette_factory import make_gazette

SCHOOL = {"code": "99001", "name": "KENDRIYA VIDYALAYA R&D TEST", "n": 60, "absent": 2, "ufm": 1,
          "comp_rate": 0.12, "er_rate": 0.08, "mean": 80, "sd": 14}


_made = {}


def _book(ws, url):
    """The workbook as downloaded. The tests only read it, so each one is made once."""
    key = (id(ws), url, str(ws.get("report_settings")), excel_export.finish_workbook)
    if key not in _made:
        res = le.handle_api("GET", url, ws)
        assert res["status"] == 200, res
        _made[key] = ws, openpyxl.load_workbook(io.BytesIO(base64.b64decode(res["file_b64"])))
    return _made[key][1]


@pytest.fixture(scope="module")
def ws():
    w = {}
    for cls in le.CLASSES:
        st, body, w = le.upload_result(w, make_gazette(cls, 2025, "2025", schools=[SCHOOL], seed=11).encode())
        assert st == 200, body
        w.setdefault("students", {}).update({s["roll_no"]: {
            "roll_no": s["roll_no"], "class_level": cls, "name": s["name"], "gender": s["gender"],
            "section": "ABC"[i % 3], "shift": 1 + i % 2, "stream": ""} for i, s in enumerate(w[cls])})
    return w


@pytest.fixture(scope="module", params=["/api/export/CLASS_X", "/api/export/CLASS_XII", "/api/export_combined"])
def book(request, ws):
    return _book(ws, request.param)


def test_page_setup_of_every_sheet(book):
    for sh in book:
        n = sh.title
        assert sh.page_setup.paperSize == int(sh.PAPERSIZE_A4), n
        assert sh.page_setup.orientation in ("portrait", "landscape"), n
        if n.startswith(("Student_Details", "SecSubject", "Overall_Toppers")):
            assert 45 <= sh.page_setup.scale <= 100, (n, sh.page_setup.scale)      # stays readable
        else:
            assert sh.sheet_properties.pageSetUpPr.fitToPage and sh.page_setup.fitToWidth == 1, n
            assert not sh.page_setup.fitToHeight, n
        assert sh.oddFooter.center.text == "Page &P of &N", n
        assert sh.oddFooter.left.text.startswith("KENDRIYA VIDYALAYA R&&D TEST"), n      # "&" is escaped
        assert str(sh["C1" if n.startswith("Student_Details") else "A2"].value).startswith("KENDRIYA VIDYALAYA R&D TEST"), n
        assert "Year 2025" in sh["A2"].value, n
        area = sh.print_area if isinstance(sh.print_area, str) else sh.print_area[0]
        assert area.replace("$", "").split("!")[-1] == f"A1:{get_column_letter(sh.max_column)}{sh.max_row}", n


def test_headings_repeat_and_are_really_the_headings(book):
    for sh in book:
        if sh.title.startswith(("SecSubject", "Overall_Toppers")):
            continue        # every table there starts with its own headings
        a, b = (int(x) for x in re.findall(r"\d+", sh.print_title_rows))
        frozen = int(re.sub(r"\D", "", sh.freeze_panes))
        assert b == frozen - 1 and 3 <= a <= b, sh.title
        assert sum(1 for c in sh[a] if c.value) >= 4, sh.title


def test_student_sheet_prints_two_pages_wide_with_names_repeated(ws):
    sh = _book(ws, "/api/export/CLASS_X")["Student_Details"]
    assert sh.print_title_cols.replace("$", "") == "A:B" and sh.freeze_panes == "C6"
    brk = [b.id for b in sh.col_breaks.brk]
    assert len(brk) == 1
    assert sh.cell(4, brk[0] + 1).value, "the page break must not split a Subject / Marks / Grade group"
    # both pages carry the complete title: nothing is merged across the break
    assert not [m for m in sh.merged_cells.ranges if m.min_col <= brk[0] < m.max_col and m.max_row < 6]
    assert sh.cell(1, 3).value == sh.cell(1, brk[0] + 1).value == "KENDRIYA VIDYALAYA R&D TEST"


def test_candidates_without_a_result_have_no_rank(ws):
    sh = _book(ws, "/api/export/CLASS_X")["Student_Details"]
    first = next(c.column for c in sh[5] if c.value == "Total Marks")
    seen = set()
    for row in sh.iter_rows(min_row=6, values_only=True):
        if row[0] and row[3]:
            seen.add(row[3])
            assert all((v in (None, "")) == (row[3] in ("ABSENT", "UFM")) for v in row[first - 1:first + 2]), row[3]
    assert {"ABSENT", "UFM", "PASS"} <= seen


def test_wrapped_text_is_not_cut_off(ws):
    """"English (Communicative) (101)" needs more than one line in a subject column."""
    sh = _book(ws, "/api/export/CLASS_X")["Student_Details"]
    rows = [r for r in range(6, sh.max_row + 1)
            if any("(Communicative)" in str(c.value) for c in sh[r])]
    assert rows and all(sh.row_dimensions[r].height >= 27 for r in rows)
    sh = _book(ws, "/api/export/CLASS_X")["Overall_Toppers"]
    rows = [r for r in range(6, sh.max_row + 1) if any("(Communicative)" in str(c.value) for c in sh[r])]
    assert rows and all(sh.row_dimensions[r].height >= 40 for r in rows)


def test_section_subject_tables_are_not_split(ws):
    sh = _book(ws, "/api/export/CLASS_X")["SecSubject_Analysis"]
    assert sh.row_breaks.brk
    for b in sh.row_breaks.brk:
        text = str(sh.cell(b.id + 1, 1).value).strip()
        assert text.startswith("Shift ") or re.search(r"\[\w+\]$", text), text


def test_each_toppers_table_has_its_own_page(ws):
    sh = _book(ws, "/api/export/CLASS_X")["Overall_Toppers"]
    row, = [b.id + 1 for b in sh.row_breaks.brk]
    assert "BEST 5 SUBJECTS" in sh.cell(row, 1).value and sh.cell(row + 1, 1).value == sh["A2"].value
    assert not sh.print_title_rows
    assert sh.row_dimensions[row].height <= 30 and sh.cell(row + 3, 1).value == "Rank"


def test_signature_line(ws):
    for sh in _book(ws, "/api/export/CLASS_X"):
        last = [c.value for c in sh[sh.max_row] if c.value]
        assert (last == ["Examination In-charge", "Principal"]) == (sh.title != "Index"), sh.title


def test_own_address_and_signatories(ws):
    res = le.handle_api("POST", "/api/report-settings", ws, {"address": " Sector 5 ", "signatory1": "Vice Principal", "signatory2": ""})
    assert res["status"] == 200
    new = res["workspace"]
    sh = _book(new, "/api/export/CLASS_X")["School_Summary"]
    assert "R&D TEST, Sector 5 | Class X" in sh["A2"].value
    assert [c.value for c in sh[sh.max_row] if c.value] == ["Vice Principal"]
    page = le.render_page("/export", {}, new)["content"]
    assert 'value="Sector 5"' in page and 'value="Vice Principal"' in page
    # results can be deleted and uploaded again without losing the settings
    assert le.delete_results(new, "CLASS_X")[2]["report_settings"] == new["report_settings"]
    assert clean_settings("damaged")["signatories"] == ["Examination In-charge", "Principal"]


def test_plain_headings(ws):
    for sh in _book(ws, "/api/export_combined"):
        for row in sh.iter_rows(min_row=3, max_row=5, values_only=True):
            assert not [v for v in row if isinstance(v, str) and re.fullmatch(r"[a-z]+(_[a-z]+)*", v)], sh.title


@pytest.mark.parametrize("url", ["/api/export/CLASS_X", "/api/export/CLASS_XII"])
def test_print_layout_changes_no_figure(ws, url, monkeypatch):
    """Below the title lines every cell keeps its value; only the signature line is added."""
    printed = _book(ws, url)
    monkeypatch.setattr(excel_export, "finish_workbook", lambda *a, **k: None)
    plain = _book(ws, url)
    assert printed.sheetnames == plain.sheetnames
    for sh in plain.worksheets:
        out = printed[sh.title]
        class_line = sh["A2"].value
        for row in sh.iter_rows(min_row=3):
            for c in row:
                if c.value != class_line:       # the toppers sheet repeats that line above its second table
                    assert out[c.coordinate].value == c.value, (sh.title, c.coordinate)
        extra = [v for r in out.iter_rows(min_row=sh.max_row + 1, values_only=True) for v in r if v]
        assert extra == ([] if sh.title == "Index" else ["Examination In-charge", "Principal"]), sh.title


def test_pages_and_settings_work_before_the_spreadsheet_tools_are_loaded():
    """In the browser openpyxl and pandas are loaded only when a workbook is made or read."""
    code = """
import json, sys
class Block:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in ("openpyxl", "pandas"):
            raise ModuleNotFoundError(name)
sys.meta_path.insert(0, Block())
from core import local_engine as le
from tests.fixtures.gazette_factory import make_gazette
ws = {}
for cls in le.CLASSES:
    status, body, ws = le.upload_result(ws, make_gazette(cls, 2025, "2025", seed=1).encode())
    assert status == 200, body
status, body, ws = le.save_report_settings(ws, {"address": "Sector 5", "signatory1": "A", "signatory2": "B"})
assert status == 200, body
golden = json.load(open("tests/golden/single_year_golden.json", encoding="utf-8"))
for page in golden["formats"]["2025"]["pages"]:
    path, _, q = page.partition("?")
    le.render_page(path, dict(x.split("=", 1) for x in q.split("&")) if q else {}, json.loads(json.dumps(ws)))
assert "Sector 5" in le.render_page("/export", {}, ws)["content"]
"""
    root = pathlib.Path(__file__).resolve().parent.parent
    run = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr[-1500:]
