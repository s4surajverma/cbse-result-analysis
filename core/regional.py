"""
Regional analysis for a Regional Office — ONE academic year and ONE class.

Runs on the RO user's device from institutional aggregate profiles
(core/institutional.py). The analytical entity is the Kendriya Vidyalaya;
no student-level data exists at this layer.

Aggregation rules (definitions in core/result_figures.py)
---------------------------------------------------------
* Student-weighted regional figures pool the underlying counts of all KVs
  (as if the region were one large school):
    PI          = Σ N×W / (Σ main-5 grades × 8) × 100
    Pass %      = Σ passed / Σ appeared            (compartment not counted)
    Subject PI  = Σ grade points / (Σ graded entries × 8) × 100
* "Average of KVs" is the simple mean of KV values (each KV counts once).
* Rankings use PI (descending) with standard competition ranking on PI
  rounded to two decimals: equal PI → equal rank, next rank skips (1, 2, 2, 4).
"""
import math
import statistics

from core import result_figures as RF
from core.kv_names import add_short_names

MIN_PROFILE_VERSION = 2

# ---- documented thresholds -------------------------------------------------
PI_GAP = 5.0                 # KV PI this far below regional PI → flag
PASS_GAP = 2.0               # pass % points below regional → flag
NOT_CLEARED_GAP = 2.0        # (comp + E.R.) rate points above regional → flag
HIGH_ACH_GAP = 5.0           # share ≥90% points below regional → flag
SUBJECT_WEAK_GAP = 10.0      # subject PI this far below the subject benchmark → weak subject
SUBJECT_DETAIL_GAP = 5.0     # strength / weakness band in KV detail
SUBJECT_FAIL_FLAG = 15.0     # any subject failure rate ≥ this (with ≥3 failures) → subject flag
CONCENTRATED_FAIL_RATE = 10.0
MIN_SUBJECT_N = 5            # minimum candidates for subject comparisons
MIN_REGION_SUBJECT_N = 20    # minimum regional candidates for regional subject statements
SMALL_COHORT = 15            # KVs with fewer appeared candidates are marked "small cohort"
MIN_KVS_FOR_STATS = 5        # minimum KVs for outliers / correlation
STRONG_SUBJECT_GAP = 5.0     # regional subject PI vs all-subject average

WEIGHTS = {"pi": 0.30, "pass_pct": 0.20, "not_cleared_rate": 0.20, "p90": 0.10, "weak_share": 0.20}

GRADE_KEYS = ["A1", "A2", "B1", "B2", "C1", "C2", "D1", "D2", "E"]
BUCKET_KEYS = list(RF.BANDS)       # marks bands of PASSED candidates

PI_BANDS = [(80, None, "80 and above"), (70, 80, "70 – 79.99"), (60, 70, "60 – 69.99"),
            (50, 60, "50 – 59.99"), (None, 50, "Below 50")]
PASS_BANDS = [(100, None, "100%"), (95, 100, "95 – 99.99%"), (90, 95, "90 – 94.99%"),
              (80, 90, "80 – 89.99%"), (None, 80, "Below 80%")]
NOT_CLEARED_BANDS = [("zero", None, "0% (all cleared)"), (0, 2, "Up to 2%"), (2, 5, "2 – 4.99%"),
                     (5, 10, "5 – 9.99%"), (10, None, "10% and above")]
HIGH_ACH_BANDS = [(20, None, "20% and above"), (10, 20, "10 – 19.99%"), (5, 10, "5 – 9.99%"),
                  (0, 5, "Above 0, below 5%"), ("zero", None, "None")]

CLUSTERS = ("Higher PI, higher pass %", "Higher PI, lower pass %", "Lower PI, higher pass %", "Lower PI, lower pass %")

PRIORITY_ORDER = {"High": 0, "Moderate": 1, "Monitor": 2, "No flag": 3}


METHOD = [
    ("Regional figures (student-weighted)", "calculated from the pooled counts of all KVs with data, as if the region were one school. "
                                            "PI and pass % have the same meaning as on the KV Summary page."),
    ("Average of KVs", "the simple mean of the KV values; every KV counts once, whatever its size."),
    ("PI", "sum of grade points (A1 = 8 … D2 = 1, E = 0) ÷ (Main 5 grades × 8) × 100."),
    ("Subject PI", "sum of grade points ÷ (graded entries in the subject × 8) × 100, over all KVs offering the subject. "
                   "Subject pass % and failure rate are student-weighted."),
    ("Pass %", "passed ÷ appeared. Pass % incl. Comp also counts compartment. Failure (E.R.) includes UFM cases."),
    ("Students ≥ 90% and ≥ 95%", "Main 5 total of 450 or 475 and more out of 500, the same rule as the 90%+ Achievers page."),
    ("Rank", "by PI, highest first. KVs with equal PI (to two decimals) share a rank and the next rank is skipped."),
    ("Data used", "only the selected academic year and class. Each KV is one entry, and no student records are used on this page."),
]


class RegionAuthorizationError(PermissionError):
    pass


def _pct(n, d):
    return round(n * 100.0 / d, 2) if d else 0.0


def _r(v, nd=2):
    return round(v, nd) if v is not None else None


def _band(value, bands):
    for lo, hi, label in bands:
        if lo == "zero":
            if value == 0:
                return label
            continue
        if (lo is None or value >= lo) and (hi is None or value < hi):
            if lo == 0 and value == 0 and any(b[0] == "zero" for b in bands):
                continue
            return label
    return bands[-1][2]


def describe(values):
    vals = [v for v in values if v is not None]
    n = len(vals)
    if not n:
        return {"n": 0}
    out = {"n": n, "mean": _r(statistics.fmean(vals)), "median": _r(statistics.median(vals)),
           "min": _r(min(vals)), "max": _r(max(vals))}
    out["sd"] = _r(statistics.stdev(vals)) if n > 1 else 0.0
    if n >= 4:
        q1, _, q3 = statistics.quantiles(vals, n=4, method="inclusive")
        out.update({"q1": _r(q1), "q3": _r(q3), "iqr": _r(q3 - q1)})
    out["cv"] = _r(out["sd"] / out["mean"] * 100) if out["mean"] else None
    return out


