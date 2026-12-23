"""
Regional Analysis as Excel or PDF: one section, one KV, all KVs, a comparison or the complete analysis.

The content is built from the analysis (core/regional.py), not from the page, so
rows and columns that are folded, filtered or scrolled out of view on the screen
are always in the file.
"""
import datetime
import re

from core import regional
from core.report_doc import Kv, bullets, kpis, pair, section, table

GRADES = regional.GRADE_KEYS
SECTIONS = ("ov", "rk", "gr", "sb", "hf", "pr", "tb")
NAMES = {"ov": "Overview", "rk": "Rankings", "gr": "KV_Groups", "sb": "Subjects", "hf": "Scores_and_Failures", "pr": "Priorities",
         "tb": "Method", "cmp": "KV_Comparison", "all": "Complete"}
MATRICES = (("pi", "PI", "PI"), ("pass_pct", "Pass %", "Pass %"), ("fail_rate", "Failure rate %", "Failure rate"),
            ("fail", "Failures", "Failures"), ("appeared", "Appeared", "Appeared"), ("rank", "Rank in subject", "Rank"))


def _kv(r):
    return Kv(r["name"], r["short"])


def _reason(c):
    return "High failure rate" if c["reason"] == "high failure rate" else "Half or more of the KV's failures"


# ---------------------------------------------------------------------------
# Sections of the regional analysis
# ---------------------------------------------------------------------------

def overview(a):
    R, M, D, n = a["region"], a["kv_mean"], a["distribution"], len(a["rankings"])
    cov = a["coverage"]
    spread = lambda k: (D[k]["median"], D[k]["min"], D[k]["max"])  # noqa: E731
    figures = [[label, R[k], M[k], *spread(k)] for k, label in
               (("pi", "Performance Index (PI)"), ("pass_pct", "Pass %"), ("not_cleared_rate", "Comp + E.R. rate %"), ("p90", "Share of students ≥ 90% (%)"))]
    figures += [[label, R[k], M.get(k), None, None, None] for k, label in
                (("pass_incl_comp_pct", "Pass % incl. Comp"), ("p95", "Share of students ≥ 95% (%)"), ("avg_pct", "Average %"))]
    counts = [["KVs with data", n], ["KVs without data", cov["without_data"]], ["Registered", R["registered"]], ["Absent", R["absent"]],
              ["Appeared", R["appeared"]], ["Passed", R["passed"]], ["Compartment", R["comp"]], ["Essential Repeat", R["er"]],
              ["Students ≥ 90% (Main 5)", R["n90"]], ["Students ≥ 95% (Main 5)", R["n95"]], ["Students ≥ 90% (Best 5)", R["n90_best5"]],
              ["All-A1 students", R["all_a1"]], ["KVs with 100% pass", D["pass_bands"][0]["count"]], ["KVs with a student ≥ 90%", a["high"]["kvs_with_any"]]]
    return section("Overview", [
        kpis([("KVs with data", f"{cov['with_data']} of {cov['total_kvs']}", f"{cov['without_data']} without data"),
              ("Appeared", R["appeared"], f"{R['registered']} registered, {R['absent']} absent"),
              ("Performance Index", R["pi"], f"average of KVs {M['pi']:g}"),
              ("Pass %", f"{R['pass_pct']:g}%", f"{R['pass_incl_comp_pct']:g}% incl. Comp"),
              ("Students ≥ 90%", R["n90"], f"{R['p90']:g}% of appeared"),
              ("Comp + E.R.", R["not_cleared"], f"{R['not_cleared_rate']:g}% of appeared")]),
        {"type": "columns", "title": "PI of each KV against the region", "sheet": "PI chart", "items": a["chart_pi"], "centre": R["pi"],
         "note": f"points above or below the regional PI of {R['pi']:g}; the numbers at the bottom are ranks"} if n > 1 else None,
        pair(table("Grades, Main 5 subjects", [("Grade", "t"), ("Entries", "n"), ("Share %", "n")],
                   [[g, a["grades"][g], a["grade_share"][g]] for g in GRADES], bars=(2,)),
             table("Passed students by overall %", [("Overall %", "t"), ("Students", "n"), ("Share %", "n")],
                   [[a["bucket_labels"][b], a["buckets"][b], a["bucket_share"][b]] for b in reversed(list(a["buckets"]))], bars=(2,))),
        table("Key figures", [("Indicator", "t"), ("Region (student-weighted)", "n"), ("Average of KVs", "n"), ("Median KV", "n"),
                              ("Lowest KV", "n"), ("Highest KV", "n")], figures),
        pair(table("Totals", [("Figure", "t"), ("Number", "n")], counts),
             table("Girls and boys", [("Gender", "t"), ("Appeared", "n"), ("Passed", "n"), ("Comp", "n"), ("E.R.", "n"), ("Pass %", "n"), ("PI", "n")],
                   [[label, *(a["gender"][c][k] for k in ("appeared", "passed", "comp", "fail", "pass_pct", "pi"))] for c, label in (("F", "Girls"), ("M", "Boys"))])),
        table("Streams", [("Stream", "t"), ("KVs", "n"), ("Appeared", "n"), ("Passed", "n"), ("Comp", "n"), ("E.R.", "n"), ("Pass %", "n"), ("PI", "n")],
              [[s["name"], s["kvs"], s["appeared"], s["passed"], s["comp"], s["fail"], s["pass_pct"], s["pi"]] for s in a["streams"]]) if a["streams"] else None,
        bullets("What the figures show", a["insights"]["observations"]),
        bullets("Worth a closer look", a["insights"]["review"]),
        table("KVs without data for this year and class", [("Kendriya Vidyalaya", "t"), ("School Code", "c")],
              [[Kv(k["name"], k["short"]), k["kv_code"]] for k in cov["missing"]]) if cov["missing"] else None,
        table("Files left out", [("Kendriya Vidyalaya", "t"), ("Reason", "t")], [[e["name"], e["reason"]] for e in a["excluded"]]) if a["excluded"] else None,
    ])


