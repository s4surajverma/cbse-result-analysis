"""Sections and teachers edited on screen, choice of sheets, and the lowest-mark colour."""
import base64
import io
import json

import openpyxl
import pytest

from core import local_engine as le
from core.report_settings import SHEET_GROUPS, clean_sheet_groups, sheet_group
from tests.fixtures.gazette_factory import make_gazette


@pytest.fixture(scope="module")
def uploaded():
    status, body, ws = le.upload_result({}, make_gazette("CLASS_XII", 2025, "2025", seed=5).encode())
    assert status == 200, body
    return json.dumps(ws)


@pytest.fixture()
def ws(uploaded):
    return json.loads(uploaded)


def post(ws, what, rows, cls="CLASS_XII"):
    """Through the same route as the browser; the workspace makes the same JSON round trip."""
    r = le.handle_api("POST", f"/api/advanced-analysis/{what}/edit", ws, {"class_level": cls, "rows": json.dumps(rows)})
    new = r.get("workspace")
    return r["status"], r["json"], json.loads(json.dumps(new)) if new is not None else None


def rolls(ws):
    return [s["roll_no"] for s in ws["CLASS_XII"]]


def split_ab(ws):
    half = len(ws["CLASS_XII"]) // 2
    st, _, ws = post(ws, "students", [{"roll_no": r, "section": "A" if i < half else "B", "shift": 1} for i, r in enumerate(rolls(ws))])
    assert st == 200
    return ws


def names(ws, section, code):
    return [ws["teachers"][str(m["teacher_id"])]["name"] for m in ws["mappings"]
            if m["section"] == section and m["subject_code"] == code]


def test_sections_typed_on_screen(ws):
    r = rolls(ws)
    st, body, new = post(ws, "students", [{"roll_no": r[0], "section": " b ", "shift": 2, "stream": "Commerce"},
                                          {"roll_no": r[1], "section": "", "shift": 1}])
    assert st == 200 and body["changed"] == 1 and body["missing"] == len(r) - 1
    first = ws["CLASS_XII"][0]
    assert new["students"] == {r[0]: {"roll_no": r[0], "class_level": "CLASS_XII", "name": first["name"], "gender": first["gender"],
                                      "section": "B", "shift": 2, "stream": "Commerce"}}
    # a blank section keeps what is stored, and an unchanged row is not counted
    st, body, again = post(new, "students", [{"roll_no": r[0], "section": "", "shift": 2, "stream": "Commerce"}])
    assert st == 200 and body["changed"] == 0 and again["students"] == new["students"]


@pytest.mark.parametrize("row,text", [({"roll_no": "1", "section": "A"}, "is not in the Class XII result"),
                                      ({"section": "A", "shift": 3}, "must be 1 or 2"),
                                      ({"section": "A", "stream": "Magic"}, "must be one of")])
def test_wrong_section_entries_are_refused(ws, row, text):
    st, body, new = post(ws, "students", [{"roll_no": rolls(ws)[0], **row}])
    assert st == 400 and text in body["error"] and new is None


def test_same_roll_number_of_the_other_class_is_not_overwritten(ws):
    roll = rolls(ws)[0]
    ws["students"] = {roll: {"roll_no": roll, "class_level": "CLASS_X", "name": "QZX OTHER", "gender": "F", "section": "C", "shift": 1, "stream": ""}}
    st, body, new = post(ws, "students", [{"roll_no": roll, "section": "A"}])
    assert st == 400 and "Class X" in body["error"] and new is None