def pearson(xs, ys):
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 3:
        return None
    mx = statistics.fmean(p[0] for p in pairs)
    my = statistics.fmean(p[1] for p in pairs)
    sxx = sum((p[0] - mx) ** 2 for p in pairs)
    syy = sum((p[1] - my) ** 2 for p in pairs)
    if sxx == 0 or syy == 0:
        return None
    return _r(sum((p[0] - mx) * (p[1] - my) for p in pairs) / math.sqrt(sxx * syy), 3)


def percentile_rank(value, values, higher_is_better=True):
    """0–100; average rank for ties. Single KV → 100."""
    vals = [v for v in values if v is not None]
    n = len(vals)
    if n <= 1:
        return 100.0
    sign = 1 if higher_is_better else -1
    v = sign * value
    less = sum(1 for x in vals if sign * x < v)
    equal = sum(1 for x in vals if sign * x == v)
    return round(100.0 * (less + 0.5 * (equal - 1)) / (n - 1), 1)


def competition_ranks(rows, key="pi"):
    """Standard competition ranking on value rounded to 2 dp (descending)."""
    ordered = sorted(rows, key=lambda r: (-round(r[key], 2), r["name"]))
    prev, rank = None, 0
    for i, r in enumerate(ordered, start=1):
        v = round(r[key], 2)
        if v != prev:
            rank, prev = i, v
        r["rank"] = rank
    return ordered


# ---------------------------------------------------------------------------
# Main analysis
# ---------------------------------------------------------------------------

def select_datasets(institutions, datasets, class_level, exam_year):
    """
    The datasets that may enter a regional figure for one class and year:
    authorised KV, matching year and class, one per KV, current profile
    format, at least one appeared candidate. Returns (included, excluded).
    """
    inst_by_id = {int(i["id"]): i for i in institutions}
    included, excluded, seen = [], [], set()
    for d in datasets:
        kid = int(d["kv"]["id"])
        label = d["kv"].get("name") or d.get("school_name") or f"KV #{kid}"
        if kid not in inst_by_id:
            excluded.append({"name": label, "reason": "This KV is not mapped to your Regional Office (mapping may have changed)."})
            continue
        if d.get("class_level") != class_level or str(d.get("exam_year")) != str(exam_year):
            excluded.append({"name": label, "reason": "Dataset belongs to a different academic year or class."})
            continue
        if kid in seen:
            excluded.append({"name": label, "reason": "Duplicate dataset for the same KV."})
            continue
        prof = d.get("profile") or {}
        if int(prof.get("profile_version") or 0) < MIN_PROFILE_VERSION or "overall" not in prof:
            excluded.append({"name": label, "reason": "Saved by an earlier version of the analyser — upload this KV's "
                                                      "result file again on the Regional Data page to include it."})
            continue
        if not prof.get("totals") or not prof["totals"].get("appeared"):
            excluded.append({"name": label, "reason": "No appeared candidates in this dataset."})
            continue
        if _misread(prof):
            excluded.append({"name": label, "reason": "Read incorrectly by an earlier version of the analyser (no grades were "
                                                      "recognised). Add this school's result file again on the Regional Data page."})
            continue
        seen.add(kid)
        included.append(d)
    # A school stored both as a whole and shift-wise (S1 / S2) would be counted twice: keep the shift-wise units.
    split_codes = {_school_code(d) for d in included if int(d["kv"].get("shift") or 0) > 0}
    if split_codes:
        whole = [d for d in included if int(d["kv"].get("shift") or 0) == 0 and _school_code(d) in split_codes]
        for d in whole:
            included.remove(d)
            excluded.append({"name": d["kv"].get("name") or d.get("school_name") or "",
                             "reason": "Replaced by the shift-wise (S1 / S2) datasets of the same school."})
    return included, excluded


def _misread(prof):
    """Signature of a misread file: candidates passed, yet every main-subject grade is E."""
    g = ((prof.get("overall") or {}).get("T") or {}).get("grades") or {}
    tot = sum(g.values())
    return bool(tot and g.get("E", 0) == tot and (prof.get("totals") or {}).get("passed", 0) > 0)


def _school_code(d):
    return str(d["kv"].get("school_code") or d.get("school_code") or "")


