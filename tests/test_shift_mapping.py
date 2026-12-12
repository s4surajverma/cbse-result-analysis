"""
Shift-wise split of a school's results for the Regional Office: mapping workbook,
reading the returned workbook, splitting and storing as (S1) / (S2).
"""
import base64
import io
import json

import openpyxl
import pytest

from core import regional, worker_api
from core.gazette import inspect_gazette, split_by_school
from core.institutional import build_profile
from core.local_engine import upload_students_master
from core.shift_mapping import build_template, parse_shift, read_mapping, split_students
from core.template_generator import generate_student_template
from tests.fixtures.gazette_factory import make_gazette

SCHOOL = {"code": "97500", "name": "KENDRIYA VIDYALAYA TWO SHIFT TEST", "n": 80, "absent": 1, "comp_rate": 0.05, "er_rate": 0.02}


def _gazette(tmp_path, cls="CLASS_X", year=2026):
    text = make_gazette(cls, year, "2026" if year >= 2026 else "2025", schools=[SCHOOL], seed=11)
    p = tmp_path / f"g_{cls}_{year}.txt"
    p.write_text(text)
    res = inspect_gazette(text, "g.txt")
    return p, res["students"]


def _fill(raw, cls, value_for):
    wb = openpyxl.load_workbook(io.BytesIO(raw))
    ws = wb["CLASS X" if cls == "CLASS_X" else "CLASS XII"]
    col = 5 if cls == "CLASS_X" else 6
    rows = [r for r in range(5, ws.max_row + 1) if ws.cell(r, 1).value]
    for i, r in enumerate(rows):
        ws.cell(r, col).value = value_for(i, len(rows))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.mark.parametrize("value,expected", [
    (1, 1), (2.0, 2), ("1", 1), (" 2 ", 2), ("S1", 1), ("s-2", 2), ("Shift-1", 1), ("SHIFT 2", 2),
    ("I", 1), ("II", 2), (None, None), ("", None), (3, "?"), ("morning", "?"),
])
def test_parse_shift(value, expected):
    assert parse_shift(value) == expected