_RESULT_COLS = [("Rank", "c"), ("Kendriya Vidyalaya", "t"), ("School Code", "c"), ("PI", "n"), ("PI vs region", "s"), ("Pass %", "n"),
                ("Pass % incl. Comp", "n"), ("Appeared", "n"), ("Passed", "n"), ("Comp", "n"), ("E.R.", "n"), ("Comp + E.R. %", "n"),
                ("≥ 90%", "n"), ("≥ 90% share %", "n"), ("≥ 95%", "n"), ("≥ 95% share %", "n"), ("Avg %", "n"), ("Position score", "n"), ("Priority", "c")]


def _result_rows(rows):
    return [[r["rank"], _kv(r), r["kv_code"], r["pi"], r["d_pi_region"], r["pass_pct"], r["pass_incl_comp_pct"], r["appeared"], r["passed"], r["comp"],
             r["er"], r["not_cleared_rate"], r["n90"], r["p90"], r["n95"], r["p95"], r["avg_pct"], r["composite"], r["priority"]] for r in rows]


def _result_total(label, x, d=None):
    g = lambda k: x.get(k, "")  # noqa: E731
    return ["", label, "", g("pi"), d if d is not None else "", g("pass_pct"), g("pass_incl_comp_pct"), g("appeared"), g("passed"), g("comp"), g("er"),
            g("not_cleared_rate"), g("n90"), g("p90"), g("n95"), g("p95"), g("avg_pct"), "", ""]


def rankings(a):
    rows = _result_rows(a["rankings"])
    n = len(rows)
    rows += [_result_total("Region (student-weighted)", a["region"]), _result_total("Average of KVs", a["kv_mean"])]
    return section("Rankings", [table("", _RESULT_COLS, rows, keys=2, bold=(n, n + 1), sheet="Rankings",
                                      note="KVs with equal PI share a rank and the next rank is skipped (1, 2, 2, 4). Pass % = passed ÷ appeared.")],
                   note=f"All {n} KVs by PI.")