def analyze(institutions, datasets, class_level, exam_year):
    """
    institutions: the RO's authorised KV list [{id, kv_code, name, ...}]
    datasets: stored records [{kv: {id,..}, profile, school_code, school_name, ...}]
    """
    inst_by_id = {int(i["id"]): i for i in institutions}
    included, excluded = select_datasets(institutions, datasets, class_level, exam_year)

    # ---- totals -------------------------------------------------------------
    T = {k: 0 for k in ("ufm", "n90_best5", "n95_best5", "all_a1", "a1_main")}
    fconc = {"1": 0, "2": 0, "3+": 0}
    sub = {}
    streams = {}
    region_block = RF.merge_blocks([d["profile"]["overall"] for d in included])
    stream_blocks = {}

    kv_rows = []
    for d in included:
        p = d["profile"]
        t = p["totals"]
        inst = inst_by_id[int(d["kv"]["id"])]
        for k in T:
            T[k] += t.get(k, 0) or 0
        for k in fconc:
            fconc[k] += p.get("failure_concentration", {}).get(k, 0)
        for code, s in p.get("subjects", {}).items():
            a = sub.setdefault(code, {"code": code, "subject": s.get("subject") or f"Subject {code}", "kvs": 0,
                                      "appeared": 0, "passed": 0, "fail": 0, "absent": 0, "nxw": 0.0, "pi_count": 0,
                                      "marks_sum": 0, "a1": 0, "n90": 0, "grades": {g: 0 for g in GRADE_KEYS}})
            a["kvs"] += 1
            for k in ("appeared", "passed", "fail", "absent", "nxw", "pi_count", "marks_sum"):
                a[k] += s.get(k, 0) or 0
            a["a1"] += s.get("grades", {}).get("A1", 0)
            a["n90"] += s.get("n90", 0)
            for g in GRADE_KEYS:
                a["grades"][g] += s.get("grades", {}).get(g, 0)
        for name, blk in p.get("streams", {}).items():
            if blk.get("T", {}).get("appeared"):
                streams[name] = streams.get(name, 0) + 1
                stream_blocks[name] = RF.merge_blocks([stream_blocks.get(name), blk])
        kv_rows.append({
            "kv_id": int(inst["id"]), "kv_code": inst.get("kv_code", ""), "name": inst.get("name", ""),
            "school_code": d.get("school_code", ""), "file_name": d.get("file_name", ""),
            "pi": t["pi"], "pass_pct": t["pass_pct"], "clear_pass_pct": t["clear_pass_pct"],
            "pass_incl_comp_pct": t.get("pass_incl_comp_pct", 0.0),
            "registered": t["registered"], "absent": t["absent"], "appeared": t["appeared"], "passed": t["passed"],
            "comp": t["comp"], "er": t["er"], "comp_rate": t["comp_rate"], "er_rate": t["er_rate"],
            "not_cleared": t["comp"] + t["er"], "not_cleared_rate": t["not_cleared_rate"],
            "n90": t["n90"], "p90": t["p90"], "n95": t["n95"], "p95": t["p95"], "avg_pct": t["avg_pct"],
            "all_a1": t["all_a1"], "top_pct": t.get("top_pct_main5", 0.0),
            "small_cohort": t["appeared"] < SMALL_COHORT,
        })
    add_short_names(kv_rows)

    region_fig = RF.block_figures(region_block)
    R = region_fig["T"]
    app = R["appeared"]
    region = {
        "registered": R["registered"], "absent": R["absent"], "appeared": app, "passed": R["passed"],
        "comp": R["comp"], "er": R["fail"], "not_cleared": R["comp"] + R["fail"],
        "pi": R["pi"], "pass_pct": R["pass_pct"], "clear_pass_pct": R["pass_pct"],
        "pass_incl_comp_pct": R["pass_incl_comp_pct"],
        "comp_rate": R["comp_rate"], "er_rate": R["fail_rate"], "not_cleared_rate": R["not_cleared_rate"],
        "avg_pct": R["avg_pct"], "n90": R["n90"], "p90": R["p90"], "n95": R["n95"], "p95": R["p95"],
        "n90_best5": T["n90_best5"], "n95_best5": T["n95_best5"], "all_a1": T["all_a1"],
        "entries": R["entries"], "nxw": R["nxw"],
    }
    mean_of = lambda key: _r(statistics.fmean([r[key] for r in kv_rows])) if kv_rows else 0.0  # noqa: E731
    kv_mean = {k: mean_of(k) for k in ("pi", "pass_pct", "clear_pass_pct", "pass_incl_comp_pct", "not_cleared_rate", "er_rate",
                                       "comp_rate", "p90", "p95", "avg_pct", "appeared")}
    kv_median_pi = _r(statistics.median([r["pi"] for r in kv_rows])) if kv_rows else 0.0

    grades = dict(R["grades"])
    graded = sum(grades.values())
    grade_share = {k: _pct(v, graded) for k, v in grades.items()}
    buckets = dict(R["bands"])
    bucket_total = sum(buckets.values())
    bucket_share = {k: _pct(v, bucket_total) for k, v in buckets.items()}
    gender_out = {c: {"appeared": region_fig[k]["appeared"], "passed": region_fig[k]["passed"], "comp": region_fig[k]["comp"],
                      "fail": region_fig[k]["fail"], "pass_pct": region_fig[k]["pass_pct"], "pi": region_fig[k]["pi"]}
                  for c, k in (("M", "B"), ("F", "G"))}
    streams = {name: dict(RF.figures(stream_blocks[name]["T"]), name=name, kvs=n) for name, n in streams.items()}

    # ---- subject benchmarks ---------------------------------------------------
    all_nxw = sum(a["nxw"] for a in sub.values())
    all_pic = sum(a["pi_count"] for a in sub.values())
    all_app = sum(a["appeared"] for a in sub.values())
    all_fail = sum(a["fail"] for a in sub.values())
    subject_avg_pi = _r(all_nxw / (all_pic * 8) * 100) if all_pic else 0.0
    subject_avg_fail = _pct(all_fail, all_app)
    for a in sub.values():
        a["pi"] = _r(a["nxw"] / (a["pi_count"] * 8) * 100) if a["pi_count"] else 0.0
        a["pass_pct"] = _pct(a["passed"], a["appeared"])
        a["fail_rate"] = _pct(a["fail"], a["appeared"])
        a["avg_marks"] = _r(a["marks_sum"] / a["appeared"]) if a["appeared"] else 0.0
        a["a1_share"] = _pct(a["a1"], sum(a["grades"].values()))

    # per-KV subject comparison against subject benchmarks
    kv_subjects = {}
    for d in included:
        kid = int(d["kv"]["id"])
        rows = []
        for code, s in d["profile"].get("subjects", {}).items():
            b = sub[code]
            rows.append({
                "code": code, "subject": b["subject"], "appeared": s["appeared"], "passed": s["passed"], "fail": s["fail"],
                "pi": s["pi"], "pass_pct": s["pass_pct"], "fail_rate": s["fail_rate"], "avg_marks": s["avg_marks"],
                "a1": s.get("grades", {}).get("A1", 0), "nxw": s["nxw"], "pi_count": s["pi_count"],
                "bench_pi": b["pi"], "bench_pass": b["pass_pct"], "bench_fail_rate": b["fail_rate"],
                "d_pi": _r(s["pi"] - b["pi"]), "d_pass": _r(s["pass_pct"] - b["pass_pct"]),
                "d_fail_rate": _r(s["fail_rate"] - b["fail_rate"]), "reliable": s["appeared"] >= MIN_SUBJECT_N,
            })
        kv_subjects[kid] = rows

    # subject-level KV rankings
    for code, a in sub.items():
        entries = []
        for r in kv_rows:
            s = next((x for x in kv_subjects[r["kv_id"]] if x["code"] == code), None)
            if s:
                entries.append({"kv_id": r["kv_id"], "name": r["name"], "short": r["short"], "kv_code": r["kv_code"], "appeared": s["appeared"],
                                "pi": s["pi"], "pass_pct": s["pass_pct"], "fail": s["fail"], "fail_rate": s["fail_rate"],
                                "reliable": s["reliable"]})
        ranked = competition_ranks([e for e in entries if e["reliable"]])
        for e in entries:
            if not e["reliable"]:
                e["rank"] = None
        a["kv_entries"] = ranked + sorted([e for e in entries if not e["reliable"]], key=lambda e: -e["pi"])
        rel_pis = [e["pi"] for e in ranked]
        a["kv_stats"] = describe(rel_pis)
        a["above"] = sum(1 for e in ranked if e["pi"] >= a["pi"] + SUBJECT_DETAIL_GAP)
        a["below"] = sum(1 for e in ranked if e["pi"] <= a["pi"] - SUBJECT_DETAIL_GAP)
        a["reliable_kvs"] = len(ranked)
        strong = a["appeared"] >= MIN_REGION_SUBJECT_N and a["pi"] >= subject_avg_pi + STRONG_SUBJECT_GAP and a["fail_rate"] <= subject_avg_fail
        attention = a["appeared"] >= MIN_REGION_SUBJECT_N and (
            a["pi"] <= subject_avg_pi - STRONG_SUBJECT_GAP or a["fail_rate"] >= max(2 * subject_avg_fail, 3.0))
        a["status"] = "strong" if strong else "attention" if attention else "typical"

    # ---- per-KV flags, priorities, composite ----------------------------------
    for r in kv_rows:
        subs = kv_subjects[r["kv_id"]]
        reliable = [s for s in subs if s["reliable"]]
        weak = [s for s in reliable if s["d_pi"] <= -SUBJECT_WEAK_GAP]
        high_fail = [s for s in subs if s["fail_rate"] >= SUBJECT_FAIL_FLAG and s["fail"] >= 3]
        r["weak_subjects"] = [s["subject"] for s in sorted(weak, key=lambda s: s["d_pi"])]
        r["strong_subjects"] = [s["subject"] for s in sorted(reliable, key=lambda s: -s["d_pi"]) if s["d_pi"] >= SUBJECT_DETAIL_GAP]
        r["weak_share"] = _pct(len(weak), len(reliable)) if reliable else 0.0
        r["d_pi_region"] = _r(r["pi"] - region["pi"])
        r["d_pi_mean"] = _r(r["pi"] - kv_mean["pi"])
        r["d_pass_region"] = _r(r["pass_pct"] - region["pass_pct"])
        r["d_nc_region"] = _r(r["not_cleared_rate"] - region["not_cleared_rate"])
        r["d_p90_region"] = _r(r["p90"] - region["p90"])
        flags, keys = [], []
        if r["pi"] <= region["pi"] - PI_GAP:
            keys.append("pi")
            flags.append(f"PI {r['pi']:g} is {abs(r['d_pi_region']):g} points below the regional PI ({region['pi']:g})")
        if r["pass_pct"] <= region["pass_pct"] - PASS_GAP:
            keys.append("pass")
            flags.append(f"Pass % {r['pass_pct']:g} is {abs(r['d_pass_region']):g} points below the regional {region['pass_pct']:g}%")
        if r["not_cleared_rate"] >= region["not_cleared_rate"] + NOT_CLEARED_GAP:
            keys.append("nc")
            flags.append(f"Compartment + E.R. rate {r['not_cleared_rate']:g}% vs regional {region['not_cleared_rate']:g}%")
        if r["p90"] <= region["p90"] - HIGH_ACH_GAP:
            keys.append("p90")
            flags.append(f"Share of students ≥ 90% is {r['p90']:g}% vs regional {region['p90']:g}%")
        if len(weak) >= 2 or high_fail:
            parts = []
            if len(weak) >= 2:
                parts.append(f"{len(weak)} subjects ≥ {SUBJECT_WEAK_GAP:g} PI points below their regional benchmark ({', '.join(r['weak_subjects'][:4])})")
            if high_fail:
                parts.append("High failure rate in " + ", ".join(f"{s['subject']} ({s['fail_rate']:g}%)" for s in high_fail[:3]))
            flags.append("; ".join(parts))
            keys.append("subj")
        r["flags"], r["flag_keys"] = flags, keys
        failing = {s["code"]: f"{s['subject']} ({_fmt(s['fail_rate'])}% failed)" for s in high_fail}
        r["weak_list"] = [failing.pop(s["code"], s["subject"]) for s in sorted(weak, key=lambda s: s["d_pi"])] + list(failing.values())
        n = len(flags)
        r["priority"] = "High" if n >= 3 else "Moderate" if n == 2 else "Monitor" if n == 1 else "No flag"
        r["pi_band"] = _band(r["pi"], PI_BANDS)
        r["pass_band"] = _band(r["pass_pct"], PASS_BANDS)
        r["nc_band"] = _band(r["not_cleared_rate"], NOT_CLEARED_BANDS)
        r["ha_band"] = _band(r["p90"], HIGH_ACH_BANDS)
        r["cluster"] = ("Higher PI, higher pass %" if r["pi"] >= region["pi"] and r["pass_pct"] >= region["pass_pct"] else
                        "Higher PI, lower pass %" if r["pi"] >= region["pi"] else
                        "Lower PI, higher pass %" if r["pass_pct"] >= region["pass_pct"] else
                        "Lower PI, lower pass %")

    for key, hib in (("pi", True), ("pass_pct", True), ("not_cleared_rate", False), ("p90", True), ("weak_share", False)):
        vals = [r[key] for r in kv_rows]
        for r in kv_rows:
            r.setdefault("percentiles", {})[key] = percentile_rank(r[key], vals, hib)
    for r in kv_rows:
        r["composite"] = round(sum(WEIGHTS[k] * r["percentiles"][k] for k in WEIGHTS), 1)

    rankings = competition_ranks(kv_rows)
    for r in rankings:
        r["position_pct"] = r["percentiles"]["pi"]

    # ---- distribution ---------------------------------------------------------
    def bands(key, spec):
        out = []
        for _, _, label in spec:
            members = [r for r in rankings if _band(r[key], spec) == label]
            out.append({"label": label, "count": len(members), "kvs": [m["name"] for m in members], "rows": members})
        return out

    dist = {
        "pi": describe([r["pi"] for r in rankings]),
        "pass_pct": describe([r["pass_pct"] for r in rankings]),
        "not_cleared_rate": describe([r["not_cleared_rate"] for r in rankings]),
        "p90": describe([r["p90"] for r in rankings]),
        "appeared": describe([r["appeared"] for r in rankings]),
        "pi_bands": bands("pi", PI_BANDS), "pass_bands": bands("pass_pct", PASS_BANDS),
        "nc_bands": bands("not_cleared_rate", NOT_CLEARED_BANDS), "ha_bands": bands("p90", HIGH_ACH_BANDS),
        "clusters": [{"label": c, "kvs": [r["name"] for r in rankings if r["cluster"] == c],
                      "rows": [r for r in rankings if r["cluster"] == c]} for c in CLUSTERS],
        "outliers": _outliers(rankings),
    }

    # ---- high achievement & failures ------------------------------------------
    by_count = sorted(rankings, key=lambda r: -r["n90"])
    top3 = sum(r["n90"] for r in by_count[:3])
    high = {
        "correlation_pi_p90": pearson([r["pi"] for r in rankings], [r["p90"] for r in rankings]) if len(rankings) >= MIN_KVS_FOR_STATS else None,
        "kvs_with_any": sum(1 for r in rankings if r["n90"] > 0),
        "top3_share": _pct(top3, region["n90"]), "top3_appeared_share": _pct(sum(r["appeared"] for r in by_count[:3]), app),
        "top3_names": [r["name"] for r in by_count[:3] if r["n90"] > 0],
        "scatter": [{"x": r["pi"], "y": r["p90"], "label": r["short"], "name": r["name"], "kv_id": r["kv_id"]} for r in rankings],
    }
    concentrated = []
    for r in rankings:
        subs = kv_subjects[r["kv_id"]]
        total_f = sum(s["fail"] for s in subs)
        for s in subs:
            share = _pct(s["fail"], total_f)
            by_rate = s["fail_rate"] >= CONCENTRATED_FAIL_RATE and s["fail"] >= 3
            by_share = total_f >= 4 and share >= 50
            if by_rate or by_share:
                concentrated.append({"kv_id": r["kv_id"], "name": r["name"], "short": r["short"], "subject": s["subject"], "fail": s["fail"],
                                     "appeared": s["appeared"], "fail_rate": s["fail_rate"], "share": share,
                                     "bench_fail_rate": s["bench_fail_rate"],
                                     "reason": "high failure rate" if by_rate else "concentration of the KV's failures"})
    concentrated.sort(key=lambda c: (-c["fail_rate"], -c["fail"]))
    subj_list = sorted(sub.values(), key=lambda a: -a["appeared"])
    failures = {
        "by_rate": sorted(rankings, key=lambda r: (-r["not_cleared_rate"], -r["not_cleared"])),
        "subjects_by_count": sorted([a for a in subj_list if a["fail"]], key=lambda a: -a["fail"]),
        "subjects_by_rate": sorted([a for a in subj_list if a["fail"] and a["appeared"] >= MIN_REGION_SUBJECT_N],
                                   key=lambda a: -a["fail_rate"])[:12],
        "concentrated": concentrated, "concentration": fconc,
        "subject_fail_total": all_fail, "subject_fail_rate": subject_avg_fail,
    }

    covered = {int(d["kv"]["id"]) for d in included}
    missing = sorted([i for i in institutions if int(i["id"]) not in covered], key=lambda i: i.get("name", ""))
    analysis = {
        "class_level": class_level, "exam_year": str(exam_year),
        "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
        "coverage": {"total_kvs": len(institutions), "with_data": len(included), "without_data": len(missing),
                     "pct": _pct(len(included), len(institutions)),
                     "missing": add_short_names([{"id": i["id"], "name": i.get("name", ""), "kv_code": i.get("kv_code", "")} for i in missing])},
        "excluded": excluded, "region": region, "kv_mean": kv_mean, "kv_median_pi": kv_median_pi,
        "grades": grades, "grade_share": grade_share, "buckets": buckets, "bucket_share": bucket_share,
        "gender": gender_out, "streams": sorted(streams.values(), key=lambda s: -s["appeared"]),
        "subjects": subj_list, "subject_avg_pi": subject_avg_pi, "subject_avg_fail": subject_avg_fail,
        "rankings": rankings, "kv_subjects": {str(k): v for k, v in kv_subjects.items()},
        "distribution": dist, "high": high, "failures": failures,
        "priorities": sorted(rankings, key=lambda r: (PRIORITY_ORDER[r["priority"]], r["composite"])),
        "format_versions": sorted({(d["profile"].get("format_version") or "") for d in included} - {""}),
        "thresholds": {"pi_gap": PI_GAP, "pass_gap": PASS_GAP, "nc_gap": NOT_CLEARED_GAP, "ha_gap": HIGH_ACH_GAP,
                       "subject_weak_gap": SUBJECT_WEAK_GAP, "subject_detail_gap": SUBJECT_DETAIL_GAP,
                       "subject_fail_flag": SUBJECT_FAIL_FLAG, "concentrated_fail_rate": CONCENTRATED_FAIL_RATE,
                       "min_subject_n": MIN_SUBJECT_N, "min_region_subject_n": MIN_REGION_SUBJECT_N,
                       "small_cohort": SMALL_COHORT, "strong_subject_gap": STRONG_SUBJECT_GAP,
                       "weights": WEIGHTS},
    }
    analysis["insights"] = _insights(analysis)
    analysis["bucket_labels"] = dict(RF.BAND_LABELS)
    analysis["chart_pi"] = [{"value": r["pi"], "label": r["short"], "name": r["name"], "rank": r["rank"], "kv_id": r["kv_id"]} for r in rankings]
    analysis["method"] = METHOD
    return analysis


