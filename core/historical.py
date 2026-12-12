"""
Historical (multi-year) comparison for a single Kendriya Vidyalaya.

Runs on the user's device. Every academic year is an INDEPENDENT student
cohort: years are summarised separately with the existing calculation and
aggregation functions, and only those summaries are compared. Students are
never matched across years (identical roll numbers in different years are
unrelated).
"""
import copy

from core import result_figures as RF
from core.aggregation import (
    aggregate_kv_data,
    aggregate_stream_wise,
    get_90plus_best5_students,
    get_90plus_main_students,
    get_all_a1_students,
    get_overall_toppers,
    get_subject_toppers,
)
from core.calculation import calculate_batch_pi

GRADE_KEYS = ["A1", "A2", "B1", "B2", "C1", "C2", "D1", "D2", "E"]
BUCKET_KEYS = ["90-100", "75-89.9", "60-74.9", "45-59.9", "33-44.9", "< 33"]

# Thresholds used for classifications (documented on the page)
SUBJECT_CHANGE_POINTS = 2.0      # PI change treated as improvement/decline
FOCUS_GAP_POINTS = 5.0           # subject PI this far below the KV PI → focus
FOCUS_FAIL_RATE = 5.0            # subject failure rate (%) → focus
MIN_SUBJECT_APPEARED = 5         # ignore very small subject groups for insights


def _pct(n, d):
    return round(n * 100.0 / d, 2) if d else 0.0


def _int_marks(m):
    if isinstance(m, (int, float)):
        return int(m)
    if isinstance(m, str) and m.strip().isdigit():
        return int(m.strip())
    return 0


def _is_subject_fail(sub):
    """Same rule as get_subject_failures: grade E/F or numeric marks < 33; absent excluded."""
    grade = str(sub.get("grade", "")).strip().upper()
    marks_str = str(sub.get("marks", "")).strip()
    if grade in ("AB", "ABSENT", "ABST"):
        return False
    if grade in ("E", "F"):
        return True
    return marks_str.isdigit() and int(marks_str) < 33


def count_high_achievers(calc, class_level, threshold_total):
    """Main-5 achievers using the same rule as get_90plus_main_students (sum of PI subjects / 500)."""
    n = 0
    for s in calc:
        pi_subs = s.get("pi_subjects", [])
        if pi_subs and sum(_int_marks(x.get("marks", 0)) for x in pi_subs) >= threshold_total:
            n += 1
    return n


def count_high_achievers_best5(calc, threshold_total):
    """Best-5 achievers using the same rule as get_90plus_best5_students."""
    n = 0
    for s in calc:
        marks = sorted((_int_marks(x.get("marks", 0)) for x in s.get("subjects", [])), reverse=True)
        if len(marks) >= 5 and sum(marks[:5]) >= threshold_total:
            n += 1
    return n


def failure_concentration(calc):
    """Students (COMP / E.R.) by number of failed subjects: {'1': n, '2': n, '3+': n}."""
    out = {"1": 0, "2": 0, "3+": 0}
    for s in calc:
        status = str(s.get("result_status", "")).upper()
        if not ("COMP" in status or "REPEAT" in status or status == "FAIL"):
            continue
        k = sum(1 for sub in s.get("subjects", []) if _is_subject_fail(sub))
        if k <= 0:
            continue
        out["1" if k == 1 else "2" if k == 2 else "3+"] += 1
    return out


# Subjects whose CBSE code changed between years (or that exist at two levels)
# and can be followed as one line when "group related subjects" is chosen.
SUBJECT_FAMILIES = {
    "CLASS_X": [
        ("ENG", "English (all courses)", ["184", "101"]),
        ("HIN", "Hindi (Course A / B)", ["002", "085"]),
        ("SKT", "Sanskrit (all courses)", ["122", "119"]),
        ("MAT", "Mathematics (Standard / Basic)", ["041", "241"]),
        ("URD", "Urdu (Course A / B)", ["003", "303"]),
    ],
    "CLASS_XII": [
        ("ENG", "English (Core / Elective)", ["301", "001"]),
        ("HIN", "Hindi (Core / Elective)", ["302", "002"]),
        ("SKT", "Sanskrit (Core / Elective)", ["322", "022"]),
        ("URD", "Urdu (Core / Elective)", ["303", "003"]),
    ],
}


