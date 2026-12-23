"""
Result figures, Regional Office result reports (tables + Excel workbooks)
and the historical comparisons (KV and Regional Office).
"""
import base64
import copy
import glob
import io
import json
import os
import re

import openpyxl
import pytest

from core import historical, result_figures as RF, ro_excel, ro_history, ro_reports, worker_api
from core.calculation import calculate_batch_pi
from core.gazette import decode_bytes, inspect_gazette, split_by_school
from core.institutional import build_profile
from core.parser import parse_cbse_file_content
from tests.fixtures.gazette_factory import NAME_MARKER, make_gazette, region_schools

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Five years of one KV; found by its files, whatever the folder is called
SAMPLE_KV = next((os.path.dirname(p) for p in glob.glob(os.path.join(ROOT, "TEST_SAMPLE_FILES", "*", "69081 (2023-24).TXT"))), "")

# The application must never present itself or its reports as official KVS software / formats.
BANNED = re.compile(r"official|proforma|kvs[- ]?format|\bHQ\b|generated through", re.I)


def assert_neutral(text, where=""):
    m = BANNED.search(text or "")
    assert m is None, f"forbidden wording {m.group(0)!r} in {where}: …{text[max(0, m.start() - 60):m.end() + 60]}…"


# ---------------------------------------------------------------------------
# Definitions
# ---------------------------------------------------------------------------

def _calc(cls="CLASS_X", year=2025, fmt="2025", schools=None, seed=1):
    st, meta = parse_cbse_file_content(make_gazette(cls, year, fmt, schools=schools, seed=seed))
    return calculate_batch_pi([dict(s) for s in st], cls, "main_5"), st, meta


def test_block_definitions():
    calc, _, _ = _calc(schools=[{"code": "99001", "name": "KV T", "n": 70, "absent": 2, "ufm": 1,
                                 "comp_rate": 0.1, "er_rate": 0.05}], seed=4)
    f = RF.block_figures(RF.result_block(calc))
    T = f["T"]
    assert T["appeared"] == T["passed"] + T["comp"] + T["fail"]
    assert T["registered"] == T["appeared"] + T["absent"]
    assert T["pass_pct"] == round(T["passed"] * 100 / T["appeared"], 2)
    assert sum(T["bands"].values()) == T["passed"]                  # bands count passed students only
    assert T["pi"] == round(T["nxw"] * 100 / (T["entries"] * 8), 2)
    for k in ("appeared", "passed", "comp", "fail", "entries", "nxw"):
        assert f["B"][k] + f["G"][k] == T[k]
    # UFM candidates have no grades and add no grade entries
    ufm = [s for s in calc if str(s["result_status"]).upper() == "UFM"]
    assert ufm and T["entries"] == sum(1 for s in calc if RF.result_status(s) != "ABSENT"
                                       for x in s["pi_subjects"] if str(x.get("grade", "")).strip())


def test_blocks_merge_additively():
    a, _, _ = _calc(seed=1)
    b, _, _ = _calc(seed=2)
    merged = RF.figures(RF.merge_blocks([RF.result_block(a), RF.result_block(b)])["T"])
    pooled = RF.figures(RF.result_block(a + b)["T"])
    assert merged == pooled