def _outliers(rows):
    if len(rows) < MIN_KVS_FOR_STATS:
        return []
    out = []
    for key, label in (("pi", "PI"), ("pass_pct", "Pass %"), ("not_cleared_rate", "Comp + E.R. rate"), ("p90", "Share ≥ 90%")):
        vals = [r[key] for r in rows]
        q1, _, q3 = statistics.quantiles(vals, n=4, method="inclusive")
        iqr = q3 - q1
        if iqr <= 0:
            continue
        lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        for r in rows:
            if r[key] < lo or r[key] > hi:
                out.append({"name": r["name"], "short": r["short"], "kv_id": r["kv_id"], "metric": label, "value": r[key],
                            "direction": "high" if r[key] > hi else "low", "fence": _r(hi if r[key] > hi else lo)})
    return out


def _fmt(v):
    return f"{v:g}" if isinstance(v, (int, float)) else str(v)


def _kvs(n, verb=("has", "have")):
    return f"{n} KV{'' if n == 1 else 's'} {verb[0] if n == 1 else verb[1]}"


def _some(items, n, sep=", "):
    """The first n items, saying how many more there are."""
    items = list(items)
    return sep.join(items[:n]) + (f" and {len(items) - n} more" if len(items) > n else "") + "."


def _insights(a):
    """Observations derived from calculated values. No causal claims."""
    obs, review = [], []
    R, cov = a["region"], a["coverage"]
    ranks = a["rankings"]
    if cov["without_data"]:
        obs.append(f"Regional figures cover {cov['with_data']} of {cov['total_kvs']} KVs ({_fmt(cov['pct'])}% coverage); "
                   f"{_kvs(cov['without_data'])} no {a['class_label']} data for {a['exam_year']}.")
    if not ranks:
        return {"observations": obs, "review": review}
    obs.append(f"Student-weighted regional PI is {_fmt(R['pi'])}; the average of KV PIs is {_fmt(a['kv_mean']['pi'])} "
               f"(median {_fmt(a['kv_median_pi'])}). KV PIs range from {_fmt(a['distribution']['pi']['min'])} to {_fmt(a['distribution']['pi']['max'])}.")
    obs.append(f"Regional pass % is {_fmt(R['pass_pct'])}% across {R['appeared']} appeared candidates; "
               f"{R['comp']} compartment and {R['er']} essential repeat.")
    strong = [s for s in a["subjects"] if s["status"] == "strong"]
    attention = [s for s in a["subjects"] if s["status"] == "attention"]
    if strong:
        obs.append(f"Strong subjects, PI {_fmt(a['thresholds']['strong_subject_gap'])} or more points above the average of {_fmt(a['subject_avg_pi'])}: " +
                   _some((f"{s['subject']} (PI {_fmt(s['pi'])}, {s['kvs']} KV{'' if s['kvs'] == 1 else 's'})" for s in strong), 6))
    if attention:
        review.append("Subjects that need attention across the region, by PI or failure rate: " +
                      _some((f"{s['subject']} (PI {_fmt(s['pi'])}, failure {_fmt(s['fail_rate'])}%)" for s in attention), 6))
    above = [r for r in ranks if r["pi"] >= R["pi"] + PI_GAP and r["pass_pct"] >= R["pass_pct"]]
    if above:
        obs.append(f"{_kvs(len(above), ('is', 'are'))} {_fmt(PI_GAP)} or more PI points above the region, with pass % not below it: " +
                   _some((r["short"] for r in above), 8))
    multi = [r for r in ranks if r["priority"] == "High"]
    if multi:
        review.append(f"{_kvs(len(multi), ('is', 'are'))} well below the region on three or more indicators: " +
                      _some((r["short"] for r in multi), 8))
    pass_not_pi = [r for r in ranks if r["pass_pct"] >= R["pass_pct"] and r["pi"] <= R["pi"] - PI_GAP]
    if pass_not_pi:
        review.append(f"Good pass %, but PI {_fmt(PI_GAP)} or more points below the region: " +
                      _some((f"{r['short']} (pass {_fmt(r['pass_pct'])}%, PI {_fmt(r['pi'])})" for r in pass_not_pi), 6))
    pi_but_weak = [r for r in ranks if r["pi"] >= R["pi"] and r["weak_subjects"]]
    if pi_but_weak:
        review.append(f"Good PI overall, but {_fmt(SUBJECT_WEAK_GAP)} or more points below the region in a subject: " +
                      _some((f"{r['short']} ({', '.join(r['weak_subjects'])})" for r in pi_but_weak), 6, "; "))
    conc_rate = [c for c in a["failures"]["concentrated"] if c["reason"] == "high failure rate"]
    conc_share = [c for c in a["failures"]["concentrated"] if c["reason"] != "high failure rate"]
    if conc_rate:
        review.append(f"Failure rate of {_fmt(CONCENTRATED_FAIL_RATE)}% or more in a subject: " + _some((
            f"{c['short']} – {c['subject']} ({c['fail']} of {c['appeared']}, {_fmt(c['fail_rate'])}%)" for c in conc_rate), 6, "; "))
    if conc_share:
        review.append("Half or more of a KV's subject failures in one subject: " + _some((
            f"{c['short']} – {c['subject']} ({_fmt(c['share'])}%)" for c in conc_share), 6, "; "))
    ha = sorted([r for r in ranks if r["p90"] >= R["p90"] + 10], key=lambda r: -r["p90"])
    if ha:
        obs.append(f"Share of students ≥ 90% is 10 or more points above the regional {_fmt(R['p90'])}%: " +
                   _some((f"{r['short']} ({_fmt(r['p90'])}%)" for r in ha), 6))
    corr = a["high"]["correlation_pi_p90"]
    if corr is not None:
        strength = "strong" if abs(corr) >= 0.7 else "moderate" if abs(corr) >= 0.4 else "weak"
        obs.append(f"Across KVs, PI and the share of students scoring ≥ 90% show a {strength} "
                   f"{'positive' if corr > 0 else 'negative'} correlation (r = {corr}). Correlation does not establish cause.")
    small = [r for r in ranks if r["small_cohort"]]
    if small:
        obs.append(f"{_kvs(len(small))} fewer than {SMALL_COHORT} candidates, so a few students change the percentages sharply: " +
                   _some((r["short"] for r in small), 6))
    for direction in ("low", "high"):
        odd = [o for o in a["distribution"]["outliers"] if o["direction"] == direction]
        if odd:
            review.append(f"Unusually {direction} for this region: " +
                          _some((f"{o['short']} ({o['metric']} {_fmt(o['value'])})" for o in odd), 8, "; "))
    return {"observations": obs, "review": review}