def family_map(class_level):
    out = {}
    for key, name, codes in SUBJECT_FAMILIES.get(class_level, []):
        for c in codes:
            out[c] = (f"F:{key}", name)
    return out


def _subject_entry(stats, name, codes, toppers=None):
    """Per-year subject entry (T figures plus boys/girls and grades) from additive B/G/T stats."""
    t = RF.subject_figures(stats["T"])
    b = RF.subject_figures(stats["B"])
    g = RF.subject_figures(stats["G"])
    return dict(t, name=name, codes=sorted(codes), ninety_plus=t["n90"],
                boys_pi=b["pi"], girls_pi=g["pi"], boys_pass=b["pass_pct"], girls_pass=g["pass_pct"],
                boys_app=b["appeared"], girls_app=g["appeared"], bg={"B": b, "G": g, "T": t},
                toppers=toppers or {"marks": 0, "names": []})


def summarize_year(students, class_level, meta=None, calc_mode="main_5", include_names=True):
    """Aggregate one academic year (one class) using the existing analysis functions."""
    meta = meta or {}
    calc = calculate_batch_pi(copy.deepcopy(students), class_level, calc_mode)
    kv = aggregate_kv_data(calc, meta.get("school_name", ""))
    s = kv["school_summary"]
    g = kv["gender_breakdown"]
    total = g.get("Total", {})
    appeared = total.get("appeared", 0)
    bgt = RF.block_figures(RF.result_block(calc))

    subject_stats = RF.subject_blocks(calc, class_level)
    sub_top = {}
    if include_names:
        for t in get_subject_toppers(calc, class_level):
            if t["marks"] > 0:
                e = sub_top.setdefault(t["subject_code"], {"marks": t["marks"], "names": []})
                e["names"].append(f"{t.get('student_name') or ''} [{t.get('roll_no') or ''}]")
    subjects = {}
    for code, blk in subject_stats.items():
        subjects[code] = dict(_subject_entry(blk, blk["subject"], [code], sub_top.get(code)), code=code)

    streams, stream_bgt = {}, {}
    if class_level == "CLASS_XII":
        for name, cats in aggregate_stream_wise(calc).items():
            t = cats["Total"]
            if t.get("appeared", 0):
                streams[name] = {"appeared": t["appeared"], "passed": t["passed"], "comp": t["comp"], "fail": t["fail"],
                                 "pass_pct": t["pass_percentage"], "pi": t["mean_pi"]}
        stream_bgt = {name: RF.block_figures(blk) for name, blk in RF.stream_blocks(calc).items()}

    toppers = get_overall_toppers(calc, limit=10)
    main5 = toppers.get("main_5", [])
    best5 = toppers.get("best_5", [])

    n90 = len(get_90plus_main_students(calc, class_level))
    n95 = count_high_achievers(calc, class_level, 475)
    n90b = len(get_90plus_best5_students(calc, class_level))
    n95b = count_high_achievers_best5(calc, 475)

    graded = sum(kv["grade_distribution"].get(k, 0) for k in GRADE_KEYS)
    top10 = []
    if include_names:
        rows = sorted(main5, key=lambda x: -(x.get("total_marks") or 0))
        top10 = RF.competition_rank([{"name": t.get("name") or "", "roll_no": t.get("roll_no") or "",
                                     "gender": t.get("gender") or "", "total": t.get("total_marks") or 0,
                                     "pct": round(t.get("percentage") or 0.0, 2)} for t in rows], "total")
    summary = {
        "exam_year": str(meta.get("exam_year", "")),
        "academic_year": meta.get("academic_year", ""),
        "format_version": meta.get("format_version", ""),
        "registered": total.get("registered", s["total_students"]),
        "absent": s["total_absent"], "appeared": appeared,
        "passed": s["total_passed"], "comp": s["total_comp"], "er": s["total_essential_repeat"],
        "pass_pct": bgt["T"]["pass_pct"],                     # Pass / Appeared
        "pass_incl_comp_pct": s["pass_percentage"],          # (Pass + Comp) / Appeared — as on KV Summary
        "clear_pass_pct": bgt["T"]["pass_pct"],
        "comp_rate": _pct(s["total_comp"], appeared),
        "er_rate": _pct(s["total_essential_repeat"], appeared),
        "pi": bgt["T"]["pi"], "highest_pi": s["highest_pi"],
        "avg_pct": total.get("avg_pct", 0.0),
        "n90": n90, "p90": _pct(n90, appeared), "n95": n95, "p95": _pct(n95, appeared),
        "n90_best5": n90b, "n95_best5": n95b,
        "all_a1": len(get_all_a1_students(calc, class_level)),
        "top_pct_main5": round(main5[0]["percentage"], 2) if main5 else 0.0,
        "top_pct_best5": round(best5[0]["percentage"], 2) if best5 else 0.0,
        "top10_avg_main5": round(sum(t["percentage"] for t in main5) / len(main5), 2) if main5 else 0.0,
        "topper_name": (main5[0].get("name") or "") if (main5 and include_names) else "",
        "grades": {k: kv["grade_distribution"].get(k, 0) for k in GRADE_KEYS},
        "grade_share": {k: _pct(kv["grade_distribution"].get(k, 0), graded) for k in GRADE_KEYS},
        "buckets": {k: total.get("buckets", {}).get(k, 0) for k in BUCKET_KEYS},
        "gender": {
            cat: {"appeared": bgt[key]["appeared"], "passed": bgt[key]["passed"], "comp": bgt[key]["comp"],
                  "fail": bgt[key]["fail"], "pass_pct": bgt[key]["pass_pct"], "pi": bgt[key]["pi"],
                  "avg_pct": g.get(cat, {}).get("avg_pct", 0.0)}
            for cat, key in (("M", "B"), ("F", "G")) if bgt[key]["registered"]
        },
        "bgt": bgt,
        "subjects": subjects,
        "subject_stats": subject_stats,
        "subject_toppers": sub_top,
        "streams": streams,
        "stream_bgt": stream_bgt,
        "toppers": top10,
        "failure_concentration": failure_concentration(calc),
        "subject_failures_total": sum(v["fail"] for v in subjects.values()),
    }
    return summary