def test_teachers_typed_on_screen(ws):
    ws = split_ab(ws)
    code = ws["CLASS_XII"][0]["subjects"][0]["subject_code"]
    st, body, ws = post(ws, "mapping", [{"section": "A", "shift": 1, "subject_code": code, "teachers": "Asha Rao;  Ravi  Kumar ; asha rao"},
                                        {"section": "B", "shift": 1, "subject_code": code, "teachers": "ASHA RAO"}])
    assert st == 200 and body["changed"] == 2
    assert names(ws, "A", code) == ["Asha Rao", "Ravi Kumar"] and names(ws, "B", code) == ["Asha Rao"]      # one teacher, not two spellings
    # replace one cell, clear the other: cells not sent stay, teachers without a section disappear
    st, body, ws = post(ws, "mapping", [{"section": "A", "shift": 1, "subject_code": code, "teachers": "Meena <b>Devi"}])
    assert names(ws, "A", code) == ["Meena bDevi"] and names(ws, "B", code) == ["Asha Rao"]
    assert sorted(t["name"] for t in ws["teachers"].values()) == ["Asha Rao", "Meena bDevi"]
    st, body, ws = post(ws, "mapping", [{"section": "B", "shift": 1, "subject_code": code, "teachers": " "}])
    assert names(ws, "B", code) == [] and [t["name"] for t in ws["teachers"].values()] == ["Meena bDevi"]


def test_new_teacher_never_reuses_an_id(ws):
    """The stored counter can be behind the list, e.g. in a restored backup."""
    ws["teachers"] = {"7": {"id": 7, "emp_code": "Old", "name": "Old", "designation": "", "assigned_shift": 1}}
    ws["mappings"] = [{"class_level": "CLASS_XII", "section": "A", "shift": 1, "subject_code": "301", "teacher_id": 7}]
    ws["teacher_seq_id"] = 7
    _, _, ws = post(ws, "mapping", [{"section": "B", "shift": 1, "subject_code": "301", "teachers": "New"}])
    assert names(ws, "A", "301") == ["Old"] and names(ws, "B", "301") == ["New"]


def test_screen_and_excel_give_the_same_teacher_analysis(ws):
    """The mapping typed on screen and the same mapping in the Excel file must produce identical pages."""
    ws = split_ab(ws)
    tpl = le.handle_api("GET", "/api/advanced-analysis/mapping/template/CLASS_XII", json.loads(json.dumps(ws)))
    book = openpyxl.load_workbook(io.BytesIO(base64.b64decode(tpl["file_b64"])))
    sh, cells = book.active, []
    for row in range(4, sh.max_row + 1):
        for col in range(3, sh.max_column + 1):
            section, head = sh.cell(row, 1).value, str(sh.cell(3, col).value or "")
            if section and "(" in head:
                name = f"Teacher {col % 4}"
                sh.cell(row, col).value = name
                cells.append({"section": section, "shift": sh.cell(row, 2).value, "subject_code": head.split("(")[-1].strip(") "), "teachers": name})
    buf = io.BytesIO()
    book.save(buf)
    st, _, by_file = le.upload_mapping(json.loads(json.dumps(ws)), buf.getvalue(), "CLASS_XII")
    assert st == 200 and cells
    st, _, by_screen = post(ws, "mapping", cells)
    assert st == 200
    page = "/analysis/CLASS_XII/teachers"
    a, b = (le.render_page(page, {}, json.loads(json.dumps(w)))["content"] for w in (by_file, by_screen))
    assert a == b and "Teacher 3" in a


# ---------------------------------------------------------------------------
# Choice of sheets
# ---------------------------------------------------------------------------

def export(ws, url="/api/export/CLASS_XII", sheets=""):
    r = le.handle_api("GET", url, json.loads(json.dumps(ws)), {"sheets": sheets} if sheets else {})
    if r["status"] != 200:
        return r["json"]["error"]
    return r["filename"], openpyxl.load_workbook(io.BytesIO(base64.b64decode(r["file_b64"])))


def figures(sheet):
    return [[c for c in row] for row in sheet.iter_rows(values_only=True)]