def subject_matrix(analysis, rows=None, codes=None):
    """
    One row per KV, one cell per subject (None = not offered). Subjects with the most candidates first.
    Returns {"subjects": [benchmark row, …], "rows": [{"kv": ranking row, "cells": [...], "ranks": [...]}, …]}.
    """
    rows = analysis["rankings"] if rows is None else rows
    subjects = [s for s in analysis["subjects"] if codes is None or s["code"] in codes]
    rank = {(s["code"], e["kv_id"]): e["rank"] for s in subjects for e in s["kv_entries"]}
    out = []
    for r in rows:
        own = {s["code"]: s for s in analysis["kv_subjects"][str(r["kv_id"])]}
        out.append({"kv": r, "cells": [own.get(s["code"]) for s in subjects],
                    "ranks": [rank.get((s["code"], r["kv_id"])) for s in subjects]})
    return {"subjects": subjects, "rows": out}


# ---------------------------------------------------------------------------
# Individual KV analysis
# ---------------------------------------------------------------------------

BENCH_METRICS = [
    ("pi", "Performance Index (PI)", True, ""), ("pass_pct", "Pass %", True, "%"),
    ("pass_incl_comp_pct", "Pass % incl. Comp", True, "%"), ("not_cleared_rate", "Comp + E.R. rate", False, "%"),
    ("er_rate", "E.R. rate", False, "%"), ("p90", "Share ≥ 90%", True, "%"), ("p95", "Share ≥ 95%", True, "%"),
    ("avg_pct", "Average %", True, "%"),
]