GROUPS = ("PI and pass % at or above the region", "Good PI, pass % below the region",
          "Good pass %, PI below the region", "PI and pass % below the region")


def groups(a):
    D, R = a["distribution"], a["region"]
    cols = [("Rank", "c"), ("Kendriya Vidyalaya", "t"), ("School Code", "c"), ("PI", "n"), ("PI band", "c"), ("Pass %", "n"), ("Pass % band", "c"),
            ("Comp + E.R. rate %", "n"), ("Comp + E.R. band", "c"), ("Share ≥ 90% (%)", "n"), ("Share ≥ 90% band", "c")]
    member = lambda r: [r["rank"], _kv(r), r["kv_code"], r["pi"], r["pi_band"], r["pass_pct"], r["pass_band"], r["not_cleared_rate"],  # noqa: E731
                        r["nc_band"], r["p90"], r["ha_band"]]
    band = lambda title, key: table(title, [("Band", "t"), ("KVs", "n")], [[b["label"], b["count"]] for b in D[key]], bars=(1,), sheet="Bands and spread")  # noqa: E731
    spread = [[label, D[k]["min"], D[k].get("q1"), D[k]["median"], D[k]["mean"], D[k].get("q3"), D[k]["max"], D[k]["sd"], R.get(k) if k != "appeared" else None]
              for k, label in (("pi", "PI"), ("pass_pct", "Pass %"), ("not_cleared_rate", "Comp + E.R. rate %"), ("p90", "Share ≥ 90% (%)"), ("appeared", "Appeared"))]
    return section("KV Groups", [
        table("Every KV by its PI and pass % against the region", cols, keys=2, group_label="Group",
              groups=[(f"{t} · {len(c['rows'])} KVs", "", [member(r) for r in c["rows"]]) for t, c in zip(GROUPS, D["clusters"]) if c["rows"]]),
        pair(band("KVs by PI", "pi_bands"), band("KVs by pass %", "pass_bands")),
        pair(band("KVs by Comp + E.R. rate", "nc_bands"), band("KVs by share of students ≥ 90%", "ha_bands")),
        table("Spread across KVs", [("Indicator", "t"), ("Lowest", "n"), ("Lower quarter", "n"), ("Median", "n"), ("Average of KVs", "n"), ("Upper quarter", "n"),
                                    ("Highest", "n"), ("Standard deviation", "n"), ("Region (student-weighted)", "n")], spread, sheet="Bands and spread"),
        table("Unusually high or low KVs", [("Kendriya Vidyalaya", "t"), ("Indicator", "c"), ("KV", "n"), ("Usual limit", "n"), ("Compared with the region", "c")],
              [[_kv(o), o["metric"], o["value"], o["fence"], f"Unusually {o['direction']}"] for o in D["outliers"]], sheet="Bands and spread",
              note="Usual limit: 1.5 × the distance between the lower and upper quarter.") if D["outliers"] else None,
    ], note=f"Regional PI {R['pi']:g}, regional pass % {R['pass_pct']:g}.")


def _matrices(a, mx, which="Every KV"):
    """KVs down, subjects across: one table per figure, the regional figure first."""
    gap = a["thresholds"]["subject_detail_gap"]
    out = []
    for key, label, short in MATRICES:
        cols = [("Rank", "c"), ("Kendriya Vidyalaya", "t")] + [(f"{s['subject']} ({s['code']})", "n") for s in mx["subjects"]]
        rows, marks = [], {}
        if key != "rank":
            rows.append(["", "Region", *(s[key] for s in mx["subjects"])])
        for row in mx["rows"]:
            cells = row["ranks"] if key == "rank" else [c[key] if c else None for c in row["cells"]]
            for i, c in enumerate(row["cells"]):
                if c and c["reliable"]:
                    d = {"pi": c["d_pi"] / gap, "pass_pct": c["d_pass"] / 2, "fail_rate": -c["d_fail_rate"] / 2}.get(key, 0)
                    if abs(d) >= 1:
                        marks[(len(rows), i + 2)] = "good" if d > 0 else "bad"
            rows.append([row["kv"]["rank"], _kv(row["kv"]), *cells])
        note = {"pi": f"Green: {gap:g} or more points better than the region in the subject. Red: {gap:g} or more points weaker. — = not offered.",
                "rank": f"— = not offered, or fewer than {a['thresholds']['min_subject_n']} candidates."}.get(
                    key, "Green: 2 or more points better than the region in the subject. Red: 2 or more points weaker." if key in ("pass_pct", "fail_rate") else "")
        out.append(table(f"{which} in every subject: {label}", cols, rows, keys=2, bold=(0,) if key != "rank" else (), marks=marks,
                         sheet=f"Subjects {short}", note=note))
    return out