def test_choice_of_sheets(ws):
    name, full = export(split_ab(ws))
    assert name == "Result_Analysis_CLASS_XII.xlsx"
    parts = {}
    for t in full.sheetnames:
        parts.setdefault(sheet_group(t), []).append(t)
    assert {"summary", "subjects", "students", "streams", "sections", "toppers", "failures"} <= set(parts)
    assert parts["subjects"][0] == "Index" and "Student_Details" not in parts["subjects"]

    name, book = export(split_ab(ws), sheets="failures,sections")
    assert name == "Result_Analysis_CLASS_XII_selected.xlsx"
    assert book.sheetnames == parts["sections"] + parts["failures"]
    for t in book.sheetnames:       # the same sheet as in the full report
        assert figures(book[t]) == figures(full[t]) and book[t].print_area == full[t].print_area
    name, book = export(split_ab(ws), sheets="subjects")
    assert name == "Result_Analysis_CLASS_XII_subjects.xlsx" and book.sheetnames == parts["subjects"]
    links = [c.hyperlink.location or c.hyperlink.target for row in book["Index"].iter_rows() for c in row if c.hyperlink]
    assert links and all(link.strip("#").split("!")[0].strip("'") in book.sheetnames for link in links)


def test_choice_of_sheets_in_the_combined_report(ws):
    st, _, both = le.upload_result(ws, make_gazette("CLASS_X", 2025, "2025", seed=6).encode())
    assert st == 200
    name, book = export(both, "/api/export_combined", "failures")
    assert name == "Result_Analysis_Combined_failures.xlsx" and book.sheetnames == ["Failure_Analysis_X", "Failure_Analysis_XII"]


def test_sheets_that_do_not_exist_are_explained(ws):
    message = export(ws, sheets="teachers")
    assert message.startswith("There is nothing to export yet for: Teachers.") and "Guided Setup" in message


def test_sheet_choice_is_cleaned():
    assert clean_sheet_groups("a1, nonsense,summary") == ["summary", "a1"]
    assert clean_sheet_groups("") == clean_sheet_groups(None) == clean_sheet_groups("nonsense") == []
    assert clean_sheet_groups(",".join(k for k, _, _ in SHEET_GROUPS)) == []        # everything = the full report


# ---------------------------------------------------------------------------
# Lowest mark
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("marks,red", [("051", False), ("033", False), ("032", True)])
def test_lowest_mark_is_red_only_when_it_fails(ws, marks, red):
    one = ws["CLASS_XII"][:1]
    one[0].update(result_status="PASS", gender="M", subjects=[{"subject_code": "301", "marks": marks, "grade": "E" if red else "B2"}])
    html = le.render_page("/analysis/CLASS_XII/subjects", {}, {"CLASS_XII": one, "meta": ws["meta"]})["content"]
    assert ('class="min-low"' in html) == red and ('aria-label="below 33"' in html) == red


# ---------------------------------------------------------------------------
# Subject names
# ---------------------------------------------------------------------------

def test_subject_names_are_shown_with_the_code(ws):
    ws = split_ab(ws)
    ws["CLASS_XII"][0]["subjects"][0].update(subject_code="301", marks="020", grade="E")
    ws["CLASS_XII"][0]["result_status"] = "PASS"
    _, _, ws = post(ws, "mapping", [{"section": "A", "shift": 1, "subject_code": "301", "teachers": "Asha Rao"}])
    render = lambda page, q=None: le.render_page(page, q or {}, json.loads(json.dumps(ws)))["content"]
    name = le.get_subject_name("CLASS_XII", "301")
    assert f'{name} <span class="text-muted">(301)</span>' in render("/analysis/CLASS_XII/students")
    assert f">{name} (301)</strong>" in render("/advanced-analysis", {"tab": "mapping"})
    assert 'bg-success">PASS</span>' in render("/analysis/CLASS_XII/failures")       # passed overall: not red
    tid = next(iter(ws["teachers"]))
    failed = le.handle_api("GET", f"/api/analysis/CLASS_XII/teachers/{tid}/subjects/301/failed", ws)["json"]
    assert failed and {s["subject_code"] for s in failed} == {f"{name} (301)"}
