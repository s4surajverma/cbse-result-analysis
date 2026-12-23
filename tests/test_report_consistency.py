"""
The same figure must read the same on every page and in every workbook, and
corrected uploads must actually correct the stored data.
"""
import base64
import io

import openpyxl
import pytest

from core import local_engine as le
from core.aggregation import (
    WEIGHTS, aggregate_kv_data, aggregate_section_data, aggregate_shift_data, aggregate_stream_wise, get_overall_toppers,
)
from core.calculation import calculate_batch_pi
from core.institutional import build_profile
from tests.fixtures.gazette_factory import make_gazette

SCHOOL = {"code": "99001", "name": "KENDRIYA VIDYALAYA TEST ONE", "n": 60, "absent": 2, "ufm": 1,
          "comp_rate": 0.12, "er_rate": 0.08, "mean": 66, "sd": 16}
CASES = [(c, f) for c in ("CLASS_X", "CLASS_XII") for f in ("2025", "2026")]


def _text(cls="CLASS_X", fmt="2025", schools=None, seed=11):
    return make_gazette(cls, int(fmt), fmt, schools=schools or [SCHOOL], seed=seed)


def _workspace(cls="CLASS_X", fmt="2025"):
    st, body, ws = le.upload_result({}, _text(cls, fmt).encode())
    assert st == 200, body
    return ws


def _book(res):
    assert res["status"] == 200, res
    return openpyxl.load_workbook(io.BytesIO(base64.b64decode(res["file_b64"])))


def _bytes(wb):
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _pooled_pi(students):
    """Independent calculation from the graded main-five subjects of the candidates who appeared."""
    g = [str(s.get("grade") or "").strip() for c in students if c["result_status"] not in ("ABSENT", "ABST", "AB")
         for s in c["pi_subjects"]]
    g = [x for x in g if x]
    return round(sum(WEIGHTS.get(x, 0) for x in g) * 100 / (len(g) * 8), 2) if g else 0.0


# ── Pass % and P.I. ──────────────────────────────────────────────────────

@pytest.mark.parametrize("cls,fmt", CASES)
def test_one_definition_everywhere(cls, fmt):
    ws = _workspace(cls, fmt)
    calc = calculate_batch_pi([dict(s) for s in ws[cls]], cls, "main_5")
    kv = aggregate_kv_data(calc)
    s, g = kv["school_summary"], kv["gender_breakdown"]
    assert s["total_comp"] and s["total_essential_repeat"], "fixture must contain both cases"
    for row in g.values():
        assert row["pass_percentage"] == round(row["passed"] * 100 / row["appeared"], 2)
        assert row["pass_incl_comp_percentage"] == round((row["passed"] + row["comp"]) * 100 / row["appeared"], 2)
    for k in ("pass_percentage", "pass_incl_comp_percentage", "average_pi"):
        assert s[k] == g["Total"][k]
        assert min(g["M"][k], g["F"][k]) <= s[k] <= max(g["M"][k], g["F"][k])   # a total lies between its parts
    assert s["average_pi"] == _pooled_pi(calc)
    for sex in "MF":
        assert g[sex]["average_pi"] == _pooled_pi([c for c in calc if c["gender"] == sex])

    # same figures as the regional and multi-year reports
    st = build_profile(ws[cls], cls, ws["meta"])["totals"]
    assert (st["pi"], st["pass_pct"], st["pass_incl_comp_pct"]) == \
           (s["average_pi"], s["pass_percentage"], s["pass_incl_comp_percentage"])

    for agg in (aggregate_section_data(calc), aggregate_shift_data(calc)):
        groups = [x["Total"] for x in agg.values() if "Total" in x]
        assert len(groups) == 1        # nobody mapped yet: one section and one shift hold the whole school
        assert groups[0]["mean_pi"] == s["average_pi"] and groups[0]["pass_percentage"] == s["pass_percentage"]
    for name, x in aggregate_stream_wise(calc).items():
        t = x.get("Total") or {}
        if t.get("appeared"):
            assert t["pass_percentage"] == round(t["passed"] * 100 / t["appeared"], 2) and 0 < t["mean_pi"] <= 100, name


