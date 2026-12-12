"""
Gazette validation, institutional profiles, regional analysis and the
multi-year comparison — all of which run on the user's device.
"""
import json
import math

import pytest

from core import historical, regional, worker_api
from core.aggregation import aggregate_kv_data, aggregate_subject_wise
from core.calculation import calculate_batch_pi
from core.gazette import inspect_gazette, split_by_school
from core.institutional import PrivacyViolation, assert_aggregate_only, build_profile
from core.parser import parse_cbse_file_content
from tests.fixtures.gazette_factory import NAME_MARKER, make_gazette, region_schools


def _parse(cls="CLASS_X", year=2025, fmt="2025", schools=None, seed=1):
    return parse_cbse_file_content(make_gazette(cls, year, fmt, schools=schools, seed=seed))


# ---------------------------------------------------------------------------
# Gazette validation
# ---------------------------------------------------------------------------

def test_inspect_valid_and_metadata():
    res = inspect_gazette(make_gazette("CLASS_XII", 2024, "2025", seed=4), "r.txt")
    assert res["ok"] and res["class_level"] == "CLASS_XII" and res["class_source"] == "header"
    assert res["exam_year"] == "2024" and res["academic_year"] == "2023-24"
    assert res["footer_total"] == len(res["students"]) and not any("footer" in w for w in res["warnings"])


@pytest.mark.parametrize("content,name,needle", [
    ("", "a.txt", "empty"),
    ("\x00\x01\x02 binary", "a.txt", "plain-text"),
    ("Hello, not a gazette", "a.txt", "No student records"),
    ("whatever", "results.pdf", "Unsupported file type"),
])
def test_inspect_rejects_invalid(content, name, needle):
    res = inspect_gazette(content, name)
    assert not res["ok"] and any(needle in e for e in res["errors"])