@pytest.mark.skipif(not os.path.isdir(SAMPLE_KV), reason="sample result files not present")
def test_reference_report_figures_reproduced():
    """KV 69081, Class X 2023-24 — figures as printed in the reference regional report."""
    path = os.path.join(SAMPLE_KV, "69081 (2023-24).TXT")
    raw = open(path, "rb").read()
    res = inspect_gazette(decode_bytes(raw), "f.txt", len(raw))
    calc = calculate_batch_pi(copy.deepcopy(res["students"]), "CLASS_X", "main_5")
    f = RF.block_figures(RF.result_block(calc))
    assert (f["B"]["appeared"], f["G"]["appeared"], f["T"]["appeared"]) == (27, 20, 47)
    assert (f["B"]["pi"], f["G"]["pi"], f["T"]["pi"]) == (60.46, 62.75, 61.44)
    assert [f["T"]["bands"][b] for b in RF.BANDS] == [0, 8, 24, 14, 1]
    assert [f["B"]["bands"][b] for b in RF.BANDS] == [0, 5, 14, 7, 1]
    assert [f["T"]["grades"][g] for g in RF.GRADES] == [25, 23, 44, 44, 45, 28, 20, 6, 0]
    sub = {c: RF.subject_figures(v["T"]) for c, v in RF.subject_blocks(calc, "CLASS_X").items()}
    assert (sub["184"]["pi"], sub["184"]["nxw"], sub["184"]["entries"]) == (42.82, 161, 47)
    assert (sub["002"]["pi"], sub["241"]["pi"]) == (71.88, 65.22)
    blk = RF.subject_blocks(calc, "CLASS_X")["184"]
    assert (RF.subject_figures(blk["B"])["pi"], RF.subject_figures(blk["G"])["pi"]) == (41.67, 44.38)


# ---------------------------------------------------------------------------
# Regional Office reports
# ---------------------------------------------------------------------------

def _region_data(cls, year, ids, seed, fmt="2025"):
    schools = [dict(s, code=str(90000 + i), roll_base=24000000 + i * 1000 + year % 10 * 100000)
               for i, s in zip(ids, region_schools(len(ids), seed=seed))]
    res = inspect_gazette(make_gazette(cls, year, fmt, schools=schools, seed=seed), "s.txt")
    groups = split_by_school(res["students"])
    return [{"kv": {"id": i, "name": f"KV {i:02d}"}, "class_level": cls, "exam_year": str(year), "school_code": str(90000 + i),
             "file_name": "s.txt", "profile": build_profile(groups[str(90000 + i)], cls, {"exam_year": year, "format_version": fmt})}
            for i in ids]


@pytest.fixture(scope="module")
def region():
    insts = [{"id": i, "kv_code": f"K{i}", "name": f"KV {i:02d}", "state": "BIHAR"} for i in range(1, 11)]
    x = _region_data("CLASS_X", 2025, range(1, 10), 31)
    xii = _region_data("CLASS_XII", 2025, range(1, 8), 32)
    hist = _region_data("CLASS_X", 2024, range(1, 9), 33) + _region_data("CLASS_X", 2023, range(2, 9), 34)
    rep = ro_reports.build_year_report(insts, x + xii, "2025", "Testpur", history=hist)
    return {"insts": insts, "x": x, "xii": xii, "hist": hist, "rep": rep}


def test_year_report_tables(region):
    rep = region["rep"]
    X, XII = rep["classes"]["CLASS_X"], rep["classes"]["CLASS_XII"]
    assert len(X["kvs"]) == 9 and len(XII["kvs"]) == 7
    assert X["coverage"]["missing"][0]["name"] == "KV 10"
    assert [r["name"] for r in X["kvs"]] == sorted(r["name"] for r in X["kvs"])
    tot = X["total"]["T"]
    assert tot["appeared"] == sum(r["fig"]["T"]["appeared"] for r in X["kvs"])
    assert tot["pass_pct"] == round(tot["passed"] * 100 / tot["appeared"], 2)
    # toppers: passed and ≥ 90%, competition positions
    assert all(t["pct"] >= 90 for t in X["toppers"])
    pos = [(t["total"], t["position"]) for t in X["toppers"]]
    for (m1, p1), (m2, p2) in zip(pos, pos[1:]):
        assert (p2 == p1) if m1 == m2 else (p2 > p1)
    # KV lists by pass %
    assert {r["name"] for r in X["lists"]["100"]} == {r["name"] for r in X["kvs"] if r["fig"]["T"]["pass_pct"] >= 100}
    assert len(X["lists"]["60"]) >= len(X["lists"]["90"]) >= len(X["lists"]["100"])
    # 3-year comparison uses the stored history for earlier years
    cmp_ = X["comparison"]
    assert cmp_["years"] == ["2023", "2024", "2025"] and cmp_["kvs_with_data"] == [7, 8, 9]
    first = next(r for r in cmp_["rows"] if r["name"] == "KV 01")
    assert first["values"][0] is None and first["values"][1] is not None
    # streams and subjects
    assert [s["name"] for s in XII["streams"]] == RF.STREAMS
    for s in X["subjects"]:
        assert s["total"]["T"]["appeared"] == sum(r["fig"]["T"]["appeared"] for r in s["kvs"])
        assert [r["position"] for r in s["ranking"]] == sorted(r["position"] for r in s["ranking"])
    both = {r["name"] for r in rep["both_100"]}
    assert both == {r["name"] for r in X["lists"]["100"]} & {r["name"] for r in XII["lists"]["100"]}