def test_excel_summary_matches_page():
    ws = _workspace()
    s = le.handle_api("GET", "/api/analysis/CLASS_X", ws)["json"]["summary"]
    sh = _book(le.handle_api("GET", "/api/export/CLASS_X", ws))["School_Summary"]
    head = {str(c.value).replace("\n", " "): c.column for c in sh[4] if c.value}
    total = next(r for r in range(6, sh.max_row + 1) if "TOTAL" in str(sh.cell(r, 1).value).upper()
                 or sh.cell(r, 2).value == s["total_students"])
    val = lambda h: sh.cell(total, head[h]).value
    pct = lambda h: round(val(h) * (100 if val(h) <= 1 else 1), 2)
    assert val("P.I.") == s["average_pi"]
    assert pct("Pass %") == s["pass_percentage"] and pct("Pass % incl. Comp") == s["pass_incl_comp_percentage"]
    assert sh.cell(5, head["Avg. %"] + 1).value.startswith("90%")


# ── Toppers ──────────────────────────────────────────────────────────────

def test_ties_share_a_rank_and_are_not_cut_off():
    marks = [480, 470, 470, 460, 450, 440, 430, 420, 410, 400, 400, 400, 390, 0]
    t = get_overall_toppers([{"roll_no": str(i), "name": "N", "total_marks": m, "subjects": []}
                             for i, m in enumerate(marks)])["main_5"]
    assert [x["rank"] for x in t] == [1, 2, 2, 4, 5, 6, 7, 8, 9, 10, 10, 10]
    assert get_overall_toppers([]) == {"main_5": [], "best_5": []}


# ── Combined workbook ────────────────────────────────────────────────────

def test_combined_workbook_is_complete():
    ws = _workspace()
    st, body, ws = le.upload_result(ws, _text("CLASS_XII").encode())
    assert st == 200, body
    wb = _book(le.handle_api("GET", "/api/export_combined", ws))
    assert "KENDRIYA VIDYALAYA TEST ONE" in str(wb["School_Summary"]["A1"].value)
    for sheet, cls in (("Subject_Toppers_X", "CLASS_X"), ("Subject_Toppers_XII", "CLASS_XII")):
        single = _book(le.handle_api("GET", f"/api/export/{cls}", ws))["Subject_Toppers"]
        assert [r for r in wb[sheet].iter_rows(min_row=2, values_only=True)] == \
               [r for r in single.iter_rows(min_row=2, values_only=True)]


# ── Student master and teacher mapping ───────────────────────────────────

def _master(rows):
    wb = openpyxl.Workbook()
    wb.active.title = "CLASS X"
    for i, row in enumerate(rows):
        for j, v in enumerate(row, 1):
            wb.active.cell(5 + i, j, v)
    return _bytes(wb)


def _with_sections(ws, layout=(("A", 1), ("B", 1), ("C", 2))):
    rows = [(s["roll_no"], s["name"], s["gender"], *layout[i % len(layout)]) for i, s in enumerate(ws["CLASS_X"])]
    st, body, ws = le.upload_students_master(ws, _master(rows))
    assert st == 200, body
    return ws, rows


def test_corrected_student_file_updates_stored_students():
    ws, rows = _with_sections(_workspace())
    rows[0] = rows[0][:3] + ("D", 1)
    rows[1] = (rows[1][0], None, None, None, None)     # blank cells keep what is stored
    before = dict(ws["students"][rows[1][0]])
    st, body, ws = le.upload_students_master(ws, _master(rows))
    assert body["message"] == f"Imported 0 new students. Updated 1, {len(rows) - 1} unchanged."
    assert ws["students"][rows[0][0]]["section"] == "D" and ws["students"][rows[1][0]] == before
    assert "D" in le.handle_api("GET", "/api/analysis/CLASS_X", ws)["json"]["sections"]