def _delta(a, b):
    if a is None or b is None:
        return None
    return round(b - a, 2)


def _trend(values):
    """Direction over consecutive years for values (None = missing)."""
    pts = [v for v in values if v is not None]
    if len(pts) < 2:
        return "n/a"
    diffs = [pts[i + 1] - pts[i] for i in range(len(pts) - 1)]
    if all(d > 0 for d in diffs):
        return "rising"
    if all(d < 0 for d in diffs):
        return "falling"
    if all(abs(d) < 0.005 for d in diffs):
        return "flat"
    return "mixed"


OVERVIEW_METRICS = [
    ("registered", "Registered", "count", False),
    ("appeared", "Appeared", "count", False),
    ("passed", "Passed", "count", True),
    ("comp", "Compartment", "count", False),
    ("er", "Essential Repeat (E.R.)", "count", False),
    ("pass_pct", "Pass % (Pass ÷ Appeared)", "pct", True),
    ("pass_incl_comp_pct", "Pass % incl. Comp", "pct", True),
    ("er_rate", "E.R. rate %", "pct", False),
    ("pi", "Performance Index (PI)", "num", True),
    ("avg_pct", "Average %", "pct", True),
    ("n90", "Students ≥ 90% (Main 5)", "count", True),
    ("p90", "Share ≥ 90% (of appeared)", "pct", True),
    ("n95", "Students ≥ 95% (Main 5)", "count", True),
    ("p95", "Share ≥ 95% (of appeared)", "pct", True),
    ("n90_best5", "Students ≥ 90% (Best 5)", "count", True),
    ("all_a1", "All-A1 students", "count", True),
    ("top_pct_main5", "Highest % (Main 5)", "pct", True),
    ("top10_avg_main5", "Average % of top 10", "pct", True),
]
# Metrics where a decrease is the desirable direction
LOWER_IS_BETTER = {"comp", "er", "er_rate"}