def _overlaps(ws):
    seen, bad = set(), 0
    for mr in ws.merged_cells.ranges:
        for r in range(mr.min_row, mr.max_row + 1):
            for c in range(mr.min_col, mr.max_col + 1):
                bad += (r, c) in seen
                seen.add((r, c))
    return bad


def test_excel_report_set(region):
    rep = dict(region["rep"], letterhead=dict(region["rep"]["letterhead"], address="Test Address"))
    files = dict(ro_excel.report_files(rep, which) for which in ro_excel.REPORTS)
    names = list(files)
    assert [n[0] for n in names] == list("ABCDEFG")
    for n in names:
        wb = openpyxl.load_workbook(io.BytesIO(files[n]))
        for ws in wb.worksheets:
            assert _overlaps(ws) == 0, (n, ws.title)
            for row in ws.iter_rows(values_only=True):
                for v in row:
                    if isinstance(v, str):
                        assert_neutral(v, f"{n} / {ws.title}")
            assert_neutral(ws.title, n)
    tables = openpyxl.load_workbook(io.BytesIO(files[names[2]]))
    for sheet in ("Index", "10 A", "10 L", "10 M", "12 A1", "12 E1", "12 N"):
        assert sheet in tables.sheetnames
    ws = tables["10 A"]
    assert ws["A3"].value == "Test Address"
    links = {c.hyperlink.location for row in ws.iter_rows(max_row=3) for c in row if c.hyperlink}
    assert links == {"'Index'!A1"}                      # back-link is an in-workbook link
    idx_links = {c.hyperlink.location for row in tables["Index"].iter_rows() for c in row if c.hyperlink}
    assert "'10 A'!A1" in idx_links and "'12 N'!A1" in idx_links
    tot = region["rep"]["classes"]["CLASS_X"]["total"]["T"]
    region_tot = [r for r in ws.iter_rows(values_only=True) if r[4] == "Tot"][-1]      # last B/G/Tot group = region
    assert region_tot[5] == tot["appeared"] and region_tot[9] == tot["pass_pct"] and region_tot[15] == tot["pi"]
    # the overview sheet holds both classes side by side
    ov = openpyxl.load_workbook(io.BytesIO(files[names[0]]))["CBSE Result Analysis"]
    assert any(r[1] == "KV 01" for r in ov.iter_rows(values_only=True))