@pytest.mark.parametrize("cls", ["CLASS_X", "CLASS_XII"])
def test_template_round_trip(tmp_path, cls):
    _, students = _gazette(tmp_path, cls)
    raw = build_template(students, "97500", SCHOOL["name"], cls, "2026")
    wb = openpyxl.load_workbook(io.BytesIO(raw))
    sheet = "CLASS X" if cls == "CLASS_X" else "CLASS XII"
    assert wb.sheetnames[0] == sheet and wb["_meta"].sheet_state == "veryHidden"
    ws = wb[sheet]
    assert ws.cell(4, 1).value == "CBSE Roll Number" and str(ws.cell(4, 5 if cls == "CLASS_X" else 6).value).startswith("Shift")
    assert sum(1 for r in range(5, ws.max_row + 1) if ws.cell(r, 1).value) == len(students)
    col = 5 if cls == "CLASS_X" else 6
    assert ws.protection.sheet and ws.cell(5, 1).protection.locked and not ws.cell(5, col).protection.locked
    filled = _fill(raw, cls, lambda i, n: 1 if i < n // 2 else 2)
    m = read_mapping(filled)
    assert m["ok"] and m["meta"]["school_code"] == "97500" and m["meta"]["class_level"] == cls and m["meta"]["exam_year"] == "2026"
    st = m["stats"][cls]
    assert st["s1"] + st["s2"] == len(students) and st["blank"] == 0


def test_template_loads_in_kv_advanced_analysis(tmp_path):
    """The RO's mapping file is also a valid KV student-master upload (section / shift analysis)."""
    _, students = _gazette(tmp_path)
    filled = _fill(build_template(students, "97500", SCHOOL["name"], "CLASS_X", "2026"), "CLASS_X", lambda i, n: 1 + i % 2)
    status, body, ws = upload_students_master({}, filled)
    assert status == 200 and len(ws["students"]) == len(students)
    assert {s["shift"] for s in ws["students"].values()} == {1, 2}


def test_kv_student_master_workbook_is_accepted(tmp_path):
    """A KV may return its own Advanced Analysis student master instead (no school details inside)."""
    _, students = _gazette(tmp_path)
    p = tmp_path / "sm.xlsx"
    generate_student_template(str(p), "2026", {"CLASS_X": [{"roll_no": s["roll_no"], "name": s["name"], "gender": s["gender"]} for s in students]})
    filled = _fill(p.read_bytes(), "CLASS_X", lambda i, n: "S1" if i % 3 else "S2")
    m = read_mapping(filled)
    assert m["ok"] and m["meta"] is None and len(m["maps"]["CLASS_X"]) == len(students)


def test_read_mapping_rejects_other_files():
    wb = openpyxl.Workbook()
    wb.active["A1"] = "hello"
    buf = io.BytesIO()
    wb.save(buf)
    assert not read_mapping(buf.getvalue())["ok"]
    assert not read_mapping(b"not an excel file")["ok"]


def test_split_rules(tmp_path):
    _, students = _gazette(tmp_path)
    rolls = [s["roll_no"] for s in students]
    full = {r: (1 if i % 2 else 2) for i, r in enumerate(rolls)}
    groups, rep = split_students(students, full)
    assert rep["s1"] + rep["s2"] == len(students) and not rep.get("needs_blank") and not rep.get("error")
    partial = dict(list(full.items())[:-3])
    _, rep = split_students(students, partial)
    assert rep["needs_blank"] and rep["unmapped"] == 3
    groups, rep = split_students(students, partial, blank_as=2)
    assert not rep.get("needs_blank") and rep["s1"] + rep["s2"] == len(students)
    _, rep = split_students(students, {"999": 1, "998": 2})
    assert "does not appear to belong" in rep["error"]
    _, rep = split_students(students, {r: 1 for r in rolls})
    assert rep["single"] == 1


def test_process_file_splits_into_two_units(tmp_path):
    worker_api.init("templates")
    path, students = _gazette(tmp_path)
    tmpl = json.loads(worker_api.dispatch("ro_shift_templates", json.dumps(
        {"items": [{"field": "file", "school_code": "97500"}], "__path_file": str(path)})))
    filled = _fill(base64.b64decode(tmpl["file_b64"]), "CLASS_X", lambda i, n: 1 if i < 50 else 2)
    m = read_mapping(filled)
    out = json.loads(worker_api.dispatch("ro_process_file", json.dumps(
        {"__path_file": str(path), "filename": "g.txt", "shift_maps": {"97500": {"map": m["maps"]["CLASS_X"]}}})))
    s = out["schools"][0]
    assert [p["shift"] for p in s["parts"]] == [1, 2]
    assert s["parts"][0]["count"] + s["parts"][1]["count"] == s["count"]
    t = [p["profile"]["totals"] for p in s["parts"]]
    assert t[0]["registered"] + t[1]["registered"] == s["profile"]["totals"]["registered"]
    assert t[0]["passed"] + t[1]["passed"] == s["profile"]["totals"]["passed"]
    # no roll-number → shift mapping is returned or kept in a profile
    blob = json.dumps(s["parts"])
    assert '"map"' not in blob and not any(r in json.dumps(p["profile"]["overall"]) for p in s["parts"] for r in list(m["maps"]["CLASS_X"])[:5])


def test_whole_school_superseded_by_shift_units(tmp_path):
    _, students = _gazette(tmp_path)
    rolls = [s["roll_no"] for s in students]
    groups, _ = split_students(students, {r: (1 if i % 2 else 2) for i, r in enumerate(rolls)})
    whole = build_profile(students, "CLASS_X", {"exam_year": 2026})
    s1 = build_profile(groups[1], "CLASS_X", {"exam_year": 2026})
    s2 = build_profile(groups[2], "CLASS_X", {"exam_year": 2026})
    insts = [{"id": 975000, "kv_code": "97500", "name": "KV T"}, {"id": 975001, "kv_code": "97500", "name": "KV T (S1)"},
             {"id": 975002, "kv_code": "97500", "name": "KV T (S2)"}]
    ds = [{"kv": {"id": 975000 + sh, "name": n, "school_code": "97500", "shift": sh}, "class_level": "CLASS_X", "exam_year": "2026",
           "school_code": "97500", "profile": p} for sh, n, p in ((0, "KV T", whole), (1, "KV T (S1)", s1), (2, "KV T (S2)", s2))]
    included, excluded = regional.select_datasets(insts, ds, "CLASS_X", "2026")
    assert sorted(d["kv"]["shift"] for d in included) == [1, 2]
    assert any("shift-wise" in e["reason"] for e in excluded)
    a = regional.analyze(insts, ds, "CLASS_X", "2026")
    assert a["region"]["appeared"] == whole["totals"]["appeared"]          # counted once, not twice


def test_file_processing_does_not_need_the_spreadsheet_library(tmp_path):
    """The on-device engine loads openpyxl only for Excel work; processing a result file must not import it."""
    import subprocess
    import sys
    path, _ = _gazette(tmp_path)
    code = (
        "import sys, json; sys.modules['openpyxl'] = None\n"
        "from core import worker_api\n"
        f"out = json.loads(worker_api.dispatch('ro_process_file', json.dumps({{'__path_file': {str(path)!r}, 'filename': 'g.txt', "
        "'shift_maps': {'97500': {'map': {}, 'blank_as': 1}}})))\n"
        "assert out['ok'] and out['schools'][0]['count'] > 0, out['errors']\n"
        "print('ok')\n"
    )
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(__import__('pathlib').Path(__file__).resolve().parents[1]))
    assert res.returncode == 0 and res.stdout.strip() == "ok", res.stderr[-800:]