def subjects(a, mx):
    T = a["thresholds"]
    status = {"strong": "Strong", "attention": "Attention"}
    stat = lambda s, k: s["kv_stats"].get(k) if s["kv_stats"].get("n") else None  # noqa: E731
    main = table("Subjects in the region",
                 [("Subject", "t"), ("Code", "c"), ("KVs", "n"), ("Appeared", "n"), ("PI", "n"), ("Pass %", "n"), ("Failures", "n"), ("Failure rate %", "n"), ("Avg marks", "n"),
                  ("A1", "n"), ("Lowest KV PI", "n"), ("Highest KV PI", "n"), ("Standard deviation", "n"), (f"KVs {T['subject_detail_gap']:g}+ above", "n"),
                  (f"KVs {T['subject_detail_gap']:g}+ below", "n"), ("Status", "c")],
                 [[s["subject"], s["code"], s["kvs"], s["appeared"], s["pi"], s["pass_pct"], s["fail"], s["fail_rate"], s["avg_marks"], s["a1"], stat(s, "min"),
                   stat(s, "max"), stat(s, "sd"), s["above"], s["below"], status.get(s["status"], "Typical")] for s in a["subjects"]],
                 note=f"All subjects together: PI {a['subject_avg_pi']:g}, failure rate {a['subject_avg_fail']:g}%. Lowest, highest and deviation use KVs with "
                      f"{T['min_subject_n']} or more candidates.")
    lists = table("KVs in each subject, by PI",
                  [("Rank", "c"), ("Kendriya Vidyalaya", "t"), ("School Code", "c"), ("Appeared", "n"), ("PI", "n"), ("PI vs region", "s"), ("Pass %", "n"), ("Failures", "n"), ("Failure rate %", "n")],
                  groups=[(f"{s['subject']} ({s['code']})", f"region: PI {s['pi']:g}, pass {s['pass_pct']:g}%, failure {s['fail_rate']:g}%",
                           [[e["rank"], _kv(e), e["kv_code"], e["appeared"], e["pi"], round(e["pi"] - s["pi"], 2), e["pass_pct"], e["fail"], e["fail_rate"]] for e in s["kv_entries"]])
                          for s in a["subjects"]],
                  group_label="Subject", keys=2, sheet="KVs in each subject", note=f"KVs with fewer than {T['min_subject_n']} candidates in a subject are listed without a rank.")
    return section("Subjects", [main, *_matrices(a, mx), lists])