def test_report_through_worker(region):
    worker_api.init("templates")
    args = {"cache_key": "rep1", "institutions": region["insts"], "datasets": region["x"] + region["xii"],
            "history": region["hist"], "exam_year": "2025", "region_name": "Testpur"}
    out = json.loads(worker_api.dispatch("ro_report_view", json.dumps(dict(args, class_level="CLASS_XII"))))
    assert out["available"] == {"CLASS_X": True, "CLASS_XII": True} and "Table 12 A" in out["html"]
    assert_neutral(out["html"], "Class XII report view")
    assert_neutral(json.loads(worker_api.dispatch("ro_report_view", json.dumps(dict(args, class_level="CLASS_X"))))["html"], "Class X report view")
    assert not BANNED.search(region["rep"]["classes"]["CLASS_X"]["subjects"][0]["label"])
    code = region["rep"]["classes"]["CLASS_X"]["subjects"][0]["code"]
    sub = json.loads(worker_api.dispatch("ro_report_subject", json.dumps({"cache_key": "rep1", "class_level": "CLASS_X", "code": code})))
    assert "P.I. ranking of KVs" in sub["html"]
    exp = json.loads(worker_api.dispatch("ro_report_export", json.dumps({"cache_key": "rep1", "which": "pi_X",
                                                                          "letterhead": {"signatories": ["AC (Acad)"]}})))
    wb = openpyxl.load_workbook(io.BytesIO(base64.b64decode(exp["file_b64"])))
    assert exp["filename"].startswith("F_2025") and wb.sheetnames[0] == "Index"
    with pytest.raises(LookupError):
        worker_api.dispatch("ro_report_view", json.dumps({"cache_key": "unknown-key", "class_level": "CLASS_X"}))


# ---------------------------------------------------------------------------
# Regional historical comparison
# ---------------------------------------------------------------------------

def test_ro_history(region):
    ds = region["x"] + region["hist"]
    h = ro_history.compare(region["insts"], ds, "CLASS_X", ["2025", "2023", "2024"], "Testpur")
    assert h["labels"] == ["2023", "2024", "2025"] and [p["kvs"] for p in h["years"]] == [7, 8, 9]
    last = h["years"][-1]
    assert last["region"]["T"]["pi"] == region["rep"]["classes"]["CLASS_X"]["total"]["T"]["pi"]
    kv1 = next(r for r in h["kv_rows"] if r["name"] == "KV 01")
    assert kv1["cells"][0] is None and kv1["d_pi"] is not None
    for p in h["years"]:
        ranks = sorted(p["ranks"].values())
        assert ranks[0] == 1 and len(ranks) == p["kvs"]
    assert any("differs between years" in o for o in h["observations"])
    for bad in (["2025"], ["2019", "2020", "2021", "2022", "2023", "2024"]):
        with pytest.raises(ValueError):
            ro_history.compare(region["insts"], ds, "CLASS_X", bad)
    worker_api.init("templates")
    args = {"institutions": region["insts"], "datasets": ds, "class_level": "CLASS_X", "years": ["2024", "2025"], "region_name": "Testpur"}
    html = json.loads(worker_api.dispatch("ro_history", json.dumps(args)))["html"]
    assert "KV-wise trends" in html and NAME_MARKER not in html
    assert_neutral(html, "RO history view")
    exp = json.loads(worker_api.dispatch("ro_history_export", json.dumps(args)))
    wb = openpyxl.load_workbook(io.BytesIO(base64.b64decode(exp["file_b64"])))
    assert {"Overview", "Region Year-wise", "KV Pass %", "KV PI & Rank", "Subject PI"} <= set(wb.sheetnames)
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            for v in row:
                if isinstance(v, str):
                    assert_neutral(v, f"RO history workbook / {ws.title}")


# ---------------------------------------------------------------------------
# KV historical comparison — subject continuity, drill-down, export
# ---------------------------------------------------------------------------

def _kv_years():
    out = []
    combos = {2024: "184", 2025: "101"}
    for yr, eng in combos.items():
        st, meta = parse_cbse_file_content(make_gazette("CLASS_X", yr, "2025", schools=[{"code": "99001", "name": "KV T", "n": 45}], seed=yr))
        for s in st:  # make the English course code depend on the year, as when a KV changes course
            for sub in s["subjects"]:
                if sub["subject_code"] in ("184", "101"):
                    sub["subject_code"] = eng
        out.append({"exam_year": str(yr), "class_level": "CLASS_X", "format_version": "2025", "students": st})
    return out