def _template(ws):
    wb = _book(le.handle_api("GET", "/api/advanced-analysis/mapping/template/CLASS_X", ws))
    sh = wb.active
    return wb, sh, [(sh.cell(r, 1).value, sh.cell(r, 2).value) for r in range(4, sh.max_row + 1) if sh.cell(r, 1).value]


def test_mapping_template_lists_the_real_sections():
    ws = _workspace()
    assert _template(ws)[2] == [(sec, sh) for sh in (1, 2) for sec in "ABCD"]
    ws, _ = _with_sections(ws)
    assert _template(ws)[2] == [("A", 1), ("B", 1), ("C", 2)]


def _map(ws, cells):
    """cells: {(section, shift): teacher} for subject 041."""
    wb, sh, classes = _template(ws)
    col = next(c for c in range(3, sh.max_column + 1) if "(041)" in str(sh.cell(3, c).value))
    for i, key in enumerate(classes):
        if key in cells:
            sh.cell(4 + i, col, cells[key])
    st, body, ws = le.upload_mapping(ws, _bytes(wb), "CLASS_X")
    assert st == 200, body
    return body["message"], ws


def _teachers(ws):
    calc = le._get_calculated(ws, "CLASS_X")
    data = le.aggregate_teacher_data(calc, "CLASS_X", ws["mappings"], ws["teachers"])
    return {ws["teachers"][t]["name"]: d["overall"]["Total"]["appeared"] for t, d in data.items()}


def test_corrected_mapping_replaces_the_teacher():
    ws, _ = _with_sections(_workspace())
    _, ws = _map(ws, {("A", 1): "T ONE", ("B", 1): "T TWO"})
    msg, ws = _map(ws, {("A", 1): "T THREE", ("B", 1): "T TWO"})
    assert "Replaced 1, 1 unchanged" in msg
    assert set(_teachers(ws)) == {"T TWO", "T THREE"}
    assert {t["name"] for t in ws["teachers"].values()} == {"T TWO", "T THREE"}


def test_shared_section_counts_for_both_teachers():
    ws, _ = _with_sections(_workspace())
    msg, ws = _map(ws, {("A", 1): "T ONE; T TWO"})
    assert "shared by more than one teacher" in msg
    n = _teachers(ws)
    assert n["T ONE"] == n["T TWO"] > 0
    page = le.render_page("/analysis/CLASS_X/teachers", {}, ws)["content"]
    assert "Shared sections:" in page and "T ONE and T TWO" in page
    lists = [le.handle_api("GET", f"/api/analysis/CLASS_X/teachers/{t}/subjects/041/failed", ws)["json"] for t in ws["teachers"]]
    assert lists[0] == lists[1]
    _, ws = _map(ws, {("A", 1): "T ONE"})
    assert "Shared sections:" not in le.render_page("/analysis/CLASS_X/teachers", {}, ws)["content"]


# ── Upload checks ────────────────────────────────────────────────────────

def test_file_with_several_schools_is_refused():
    txt = _text(schools=[SCHOOL, dict(SCHOOL, code="99002", name="KENDRIYA VIDYALAYA TEST TWO")])
    for confirmed in (False, True):
        st, body, ws = le.upload_result({}, txt.encode(), confirmed=confirmed)
        assert st == 400 and ws is None and "2 schools" in body["error"] and "99002" in body["error"]


def test_incomplete_file_needs_confirmation():
    txt = _text()
    cut = txt[: len(txt) // 2].encode()
    st, body, ws = le.upload_result({}, cut)
    assert st == 409 and ws is None and body["needs_confirmation"] and body["warnings"]
    st, _, ws = le.upload_result({}, cut, confirmed=True)
    assert st == 200 and len(ws["CLASS_X"]) == body["student_count"]


def test_complete_file_is_not_questioned():
    for cls, fmt in CASES:
        st, body, _ = le.upload_result({}, _text(cls, fmt).encode())
        assert st == 200, body