def scores(a):
    F, H = a["failures"], a["high"]
    T = a["thresholds"]
    conc = F["concentration"]
    return section("Scores and Failures", [
        {"type": "points", "title": "PI and share of students ≥ 90%", "sheet": "High scores chart", "items": H["scatter"], "x": "KV PI",
         "note": "each dot is a KV; upwards: share of students ≥ 90% (%)" + (f"; correlation r = {H['correlation_pi_p90']}" if H["correlation_pi_p90"] is not None else "")},
        table("KVs by share of students ≥ 90%", [("Kendriya Vidyalaya", "t"), ("School Code", "c"), ("Appeared", "n"), ("≥ 90%", "n"), ("Share %", "n"), ("≥ 95%", "n"), ("Share ≥ 95% (%)", "n"),
                                                 ("Highest % (Main 5)", "n")],
              [[_kv(r), r["kv_code"], r["appeared"], r["n90"], r["p90"], r["n95"], r["p95"], r["top_pct"]] for r in sorted(a["rankings"], key=lambda r: -r["p90"])], sheet="High scores"),
        table("KVs by Comp + E.R. rate", [("Kendriya Vidyalaya", "t"), ("School Code", "c"), ("Appeared", "n"), ("Comp", "n"), ("E.R.", "n"), ("Rate %", "n"), ("Regional rate %", "n")],
              [[_kv(r), r["kv_code"], r["appeared"], r["comp"], r["er"], r["not_cleared_rate"], a["region"]["not_cleared_rate"]] for r in F["by_rate"]], sheet="Comp and ER"),
        table("Subject failures in the region", [("Subject", "t"), ("Code", "c"), ("Failures", "n"), ("Rate %", "n"), ("KVs offering it", "n")],
              [[s["subject"], s["code"], s["fail"], s["fail_rate"], s["kvs"]] for s in F["subjects_by_count"]], sheet="Subject failures") if F["subjects_by_count"] else None,
        table("Comp and E.R. students by number of subjects failed", [("Subjects failed", "t"), ("Students", "n")],
              [["1 subject", conc["1"]], ["2 subjects", conc["2"]], ["3 or more", conc["3+"]]], sheet="Subject failures"),
        table("Subjects where a KV's failures are concentrated", [("Kendriya Vidyalaya", "t"), ("Subject", "t"), ("Failures", "n"), ("Appeared", "n"), ("Rate %", "n"), ("Regional rate %", "n"),
                                                                 ("Share of the KV's failures %", "n"), ("Why it is listed", "t")],
              [[_kv(c), c["subject"], c["fail"], c["appeared"], c["fail_rate"], c["bench_fail_rate"], c["share"], _reason(c)] for c in F["concentrated"]], sheet="Concentrated failures",
              note=f"Failure rate of {T['concentrated_fail_rate']:g}% or more with at least 3 failures, or half or more of a KV's subject failures (at least 4 in all).") if F["concentrated"] else None,
    ], note=f"The three KVs with the most ≥ 90% students have {H['top3_share']:g}% of the region's ≥ 90% students and {H['top3_appeared_share']:g}% of its candidates.")


def priority_rules(a):
    T, R = a["thresholds"], a["region"]
    return [f"PI {T['pi_gap']:g} or more points below the regional {R['pi']:g}.",
            f"Pass % {T['pass_gap']:g} or more points below the regional {R['pass_pct']:g}%.",
            f"Compartment + E.R. rate {T['nc_gap']:g} or more points above the regional {R['not_cleared_rate']:g}%.",
            f"Share of students ≥ 90% {T['ha_gap']:g} or more points below the regional {R['p90']:g}%.",
            f"PI in two or more subjects {T['subject_weak_gap']:g} or more points below the region (minimum {T['min_subject_n']} candidates), or a subject failure rate of "
            f"{T['subject_fail_flag']:g}% or more with at least 3 failures.",
            "Priority: High = 3 or more of these, Moderate = 2, Monitor = 1, No flag = none."]


FLAGS = {"pi": "PI", "pass": "Pass %", "nc": "Comp + E.R. rate", "p90": "≥ 90% share", "subj": "Subjects"}