def test_truncated_file_is_flagged():
    full = make_gazette("CLASS_X", 2025, "2025", schools=region_schools(1), seed=5)
    res = inspect_gazette(full[: len(full) // 2], "t.txt")
    assert res["ok"] and any("TOTAL CANDIDATES" in w for w in res["warnings"])
    tampered = full.replace("TOTAL CANDIDATES :    ", "TOTAL CANDIDATES :    9")
    res = inspect_gazette(tampered, "t.txt")
    assert any("may be incomplete" in w for w in res["warnings"])


def test_multi_school_file_split():
    schools = region_schools(3)
    res = inspect_gazette(make_gazette("CLASS_X", 2025, "2025", schools=schools, seed=2), "m.txt")
    assert [s["school_code"] for s in res["schools"]] == [s["code"] for s in schools]
    groups = split_by_school(res["students"])
    assert sum(len(v) for v in groups.values()) == len(res["students"])


def test_class_from_subject_codes_when_header_missing():
    txt = make_gazette("CLASS_XII", 2025, "2025", seed=3).replace("SENIOR SCHOOL CERTIFICATE EXAMINATION", "EXAMINATION")
    res = inspect_gazette(txt, "x.txt")
    assert res["ok"] and res["class_level"] == "CLASS_XII" and res["class_source"] == "subjects"


# ---------------------------------------------------------------------------
# Institutional profiles (RO) — aggregates only, consistent with KV analysis
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("cls,fmt", [("CLASS_X", "2025"), ("CLASS_XII", "2025"), ("CLASS_X", "2026")])
def test_profile_matches_existing_kv_analysis(cls, fmt):
    sch = [{"code": "99001", "name": "KV T", "n": 60, "absent": 2, "ufm": 1, "comp_rate": 0.1, "er_rate": 0.05}]
    students, meta = _parse(cls, 2025 if fmt == "2025" else 2026, fmt, sch, seed=9)
    p = build_profile(students, cls, meta)
    calc = calculate_batch_pi([dict(s) for s in students], cls, "main_5")
    kv = aggregate_kv_data(calc)
    s = kv["school_summary"]
    t = p["totals"]
    # definitions: PI pooled over main-5 grades (N×W ÷ (grades × 8)), pass % = passed ÷ appeared;
    # the KV Summary's "pass % incl. comp" is kept alongside
    W = {"A1": 8, "A2": 7, "B1": 6, "B2": 5, "C1": 4, "C2": 3, "D1": 2, "D2": 1, "E": 0}
    g = p["overall"]["T"]["grades"]
    assert t["pi"] == round(sum(W[k] * v for k, v in g.items()) * 100 / (sum(g.values()) * 8), 2)
    # equal to the KV Summary's average of student PIs whenever every candidate has five main-subject grades
    graded = [x for x in calc if any(str(sub.get("grade", "")).strip() for sub in x["pi_subjects"])]
    if all(len(x["pi_subjects"]) == 5 for x in graded):
        assert t["pi"] == s["average_pi"]
    assert t["pass_pct"] == round(t["passed"] * 100 / t["appeared"], 2)
    assert t["pass_incl_comp_pct"] == s["pass_percentage"]
    assert (t["passed"], t["comp"], t["er"], t["absent"]) == (s["total_passed"], s["total_comp"], s["total_essential_repeat"], s["total_absent"])
    assert sum(p["overall"]["T"]["bands"].values()) == t["passed"]
    assert round(t["pi_pos_sum"] / t["pi_pos_count"], 2) == s["average_pi"]
    subj = aggregate_subject_wise(calc, cls)
    for code, sp in p["subjects"].items():
        tt = subj[code]["gender_breakdown"]["Total"]
        assert sp["pi"] == tt["average_pi"] and sp["pass_pct"] == tt["pass_percentage"] and sp["fail"] == tt["fail"]


def _without_honours(profile):
    return {k: v for k, v in profile.items() if k != "honours"}


def test_profile_contains_no_student_identifiers_outside_honours():
    students, meta = _parse("CLASS_XII", schools=region_schools(1), seed=7)
    prof = build_profile(students, "CLASS_XII", meta)
    blob = json.dumps(_without_honours(prof))
    assert NAME_MARKER not in blob
    assert not any(s["roll_no"] in blob for s in students)
    # the honours list holds only qualifying students, with only the permitted fields
    h = prof["honours"]
    assert all(x["pct"] >= 90 for x in h["ninety"])
    for person in h["ninety"] + h["all_a1"] + [p for t in h["subject_top"].values() for p in t["students"]]:
        assert set(person) <= {"name", "roll_no", "gender", "stream", "total", "pct", "marks"}
    named = {x["roll_no"] for x in h["ninety"] + h["all_a1"]} | {p["roll_no"] for t in h["subject_top"].values() for p in t["students"]}
    assert len(named) < len(students)


def test_privacy_guard_rejects_student_fields():
    with pytest.raises(PrivacyViolation):
        assert_aggregate_only({"subjects": {"041": {"min_marks_student": {"name": "X"}}}})
    with pytest.raises(PrivacyViolation):
        assert_aggregate_only({"note": "QZXA B"}, [{"name": "QZXA B", "roll_no": "1"}])


def test_ro_process_file_returns_aggregates_only(tmp_path):
    worker_api.init("templates")
    p = tmp_path / "f.txt"
    p.write_text(make_gazette("CLASS_X", 2025, "2025", schools=region_schools(4), seed=8))
    out = worker_api.dispatch("ro_process_file", json.dumps({"filename": "f.txt", "__path_file": str(p)}))
    data = json.loads(out)
    assert data["ok"] and len(data["schools"]) == 4
    rest = json.dumps([dict(s, profile=_without_honours(s["profile"])) for s in data["schools"]])
    assert NAME_MARKER not in rest and '"students"' not in rest and '"roll_no"' not in rest


# ---------------------------------------------------------------------------
# Regional analysis
# ---------------------------------------------------------------------------

def _region(n=8, cls="CLASS_XII", seed=21, outsider=False):
    schools = region_schools(n, seed=seed)
    insts = [{"id": 10 + i, "kv_code": f"K{i}", "name": f"KV {chr(65 + i)}"} for i in range(n)]
    insts.append({"id": 99, "kv_code": "K99", "name": "KV NO DATA"})
    ds = []
    for i, s in enumerate(schools):
        st, meta = parse_cbse_file_content(make_gazette(cls, 2025, "2025", schools=[s], seed=60 + i))
        ds.append({"kv": {"id": 10 + i}, "class_level": cls, "exam_year": "2025", "school_code": s["code"],
                   "profile": build_profile(st, cls, meta)})
    if outsider:
        ds.append(dict(ds[0], kv={"id": 555, "name": "Outside"}))
    return insts, ds


def test_student_weighted_vs_average_of_kvs():
    insts, ds = _region()
    a = regional.analyze(insts, ds, "CLASS_XII", "2025")
    T = [d["profile"]["totals"] for d in ds]
    app = sum(t["appeared"] for t in T)
    assert a["region"]["pass_pct"] == round(sum(t["passed"] for t in T) * 100 / app, 2)
    assert a["region"]["pass_incl_comp_pct"] == round(sum(t["passed"] + t["comp"] for t in T) * 100 / app, 2)
    assert a["region"]["pi"] == round(sum(t["nxw"] for t in T) * 100 / (sum(t["entries"] for t in T) * 8), 2)
    assert a["kv_mean"]["pass_pct"] == round(sum(t["pass_pct"] for t in T) / len(T), 2)
    assert a["region"]["p90"] == round(sum(t["n90"] for t in T) * 100 / app, 2)
    # subject benchmark is pooled grade points, not an average of KV subject PIs
    code = a["subjects"][0]["code"]
    subs = [d["profile"]["subjects"][code] for d in ds if code in d["profile"]["subjects"]]
    exp = round(sum(s["nxw"] for s in subs) / (sum(s["pi_count"] for s in subs) * 8) * 100, 2)
    assert a["subjects"][0]["pi"] == exp


def test_coverage_missing_and_exclusions():
    insts, ds = _region(outsider=True)
    ds.append(dict(ds[1], exam_year="2024"))
    a = regional.analyze(insts, ds, "CLASS_XII", "2025")
    assert a["coverage"]["total_kvs"] == 9 and a["coverage"]["with_data"] == 8
    assert a["coverage"]["missing"][0]["name"] == "KV NO DATA"
    reasons = " ".join(e["reason"] for e in a["excluded"])
    assert "not mapped to your Regional Office" in reasons and "different academic year" in reasons
    assert len(a["rankings"]) == 8  # every eligible KV ranked, no top-N cap


def test_competition_ranking_ties():
    rows = [{"name": "A", "pi": 80.004}, {"name": "B", "pi": 80.0}, {"name": "C", "pi": 79.5},
            {"name": "D", "pi": 79.5}, {"name": "E", "pi": 70.0}]
    assert [(r["name"], r["rank"]) for r in regional.competition_ranks(rows)] == [("A", 1), ("B", 1), ("C", 3), ("D", 3), ("E", 5)]


def test_priority_requires_multiple_indicators():
    insts, ds = _region(12, seed=21)
    a = regional.analyze(insts, ds, "CLASS_XII", "2025")
    for r in a["rankings"]:
        expected = "High" if len(r["flags"]) >= 3 else "Moderate" if len(r["flags"]) == 2 else "Monitor" if r["flags"] else "No flag"
        assert r["priority"] == expected
        assert 0 <= r["composite"] <= 100
    assert any(r["priority"] in ("High", "Moderate") for r in a["rankings"])


def test_kv_detail_gap_decomposition_and_benchmarks():
    insts, ds = _region()
    a = regional.analyze(insts, ds, "CLASS_XII", "2025")
    kid = a["rankings"][-1]["kv_id"]
    d = regional.kv_detail(a, kid, next(x["profile"] for x in ds if x["kv"]["id"] == kid))
    assert math.isclose(d["perf_effect"] + d["mix_effect"], d["kv_all_pi"] - d["region_all_pi"], abs_tol=0.05)
    assert {b["key"] for b in d["bench"]} >= {"pi", "pass_pct", "p90", "not_cleared_rate"}
    assert all(1 <= b["position"] <= b["of"] for b in d["bench"])
    html = json.dumps(d)
    assert NAME_MARKER not in html


def test_compare_all_kvs_and_region_authorisation():
    insts, ds = _region(10)
    dropped = next(iter(ds[3]["profile"]["subjects"]))
    ds[3]["profile"]["subjects"].pop(dropped)          # this KV does not offer one subject
    a = regional.analyze(insts, ds, "CLASS_XII", "2025")
    bench = next(s for s in a["subjects"] if s["code"] == dropped)
    assert bench["kvs"] == 9
    profiles = {d["kv"]["id"]: d["profile"] for d in ds}
    allowed = [i["id"] for i in insts]
    c = regional.compare(a, [r["kv_id"] for r in a["rankings"]], allowed, profiles)
    assert c["count"] == 10 and c["show_charts"] is True
    assert all(len(row["cells"]) == 10 for row in c["matrix"])
    # subjects not offered by a KV are empty cells, not dropped KVs
    assert any(cell is None for row in c["matrix"] for cell in row["cells"])
    with pytest.raises(regional.RegionAuthorizationError):
        regional.compare(a, [10, 555], allowed, profiles)
    with pytest.raises(ValueError):
        regional.compare(a, [10], allowed, profiles)


def test_large_selection_hides_charts_but_keeps_all_rows():
    insts, ds = _region(16, seed=3)
    a = regional.analyze(insts, ds, "CLASS_XII", "2025")
    c = regional.compare(a, [r["kv_id"] for r in a["rankings"]], [i["id"] for i in insts],
                         {d["kv"]["id"]: d["profile"] for d in ds})
    assert c["count"] == 16 and c["show_charts"] is False and len(c["rows"]) == 16


def test_regional_render_through_worker_contains_no_student_data():
    worker_api.init("templates")
    insts, ds = _region(6, cls="CLASS_X")
    payload = {"cache_key": "t1", "institutions": insts, "datasets": ds, "class_level": "CLASS_X", "exam_year": "2025"}
    out = worker_api.dispatch("ro_analyze", json.dumps(payload))
    det = worker_api.dispatch("ro_kv_detail", json.dumps({"cache_key": "t1", "kv_id": 11}))
    cmp_ = worker_api.dispatch("ro_compare", json.dumps({"cache_key": "t1", "kv_ids": [10, 11, 12]}))
    for blob in (out, det, cmp_):
        assert NAME_MARKER not in blob
    with pytest.raises(PermissionError):
        worker_api.dispatch("ro_kv_detail", json.dumps({"cache_key": "t1", "kv_id": 555}))


# ---------------------------------------------------------------------------
# Historical comparison (KV)
# ---------------------------------------------------------------------------

def _years(n, cls="CLASS_X"):
    out = []
    for i, yr in enumerate(range(2026 - n, 2026)):
        st, meta = _parse(cls, yr, "2025", [{"code": "99001", "name": "KV T", "n": 40 + i, "mean": 62 + 3 * i,
                                              "comp_rate": 0.1, "er_rate": 0.03}], seed=yr)
        out.append({"exam_year": str(yr), "class_level": cls, "format_version": meta["format_version"], "students": st})
    return out


def test_year_summary_matches_kv_summary():
    d = _years(1)[0]
    s = historical.summarize_year(d["students"], "CLASS_X", d)
    kv = aggregate_kv_data(calculate_batch_pi([dict(x) for x in d["students"]], "CLASS_X", "main_5"))
    ks = kv["school_summary"]
    assert s["pi"] == ks["average_pi"] and s["pass_incl_comp_pct"] == ks["pass_percentage"]
    assert s["pass_pct"] == round(ks["total_passed"] * 100 / s["appeared"], 2)


def test_years_are_independent_cohorts():
    ds = _years(3)
    base = [historical.summarize_year(d["students"], "CLASS_X", d) for d in ds]
    # give the latest cohort the same roll numbers as the first: results must not change
    rolls = [s["roll_no"] for s in ds[0]["students"]]
    for st, r in zip(ds[2]["students"], rolls):
        st["roll_no"] = r
    again = historical.summarize_year(ds[2]["students"], "CLASS_X", ds[2])
    strip = lambda subs: {c: {k: v for k, v in e.items() if k != "toppers"} for c, e in subs.items()}  # noqa: E731
    assert again["pi"] == base[2]["pi"] and strip(again["subjects"]) == strip(base[2]["subjects"])
    comp = historical.compare_years(base)
    assert comp["labels"] == ["2023", "2024", "2025"]
    pi_row = next(m for m in comp["overview"] if m["key"] == "pi")
    assert pi_row["d_prev"] == round(base[2]["pi"] - base[1]["pi"], 2)
    assert pi_row["d_first"] == round(base[2]["pi"] - base[0]["pi"], 2)


def test_history_command_validation(tmp_path):
    worker_api.init("templates")
    ds = _years(6)
    for bad in (ds[:1], ds):
        with pytest.raises(ValueError):
            worker_api.dispatch("kv_history", json.dumps({"class_level": "CLASS_X", "datasets": bad}))
    with pytest.raises(ValueError):
        worker_api.dispatch("kv_history", json.dumps({"class_level": "CLASS_X", "datasets": [ds[0], ds[0]]}))
    xii = _years(2, "CLASS_XII")
    with pytest.raises(ValueError):
        worker_api.dispatch("kv_history", json.dumps({"class_level": "CLASS_X", "datasets": [ds[0], xii[0]]}))
    for n in (2, 5):
        out = json.loads(worker_api.dispatch("kv_history", json.dumps({"class_level": "CLASS_X", "datasets": ds[:n]})))
        assert len(out["labels"]) == n and "Observations" in out["html"] and "Suggested focus areas" in out["html"]


def test_subject_union_handles_different_combinations():
    a = _years(2, "CLASS_XII")
    s0 = historical.summarize_year(a[0]["students"], "CLASS_XII", a[0])
    s1 = historical.summarize_year(a[1]["students"], "CLASS_XII", a[1])
    s1["subjects"].pop(next(iter(s1["subjects"])))
    comp = historical.compare_years([s0, s1])
    missing = [s for s in comp["subjects"] if s["per_year"][1] is None]
    assert missing and missing[0]["d_pi"] is None and missing[0]["status"] == "n/a"