def kv_detail(analysis, kv_id, profile):
    kv_id = int(kv_id)
    row = next((r for r in analysis["rankings"] if r["kv_id"] == kv_id), None)
    if row is None:
        raise RegionAuthorizationError("This KV has no valid data for the selected year and class in your region.")
    R, M = analysis["region"], analysis["kv_mean"]
    n = len(analysis["rankings"])
    bench = []
    for key, label, hib, unit in BENCH_METRICS:
        vals = [r[key] for r in analysis["rankings"]]
        pos = 1 + sum(1 for v in vals if (v > row[key] if hib else v < row[key]))
        d_r = _r(row[key] - R[key])
        better = (d_r > 0) == hib if d_r else None
        bench.append({"values": vals, "low": min(vals), "high": max(vals), "higher_is_better": hib,
                      "key": key, "label": label, "unit": unit, "kv": row[key], "region": R[key], "mean": M.get(key),
                      "d_region": d_r, "d_mean": _r(row[key] - M[key]) if M.get(key) is not None else None,
                      "position": pos, "of": n, "better": better})
    subs = sorted(analysis["kv_subjects"][str(kv_id)], key=lambda s: -s["appeared"])
    t = profile["totals"]
    total_entries = sum(s["pi_count"] for s in subs)
    kv_all_pi = _r(sum(s["nxw"] for s in subs) / (total_entries * 8) * 100) if total_entries else 0.0
    total_fail = sum(s["fail"] for s in subs)
    total_a1 = sum(s["a1"] for s in subs)
    subj_bench = {s["code"]: s for s in analysis["subjects"]}
    region_all_pi = analysis["subject_avg_pi"]
    for s in subs:
        b = subj_bench[s["code"]]
        w = s["pi_count"] / total_entries if total_entries else 0
        s["entry_share"] = _r(w * 100)
        s["fail_share"] = _pct(s["fail"], total_fail)
        s["a1_share"] = _pct(s["a1"], total_a1)
        s["vs_kv_overall"] = _r(s["pi"] - t["pi"])
        s["vs_kv_subject_avg"] = _r(s["pi"] - kv_all_pi)
        s["gap_contribution"] = _r(w * (s["pi"] - b["pi"]))       # subject-specific performance effect
        s["mix_contribution"] = _r(w * (b["pi"] - region_all_pi))  # subject-mix effect
        entry = next((e for e in b["kv_entries"] if e["kv_id"] == kv_id), None)
        s["subject_rank"] = entry["rank"] if entry else None
        s["subject_kvs"] = b["reliable_kvs"]
        s["status"] = ("strength" if s["reliable"] and s["d_pi"] >= SUBJECT_DETAIL_GAP else
                       "weakness" if s["reliable"] and s["d_pi"] <= -SUBJECT_DETAIL_GAP else
                       "small group" if not s["reliable"] else "in line")
    perf_effect = _r(sum(s["gap_contribution"] for s in subs))
    mix_effect = _r(sum(s["mix_contribution"] for s in subs))
    above = [b for b in bench if b["better"] is True]
    below = [b for b in bench if b["better"] is False]
    strengths = [s for s in subs if s["status"] == "strength"]
    weaknesses = [s for s in subs if s["status"] == "weakness"]
    obs = [
        f"Rank {row['rank']} of {n} KVs by PI ({row['pi']:g}); {row['d_pi_region']:+g} points against the student-weighted "
        f"regional PI of {R['pi']:g} and {row['d_pi_mean']:+g} against the average KV PI of {M['pi']:g}.",
        f"{t['appeared']} candidates appeared: {t['passed']} passed, {t['comp']} compartment, {t['er']} essential repeat "
        f"(pass % {t['pass_pct']:g} vs regional {R['pass_pct']:g}).",
        f"Across all subject entries the KV's subject PI is {kv_all_pi:g} vs a regional {region_all_pi:g}: "
        f"{perf_effect:+g} points come from subject-level performance against each subject's benchmark and "
        f"{mix_effect:+g} from the KV's subject combination.",
    ]
    if strengths:
        obs.append("Subjects above their regional benchmark by ≥ " + _fmt(SUBJECT_DETAIL_GAP) + " PI points: " +
                   ", ".join(f"{s['subject']} ({s['d_pi']:+g})" for s in strengths[:6]) + ".")
    if weaknesses:
        obs.append("Subjects below their regional benchmark by ≥ " + _fmt(SUBJECT_DETAIL_GAP) + " PI points: " +
                   ", ".join(f"{s['subject']} ({s['d_pi']:+g})" for s in weaknesses[:6]) + ".")
    if total_fail:
        top = max(subs, key=lambda s: s["fail"])
        obs.append(f"{total_fail} subject failures in total; {top['subject']} accounts for {top['fail_share']:g}% of them "
                   f"({top['fail']} of {top['appeared']} candidates, {top['fail_rate']:g}%).")
    if row["small_cohort"]:
        obs.append(f"Small cohort (fewer than {SMALL_COHORT} appeared): percentages are sensitive to individual results.")
    grade_cmp = [{"grade": g, "kv": profile["grades"].get(g, 0),
                  "kv_share": _pct(profile["grades"].get(g, 0), sum(profile["grades"].values())),
                  "region_share": analysis["grade_share"][g]} for g in GRADE_KEYS]
    bucket_total = sum(profile["bands"].values())
    bucket_cmp = [{"band": RF.BAND_LABELS[b], "kv": profile["bands"].get(b, 0), "kv_share": _pct(profile["bands"].get(b, 0), bucket_total),
                   "region_share": analysis["bucket_share"][b]} for b in BUCKET_KEYS]
    gender_cmp = []
    for c, label in (("F", "Girls"), ("M", "Boys")):
        g = profile.get("gender", {}).get(c)
        if g and g.get("appeared"):
            gender_cmp.append({"label": label, "appeared": g["appeared"], "pass_pct": g["pass_pct"], "pi": g["pi"],
                               "region_pass": analysis["gender"][c]["pass_pct"], "region_pi": analysis["gender"][c]["pi"]})
    streams_cmp = []
    reg_streams = {s["name"]: s for s in analysis["streams"]}
    for name, blk in profile.get("streams", {}).items():
        st = RF.figures(blk["T"])
        if not st["appeared"]:
            continue
        rs = reg_streams.get(name, {})
        streams_cmp.append({"name": name, "appeared": st["appeared"], "pass_pct": st["pass_pct"], "pi": st["pi"],
                            "region_pass": rs.get("pass_pct"), "region_pi": rs.get("pi")})
    return {"row": row, "totals": t, "bench": bench, "subjects": subs, "kv_all_pi": kv_all_pi,
            "region_all_pi": region_all_pi, "perf_effect": perf_effect, "mix_effect": mix_effect,
            "above": above, "below": below, "strengths": strengths, "weaknesses": weaknesses,
            "observations": obs, "grades": grade_cmp, "buckets": bucket_cmp, "gender": gender_cmp,
            "streams": streams_cmp, "concentration": profile.get("failure_concentration", {}),
            "total_fail": total_fail}