def _year_subjects(y, group, fmap):
    """Subject entries of one year, optionally merged into subject families."""
    if not group:
        return y["subjects"]
    merged = {}
    for code, blk in y["subject_stats"].items():
        key, name = fmap.get(code, (code, blk["subject"]))
        m = merged.setdefault(key, {"name": name, "codes": [], "B": RF.empty_subject_stats(),
                                    "G": RF.empty_subject_stats(), "T": RF.empty_subject_stats(), "top": None})
        m["codes"].append(code)
        for k in RF.GENDERS:
            m[k] = RF.merge_subject_stats(m[k], blk.get(k))
        t = y.get("subject_toppers", {}).get(code)
        if t and (m["top"] is None or t["marks"] > m["top"]["marks"]):
            m["top"] = {"marks": t["marks"], "names": list(t["names"])}
        elif t and t["marks"] == m["top"]["marks"]:
            m["top"]["names"] += t["names"]
    return {k: dict(_subject_entry(m, m["name"], m["codes"], m["top"]), code=k if not k.startswith("F:") else "+".join(sorted(m["codes"])))
            for k, m in merged.items()}


def compare_years(summaries, group_subjects=False, class_level=None):
    """
    summaries: list of summarize_year() outputs (any order). Returns the
    comparison structure rendered by templates/local/kv_history.html.
    group_subjects: follow subjects whose code changed (e.g. English 184 → 101) as one line.
    """
    years = sorted(summaries, key=lambda s: int(s["exam_year"]))
    labels = [y["exam_year"] for y in years]
    first, prev, last = years[0], (years[-2] if len(years) > 1 else years[0]), years[-1]
    fmap = family_map(class_level) if group_subjects else {}

    overview = []
    for key, label, kind, higher_better in OVERVIEW_METRICS:
        vals = [y.get(key) for y in years]
        d_prev = _delta(prev.get(key), last.get(key))
        d_first = _delta(first.get(key), last.get(key))
        good = None
        if d_prev not in (None, 0) and key not in ("registered", "appeared"):
            good = (d_prev > 0) != (key in LOWER_IS_BETTER)
        overview.append({"key": key, "label": label, "kind": kind, "values": vals, "d_prev": d_prev,
                         "d_first": d_first, "trend": _trend(vals), "good": good})

    yoy = []
    for i in range(1, len(years)):
        a, b = years[i - 1], years[i]
        yoy.append({"from": a["exam_year"], "to": b["exam_year"], "d_pi": _delta(a["pi"], b["pi"]),
                    "d_pass": _delta(a["pass_pct"], b["pass_pct"]), "d_er": b["er"] - a["er"],
                    "d_comp": b["comp"] - a["comp"], "d_n90": b["n90"] - a["n90"],
                    "d_appeared": b["appeared"] - a["appeared"]})

    # Subject matrix (union of subjects; missing years shown as not offered)
    per_year_subjects = [_year_subjects(y, group_subjects, fmap) for y in years]
    keys = sorted({c for ys in per_year_subjects for c in ys},
                  key=lambda c: (-sum(1 for ys in per_year_subjects if c in ys),
                                 -max((ys[c]["appeared"] for ys in per_year_subjects if c in ys), default=0), c))
    subjects = []
    for idx, c in enumerate(keys):
        per = [ys.get(c) for ys in per_year_subjects]
        name = next(p["name"] for p in per if p)
        pis = [p["pi"] if p else None for p in per]
        fails = [p["fail_rate"] if p else None for p in per]
        pl, pp = per[-1], (per[-2] if len(per) > 1 else None)
        d_pi = _delta(pp["pi"], pl["pi"]) if (pl and pp) else None
        status = "n/a"
        if d_pi is not None:
            status = "improved" if d_pi >= SUBJECT_CHANGE_POINTS else "declined" if d_pi <= -SUBJECT_CHANGE_POINTS else "stable"
        trend = _trend(pis)
        consistent = None
        if sum(1 for v in pis if v is not None) >= 3:
            consistent = "consistent improvement" if trend == "rising" else "consistent decline" if trend == "falling" else None
        codes_by_year = [p["codes"] if p else [] for p in per]
        all_codes = sorted({x for cs in codes_by_year for x in cs})
        code_label = c if not c.startswith("F:") else " / ".join(all_codes)
        subjects.append({
            "key": c, "slug": f"s{idx}", "code": code_label, "name": name, "per_year": per, "pi": pis, "fail_rate": fails,
            "d_pi": d_pi, "d_pass": _delta(pp["pass_pct"], pl["pass_pct"]) if (pl and pp) else None,
            "d_fail_rate": _delta(pp["fail_rate"], pl["fail_rate"]) if (pl and pp) else None,
            "status": status, "trend": trend, "consistent": consistent,
            "years_offered": sum(1 for p in per if p), "fail_trend": _trend(fails),
            "grouped": c.startswith("F:"), "codes_by_year": codes_by_year,
            "code_changed": len({tuple(cs) for cs in codes_by_year if cs}) > 1,
        })

    streams = sorted({s for y in years for s in y.get("streams", {})})
    stream_rows = [{"name": s, "per_year": [y.get("streams", {}).get(s) for y in years]} for s in streams]
    stream_bgt = []
    for name in RF.STREAMS:
        per = [y.get("stream_bgt", {}).get(name) for y in years]
        if any(p and p["T"]["registered"] for p in per):
            stream_bgt.append({"name": name, "per_year": per})

    # Subject-wise result of each year (Boys / Girls / Total)
    subject_years = []
    for y, ys in zip(years, per_year_subjects):
        rows = sorted(ys.values(), key=lambda e: (-e["appeared"], e["code"]))
        subject_years.append({"exam_year": y["exam_year"], "rows": rows})

    # Codes that changed between years (shown so the user can decide to group them)
    code_sets = [set(y["subjects"]) for y in years]
    appeared_codes = sorted(set().union(*code_sets) - set.intersection(*code_sets)) if code_sets else []
    fam = family_map(class_level)
    suggest_group = (not group_subjects) and any(c in fam for c in appeared_codes)

    observations, focus = _insights(years, subjects)
    formats = sorted({y.get("format_version") or "" for y in years})
    return {
        "labels": labels, "years": years, "overview": overview, "yoy": yoy, "subjects": subjects,
        "streams": stream_rows, "stream_bgt": stream_bgt, "subject_years": subject_years,
        "observations": observations, "focus": focus, "grouped": bool(group_subjects),
        "suggest_group": suggest_group, "changed_codes": appeared_codes,
        "families": [{"name": n, "codes": cs} for _, n, cs in SUBJECT_FAMILIES.get(class_level or "", [])],
        "mixed_grading": len([f for f in formats if f]) > 1,
        "grade_keys": GRADE_KEYS, "bucket_keys": BUCKET_KEYS, "bands": RF.BANDS, "band_labels": RF.BAND_LABELS,
        "thresholds": {"change": SUBJECT_CHANGE_POINTS, "gap": FOCUS_GAP_POINTS, "fail": FOCUS_FAIL_RATE,
                       "min_n": MIN_SUBJECT_APPEARED},
    }