def priorities(a):
    W = a["thresholds"]["weights"]
    pcts = ("pi", "pass_pct", "not_cleared_rate", "p90", "weak_share")
    rows, marks = [], {}
    for r in a["priorities"]:
        for c, k in ((4, "pi"), (5, "pass"), (6, "nc"), (7, "p90"), (8, "subj")):
            if k in r["flag_keys"]:
                marks[(len(rows), c)] = "bad"
        rows.append([r["priority"], _kv(r), r["rank"], r["composite"], r["d_pi_region"], r["d_pass_region"], r["d_nc_region"], r["d_p90_region"],
                     ", ".join(r["weak_list"]) or "—", ", ".join(FLAGS[k] for k in FLAGS if k in r["flag_keys"]) or "—"])
    w = lambda k: f"{W[k] * 100:g}%"  # noqa: E731
    return section("Priorities", [
        table("", [("Priority", "c"), ("Kendriya Vidyalaya", "t"), ("Rank", "c"), ("Position score", "n"), ("PI vs region", "s"), ("Pass % vs region", "s"),
                   ("Comp + E.R. % vs region", "s"), ("≥ 90% share vs region", "s"), ("Weak subjects", "t"), ("Indicators below the region", "t")], rows, keys=2, marks=marks, sheet="Priorities"),
        bullets("An indicator counts when it is", priority_rules(a)),
        table("Performance position score", [("Kendriya Vidyalaya", "t"), ("School Code", "c"), ("Position score", "n"), (f"PI ({w('pi')})", "n"), (f"Pass % ({w('pass_pct')})", "n"),
                                             (f"Comp + E.R. rate ({w('not_cleared_rate')})", "n"), (f"Share ≥ 90% ({w('p90')})", "n"), (f"Weak subjects ({w('weak_share')})", "n")],
              [[_kv(r), r["kv_code"], r["composite"], *(r["percentiles"][k] for k in pcts)] for r in a["rankings"]], sheet="Position score",
              note="The KV's percentile position in the region on each indicator (100 = best) and the weighted average of the five."),
    ])


def method(a):
    return section("Method", [
        bullets("How the figures are calculated", [f"{t}: {x}" for t, x in a["method"]]),
        table("Result files used", [("Shown as", "t"), ("Name in the result file", "t"), ("School Code", "c"), ("File", "t")],
              [[r["short"], str(r["name"]), r["school_code"] or r["kv_code"], r["file_name"]] for r in sorted(a["rankings"], key=lambda r: r["short"])]),
    ])


# ---------------------------------------------------------------------------
# One KV, comparison
# ---------------------------------------------------------------------------