def test_subject_grouping_follows_code_changes():
    ds = _kv_years()
    sums = [historical.summarize_year(d["students"], "CLASS_X", d) for d in ds]
    plain = historical.compare_years(sums, class_level="CLASS_X")
    grouped = historical.compare_years(sums, group_subjects=True, class_level="CLASS_X")
    codes = {s["code"] for s in plain["subjects"]}
    assert {"184", "101"} <= codes and plain["suggest_group"]
    eng = next(s for s in grouped["subjects"] if s["name"].startswith("English"))
    assert eng["years_offered"] == 2 and eng["codes_by_year"] == [["184"], ["101"]] and eng["code_changed"]
    assert eng["d_pi"] is not None
    # grouped totals are the sum of the member subjects
    e24 = sums[0]["subjects"]["184"]
    assert eng["per_year"][0]["appeared"] == e24["appeared"] and eng["per_year"][0]["pi"] == e24["pi"]


def test_kv_history_render_and_export():
    worker_api.init("templates")
    ds = _kv_years()
    args = {"class_level": "CLASS_X", "datasets": ds, "group_subjects": True, "kv_name": "KV T"}
    html = json.loads(worker_api.dispatch("kv_history", json.dumps(args)))["html"]
    for needle in ("Year-wise result tables", "A · Year-wise result", "data-drillpane", "Subject topper(s)"):
        assert needle in html
    assert_neutral(html, "KV history view")
    exp = json.loads(worker_api.dispatch("kv_history_export", json.dumps(args)))
    wb = openpyxl.load_workbook(io.BytesIO(base64.b64decode(exp["file_b64"])))
    assert {"Index", "Year-wise Result", "Grade-wise", "Subject PI", "Subject Detail", "Subjects 2025", "Toppers"} <= set(wb.sheetnames)
    for ws in wb.worksheets:
        assert _overlaps(ws) == 0
        for row in ws.iter_rows(values_only=True):
            for v in row:
                if isinstance(v, str):
                    assert_neutral(v, f"KV history workbook / {ws.title}")


@pytest.mark.skipif(not os.path.isdir(SAMPLE_KV), reason="sample result files not present")
def test_five_year_sample_grouping():
    ds = []
    for fn in sorted(os.listdir(SAMPLE_KV)):
        raw = open(os.path.join(SAMPLE_KV, fn), "rb").read()
        res = inspect_gazette(decode_bytes(raw), fn, len(raw))
        ds.append({"exam_year": res["exam_year"], "format_version": res["format_version"], "students": res["students"]})
    sums = [historical.summarize_year(d["students"], "CLASS_X", d) for d in ds]
    c = historical.compare_years(sums, group_subjects=True, class_level="CLASS_X")
    assert c["labels"] == ["2022", "2023", "2024", "2025", "2026"] and c["mixed_grading"]
    by_name = {s["name"]: s for s in c["subjects"]}
    assert by_name["English (all courses)"]["years_offered"] == 5
    assert by_name["Sanskrit (all courses)"]["codes_by_year"] == [["122"], ["122"], ["122"], ["119"], ["119"]]
    assert c["years"][2]["bgt"]["T"]["pi"] == 61.44


def test_pages_and_static_text_are_neutral():
    """No template, script or stylesheet describes the software or its reports as official KVS material."""
    # the only permitted mention: citations of the KVS HQ clarification letter on grade conversion
    allowed_citation = re.compile(r"KVS\s+HQ\s+Clarification|KVSHQs", re.I)
    for folder, exts in (("templates", (".html",)), ("static/js", (".js",)), ("static/css", (".css",)), ("core", (".py",))):
        for dirpath, _, files in os.walk(os.path.join(ROOT, folder)):
            for fn in files:
                if fn.endswith(exts):
                    text = allowed_citation.sub("", open(os.path.join(dirpath, fn), encoding="utf-8").read())
                    assert_neutral(text, os.path.relpath(os.path.join(dirpath, fn), ROOT))