# ---------------------------------------------------------------------------
# Multi-KV comparison (no artificial limit on the number of KVs)
# ---------------------------------------------------------------------------

COMPARE_METRICS = [
    ("rank", "Rank (by PI)", ""), ("pi", "PI", ""), ("pass_pct", "Pass %", "%"),
    ("pass_incl_comp_pct", "Pass % incl. Comp", "%"), ("appeared", "Appeared", ""), ("passed", "Passed", ""),
    ("comp", "Compartment", ""), ("er", "Essential Repeat", ""), ("not_cleared_rate", "Comp + E.R. rate", "%"),
    ("n90", "Students ≥ 90%", ""), ("p90", "Share ≥ 90%", "%"), ("n95", "Students ≥ 95%", ""),
    ("p95", "Share ≥ 95%", "%"), ("avg_pct", "Average %", "%"), ("all_a1", "All-A1 students", ""),
    ("d_pi_region", "PI vs regional", ""), ("d_pass_region", "Pass % vs regional", ""),
    ("composite", "Performance position score", ""), ("priority", "Improvement priority", ""),
]


def compare(analysis, kv_ids, authorized_ids, profiles):
    """Compare any number of KVs. Rejects KVs outside the RO's region."""
    authorized = {int(i) for i in authorized_ids}
    ids = []
    for k in kv_ids:
        k = int(k)
        if k not in authorized:
            raise RegionAuthorizationError("The comparison includes a KV that is not mapped to your Regional Office. Request rejected.")
        if k not in ids:
            ids.append(k)
    if len(ids) < 2:
        raise ValueError("Select at least two KVs to compare.")
    by_id = {r["kv_id"]: r for r in analysis["rankings"]}
    rows = [by_id[k] for k in ids if k in by_id]
    no_data = [k for k in ids if k not in by_id]
    rows.sort(key=lambda r: r["rank"])
    app = sum(r["appeared"] for r in rows)
    sel = RF.figures(RF.merge_blocks([profiles[r["kv_id"]]["overall"] for r in rows])["T"])
    group = {
        "weighted": {"pi": sel["pi"],
                     "pass_pct": _pct(sum(r["passed"] for r in rows), app),
                     "clear_pass_pct": _pct(sum(r["passed"] for r in rows), app),
                     "pass_incl_comp_pct": _pct(sum(r["passed"] + r["comp"] for r in rows), app),
                     "not_cleared_rate": _pct(sum(r["not_cleared"] for r in rows), app),
                     "p90": _pct(sum(r["n90"] for r in rows), app), "p95": _pct(sum(r["n95"] for r in rows), app),
                     "appeared": app, "passed": sum(r["passed"] for r in rows), "comp": sum(r["comp"] for r in rows),
                     "er": sum(r["er"] for r in rows), "n90": sum(r["n90"] for r in rows), "n95": sum(r["n95"] for r in rows)},
        "mean": {k: _r(statistics.fmean([r[k] for r in rows])) if rows else 0.0
                 for k in ("pi", "pass_pct", "clear_pass_pct", "pass_incl_comp_pct", "not_cleared_rate", "p90", "p95", "avg_pct", "appeared")},
    }
    codes = {}
    for r in rows:
        for s in analysis["kv_subjects"][str(r["kv_id"])]:
            codes.setdefault(s["code"], s["subject"])
    subj_bench = {s["code"]: s for s in analysis["subjects"]}
    matrix = []
    for code in sorted(codes, key=lambda c: -subj_bench[c]["appeared"]):
        cells = []
        for r in rows:
            s = next((x for x in analysis["kv_subjects"][str(r["kv_id"])] if x["code"] == code), None)
            cells.append(s)
        b = subj_bench[code]
        matrix.append({"code": code, "subject": codes[code], "cells": cells, "bench_pi": b["pi"],
                       "bench_pass": b["pass_pct"], "bench_fail_rate": b["fail_rate"], "offered_by": sum(1 for c in cells if c)})
    grades = [{"kv": r["name"], "short": r["short"], "kv_id": r["kv_id"], "counts": profiles[r["kv_id"]]["grades"],
               "shares": {g: _pct(profiles[r["kv_id"]]["grades"].get(g, 0), sum(profiles[r["kv_id"]]["grades"].values()))
                          for g in GRADE_KEYS}} for r in rows]
    return {"rows": rows, "no_data": no_data, "group": group, "matrix": matrix, "grades": grades,
            "by_kv": subject_matrix(analysis, rows, set(codes)),
            "metrics": COMPARE_METRICS, "region": analysis["region"], "kv_mean": analysis["kv_mean"],
            "show_charts": len(rows) <= 12, "count": len(rows)}