def one_kv(a, profile, kv_id, sheet=None):
    d = regional.kv_detail(a, kv_id, profile)
    r, t, R = d["row"], d["totals"], a["region"]
    n = len(a["rankings"])
    status = {"strength": "Strength", "weakness": "Weakness", "small group": "Small group", "in line": "In line"}
    marks = {(i, 4): "good" if s["status"] == "strength" else "bad" for i, s in enumerate(d["subjects"]) if s["status"] in ("strength", "weakness")}
    split = [[g["label"], g["appeared"], g["pass_pct"], g["region_pass"], g["pi"], g["region_pi"]] for g in d["gender"]] + \
            [[s["name"], s["appeared"], s["pass_pct"], s["region_pass"], s["pi"], s["region_pi"]] for s in d["streams"]]
    other = [["Registered", t["registered"]], ["Absent", t["absent"]], ["Passed", t["passed"]], ["Compartment", t["comp"]], ["Essential Repeat", t["er"]], ["Of these UFM", t["ufm"]],
             ["Highest PI of a student", t["highest_pi"]], ["Lowest PI of a student", t["lowest_pi"]], ["All-A1 students", t["all_a1"]], ["A1 in all main subjects", t["a1_main"]],
             ["Highest % (Main 5)", t["top_pct_main5"]], ["Average % of the top 10 (Main 5)", t["top10_avg_main5"]], ["Subject failures", d["total_fail"]],
             ["Comp / E.R. students failing 1 subject", d["concentration"].get("1", 0)], ["Failing 2 subjects", d["concentration"].get("2", 0)], ["Failing 3 or more", d["concentration"].get("3+", 0)]]
    sec = section(r["short"], [
        kpis([("Rank", f"{r['rank']} of {n}", f"priority: {r['priority']}"), ("Performance Index", r["pi"], f"{r['d_pi_region']:+g} vs region".replace("-", "−")),
              ("Pass %", f"{r['pass_pct']:g}%", f"{r['d_pass_region']:+g} points vs region".replace("-", "−")), ("Appeared", t["appeared"], f"{t['registered']} registered, {t['absent']} absent"),
              ("Students ≥ 90%", t["n90"], f"{t['p90']:g}% of appeared"), ("Position score", r["composite"], "100 = best in the region")]),
        table("Performance against the region", [("Indicator", "t"), ("This KV", "n"), ("Region", "n"), ("vs region", "s"), ("Average of KVs", "n"), ("vs average", "s"), ("Position", "c"),
                                                ("Lowest KV", "n"), ("Highest KV", "n")],
              [[b["label"] + (" %" if b["unit"] and "%" not in b["label"] else ""), b["kv"], b["region"], b["d_region"], b["mean"], b["d_mean"], f"{b['position']} of {b['of']}", b["low"], b["high"]]
               for b in d["bench"]], note="Position 1 is the best in the region; for compartment and E.R. rates, lower is better."),
        table("Subjects", [("Subject", "t"), ("Appeared", "n"), ("PI", "n"), ("Region PI", "n"), ("PI vs region", "s"), ("Rank in subject", "c"), ("Pass %", "n"), ("Region pass %", "n"),
                           ("Failures", "n"), ("Failure rate %", "n"), ("Region rate %", "n"), ("Share of KV failures %", "n"), ("vs KV overall PI", "s"), ("Effect on gap", "s"), ("Status", "c")],
              [[f"{s['subject']} ({s['code']})", s["appeared"], s["pi"], s["bench_pi"], s["d_pi"], f"{s['subject_rank']} of {s['subject_kvs']}" if s["subject_rank"] else None, s["pass_pct"],
                s["bench_pass"], s["fail"], s["fail_rate"], s["bench_fail_rate"], s["fail_share"], s["vs_kv_overall"], s["gap_contribution"], status[s["status"]]] for s in d["subjects"]], marks=marks,
              note=f"All subjects together: PI {d['kv_all_pi']:g}, region {d['region_all_pi']:g}. Effect on gap: what each subject adds to that difference."),
        pair(table("Grades, compared with the region", [("Grade", "t"), ("Entries", "n"), ("Share %", "n"), ("Region %", "n")],
                   [[g["grade"], g["kv"], g["kv_share"], g["region_share"]] for g in d["grades"]], bars=(2,)),
             table("Passed students by overall %", [("Overall %", "t"), ("Students", "n"), ("Share %", "n"), ("Region %", "n")],
                   [[b["band"], b["kv"], b["kv_share"], b["region_share"]] for b in reversed(d["buckets"])], bars=(2,))),
        pair(table("Girls, boys and streams" if d["streams"] else "Girls and boys", [("Group", "t"), ("Appeared", "n"), ("Pass %", "n"), ("Region pass %", "n"), ("PI", "n"), ("Region PI", "n")], split),
             table("Other figures", [("Figure", "t"), ("Value", "n")], other)),
        bullets("Where to improve", r["flags"]),
        bullets("What the figures show", d["observations"]),
    ], note=f"{r['name']} · CBSE School Code {r['school_code'] or r['kv_code'] or '—'}", sheet=sheet)
    sec["new_page"] = True
    return sec