def _fmt(v):
    return f"{v:.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


def _signed(v):
    return ("+" if v > 0 else "") + _fmt(v)


def _insights(years, subjects):
    """Data observations (facts) and suggested focus areas (rule-based interpretation)."""
    obs, focus = [], []
    first, last = years[0], years[-1]
    prev = years[-2] if len(years) > 1 else first
    span = f"{prev['exam_year']} → {last['exam_year']}"

    obs.append(f"PI moved from {_fmt(prev['pi'])} to {_fmt(last['pi'])} ({_signed(round(last['pi'] - prev['pi'], 2))} points, {span}).")
    obs.append(f"Pass % (passed ÷ appeared) moved from {_fmt(prev['pass_pct'])}% to {_fmt(last['pass_pct'])}% ({span}).")
    if len(years) >= 3:
        best = max(years, key=lambda y: y["pi"])
        worst = min(years, key=lambda y: y["pi"])
        obs.append(f"Across {len(years)} years the highest PI was {_fmt(best['pi'])} ({best['exam_year']}) and the lowest "
                   f"{_fmt(worst['pi'])} ({worst['exam_year']}).")
    obs.append(f"Students scoring 90% or more (Main 5): {prev['n90']} ({_fmt(prev['p90'])}% of appeared) in {prev['exam_year']} "
               f"and {last['n90']} ({_fmt(last['p90'])}%) in {last['exam_year']}.")
    if last["comp"] + last["er"] or prev["comp"] + prev["er"]:
        obs.append(f"Compartment / Essential Repeat: {prev['comp']} / {prev['er']} in {prev['exam_year']}, "
                   f"{last['comp']} / {last['er']} in {last['exam_year']}.")
    gm, gf = last["gender"].get("M"), last["gender"].get("F")
    if gm and gf and gm["appeared"] and gf["appeared"]:
        diff = round(gf["pi"] - gm["pi"], 2)
        obs.append(f"In {last['exam_year']} girls' PI was {_fmt(gf['pi'])} and boys' PI {_fmt(gm['pi'])} "
                   f"(difference {_signed(diff)}).")

    comparable = [s for s in subjects if s["d_pi"] is not None and s["per_year"][-1]
                  and s["per_year"][-1]["appeared"] >= MIN_SUBJECT_APPEARED]
    up = sorted([s for s in comparable if s["d_pi"] > 0], key=lambda s: -s["d_pi"])[:3]
    down = sorted([s for s in comparable if s["d_pi"] < 0], key=lambda s: s["d_pi"])[:3]
    if up:
        obs.append("Largest subject PI improvements (" + span + "): " +
                   ", ".join(f"{s['name']} ({_signed(s['d_pi'])})" for s in up) + ".")
    if down:
        obs.append("Largest subject PI declines (" + span + "): " +
                   ", ".join(f"{s['name']} ({_signed(s['d_pi'])})" for s in down) + ".")
    rising_fail = [s for s in comparable if s["d_fail_rate"] and s["d_fail_rate"] > 0 and s["per_year"][-1]["fail"] > 0]
    if rising_fail:
        obs.append("Subject failure rate increased in: " + ", ".join(
            f"{s['name']} ({_fmt(s['per_year'][-2]['fail_rate'])}% → {_fmt(s['per_year'][-1]['fail_rate'])}%)"
            for s in sorted(rising_fail, key=lambda s: -s["d_fail_rate"])[:4]) + ".")

    # ---- suggested focus areas (interpretation; each states its rule) ----
    for s in subjects:
        cur = s["per_year"][-1]
        if not cur or cur["appeared"] < MIN_SUBJECT_APPEARED:
            continue
        reasons = []
        if cur["pi"] <= last["pi"] - FOCUS_GAP_POINTS and s["d_pi"] is not None and s["d_pi"] < 0:
            reasons.append(f"PI {_fmt(cur['pi'])} is {_fmt(round(last['pi'] - cur['pi'], 2))} points below the KV PI and fell "
                           f"{_fmt(abs(s['d_pi']))} points since {prev['exam_year']}")
        if cur["fail_rate"] >= FOCUS_FAIL_RATE:
            reasons.append(f"failure rate {_fmt(cur['fail_rate'])}% ({cur['fail']} of {cur['appeared']}) in {last['exam_year']}")
        if s["consistent"] == "consistent decline":
            reasons.append(f"PI declined in every consecutive year compared ({s['years_offered']} years)")
        if reasons:
            focus.append({"subject": s["name"], "code": s["code"], "reasons": reasons, "weight": len(reasons)})
    focus.sort(key=lambda f: -f["weight"])
    if last["er"] > prev["er"] and len(years) > 1:
        focus.append({"subject": "Overall result", "code": "", "weight": 0,
                      "reasons": [f"Essential Repeat cases rose from {prev['er']} to {last['er']}"]})
    return obs, focus