def comparison(a, c):
    W, A, R, M = c["group"]["weighted"], c["group"]["mean"], c["region"], c["kv_mean"]
    rows = _result_rows(c["rows"])
    n = len(rows)
    rows += [_result_total("Selected KVs together", W, round(W["pi"] - R["pi"], 2)), _result_total("Average of the selected KVs", A),
             _result_total("Region (student-weighted)", R), _result_total("Average of all KVs", M)]
    share = [[Kv(g["kv"], g["short"]), *(g["shares"][k] for k in GRADES)] for g in c["grades"]] + [["Region", *(a["grade_share"][k] for k in GRADES)]]
    count = [[Kv(g["kv"], g["short"]), *(g["counts"].get(k, 0) for k in GRADES)] for g in c["grades"]]
    cols = [("Kendriya Vidyalaya", "t")] + [(g, "n") for g in GRADES]
    return section(f"Comparison of {c['count']} KVs", [
        kpis([("PI of the selected KVs", W["pi"], f"region {R['pi']:g}"), ("Pass %", f"{W['pass_pct']:g}%", f"region {R['pass_pct']:g}%"),
              ("Students ≥ 90%", W["n90"], f"{W['p90']:g}%, region {R['p90']:g}%"), ("Appeared", W["appeared"], f"of {R['appeared']} in the region")]),
        table("Results side by side", _RESULT_COLS, rows, keys=2, bold=range(n, n + 4), sheet="Results",
              note="Together and Region are student-weighted; the averages count every KV once."),
        table("Grades, share of Main 5 entries (%)", cols, share, bold=(n,), sheet="Grades"),
        table("Grades, number of Main 5 entries", cols, count, sheet="Grades"),
        *_matrices(a, c["by_kv"], "Selected KVs"),
    ], sheet="Comparison")


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

def build(state, scope, region_name="", letterhead=None, kv_ids=None):
    """The document for a scope: a section key, "all", "kv:<id>", "kv:all" or "cmp"."""
    a, profiles = state["analysis"], state["profiles"]
    if not a["rankings"]:
        raise ValueError("There is no data for this year and class.")
    name = NAMES.get(scope)
    if scope == "cmp":
        c = regional.compare(a, kv_ids or [], state["authorized"], profiles)
        title, sections = "Regional Analysis", [comparison(a, c)]
    elif scope == "kv:all":
        title, name = "Result of each KV", "All_KVs"
        sections = [one_kv(a, profiles[r["kv_id"]], r["kv_id"], sheet=f"{r['rank']} {r['short']}") for r in a["rankings"]]
    elif scope.startswith("kv:"):
        kid = int(scope[3:])
        if kid not in state["authorized"]:
            raise regional.RegionAuthorizationError("This KV is not mapped to your Regional Office.")
        s = one_kv(a, profiles.get(kid), kid, sheet="KV analysis")
        title, name, sections = "Result of a KV", s["title"], [s]
    elif scope == "all" or scope in SECTIONS:
        mx = regional.subject_matrix(a) if scope in ("all", "sb") else None
        make = {"ov": overview, "rk": rankings, "gr": groups, "sb": lambda x: subjects(x, mx), "hf": scores, "pr": priorities, "tb": method}
        title, sections = "Regional Analysis", [make[k](a) for k in (SECTIONS if scope == "all" else (scope,))]
        for s in sections[1:]:
            s["new_page"] = True
    else:
        raise ValueError("Unknown section.")
    year = str(a["exam_year"])
    lh = {"org": "KENDRIYA VIDYALAYA SANGATHAN", "office": f"REGIONAL OFFICE, {region_name.upper()}" if region_name else ""}
    lh.update(letterhead or {})
    region = re.sub(r"[^A-Z0-9]+", "_", (region_name or "REGION").upper()).strip("_")
    stem = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")[:60]
    return {"title": title, "context": f"{a['class_label']} · academic year {int(year) - 1}-{year[-2:]} · board examination {year}", "letterhead": lh, "sections": sections,
            "footer": f"{region_name + ' region · ' if region_name else ''}prepared on {datetime.date.today():%d-%m-%Y}",
            "stem": f"{year}_Regional_Analysis_{a['class_label'].replace(' ', '_')}_{stem}_(RO_{region})"}


def export(state, scope, fmt, **kw):
    """(file name, bytes) of the document as "xlsx" or "pdf"."""
    doc = build(state, scope, **kw)
    if fmt == "pdf":
        from core.doc_pdf import pdf_bytes
        return doc["stem"] + ".pdf", pdf_bytes(doc)
    if fmt == "xlsx":
        from core.doc_xlsx import xlsx_bytes
        return doc["stem"] + ".xlsx", xlsx_bytes(doc)
    raise ValueError("Unknown file type.")
