"""
Historical comparison for a Regional Office — one class, two to five
academic years, computed on the RO's device from the stored KV profiles.

Every academic year is analysed independently with exactly the rules of the
single-year regional analysis (core/regional.select_datasets and the
definitions in core/result_figures.py); only the yearly results are compared.
Coverage can differ between years (a KV may have no data stored for a year),
so every regional figure is shown with the number of KVs behind it.
"""
from core import result_figures as RF
from core.historical import _trend, family_map
from core.regional import select_datasets

SMALL_COHORT = 15          # KV movements are listed only for KVs with at least this many appeared
CHANGE_POINTS = 2.0        # PI change treated as improvement / decline


def _r(v):
    return round(v, 2) if v is not None else None


def _delta(a, b):
    return None if a is None or b is None else round(b - a, 2)


def _subjects_of(profile, fmap):
    """{key: {"name", "codes", B/G/T stats}} for one KV profile, optionally merged into subject families."""
    out = {}
    for code, blk in (profile.get("subject_blocks") or {}).items():
        key, name = fmap.get(code, (code, blk["subject"]))
        e = out.setdefault(key, {"name": name, "codes": set(), **{k: RF.empty_subject_stats() for k in RF.GENDERS}})
        e["codes"].add(code)
        for k in RF.GENDERS:
            e[k] = RF.merge_subject_stats(e[k], blk.get(k))
    return out


def compare(institutions, datasets, class_level, years, region_name="", group_subjects=False):
    years = sorted({str(y) for y in years}, key=int)
    if not 2 <= len(years) <= 5:
        raise ValueError("Select between two and five academic years to compare.")
    inst_by_id = {int(i["id"]): i for i in institutions}
    fmap = family_map(class_level) if group_subjects else {}

    per_year = []
    for y in years:
        included, excluded = select_datasets(institutions, datasets, class_level, y)
        by_kv = {int(d["kv"]["id"]): d for d in included}
        region = RF.block_figures(RF.merge_blocks([d["profile"]["overall"] for d in included]))
        kv_fig = {k: RF.figures(d["profile"]["overall"]["T"]) for k, d in by_kv.items()}
        ranked = sorted(kv_fig.items(), key=lambda kv: (-round(kv[1]["pi"], 2), inst_by_id[kv[0]].get("name", "")))
        ranks, prev, rank = {}, None, 0
        for i, (k, f) in enumerate(ranked, 1):
            if round(f["pi"], 2) != prev:
                rank, prev = i, round(f["pi"], 2)
            ranks[k] = rank
        subj = {}
        for d in included:
            for key, e in _subjects_of(d["profile"], fmap).items():
                a = subj.setdefault(key, {"name": e["name"], "codes": set(), "kvs": 0,
                                          **{k: RF.empty_subject_stats() for k in RF.GENDERS}})
                a["codes"] |= e["codes"]
                a["kvs"] += 1
                for k in RF.GENDERS:
                    a[k] = RF.merge_subject_stats(a[k], e[k])
        streams = {}
        for name in RF.STREAMS:
            blks = [(d["profile"].get("streams") or {}).get(name) for d in included]
            blks = [b for b in blks if b and b.get("T", {}).get("appeared")]
            if blks:
                streams[name] = dict(RF.block_figures(RF.merge_blocks(blks)), kvs=len(blks))
        T = region["T"]
        per_year.append({
            "exam_year": y, "kvs": len(included), "region": region, "kv_fig": kv_fig, "ranks": ranks,
            "kvs_100": sum(1 for f in kv_fig.values() if f["pass_pct"] >= 100),
            "all_a1": sum(int(d["profile"]["totals"].get("all_a1", 0) or 0) for d in included),
            "subjects": {k: dict(v, fig=RF.subject_figures(v["T"]), codes=sorted(v["codes"])) for k, v in subj.items()},
            "streams": streams, "excluded": [e for e in excluded if "different academic year" not in e["reason"]],
            "formats": sorted({d["profile"].get("format_version") or "" for d in included} - {""}),
            "grade_share": {g: RF.pct(T["grades"][g], T["entries"]) for g in RF.GRADES},
        })
    if not any(p["kvs"] for p in per_year):
        raise ValueError("No valid data is stored for the selected years and class.")
    last, prev = per_year[-1], per_year[-2]

    # ---- region overview -----------------------------------------------------
    METRICS = [("kvs", "KVs with data", "count", True), ("registered", "Registered", "count", None),
               ("appeared", "Appeared", "count", None), ("passed", "Passed", "count", True),
               ("comp", "Compartment", "count", False), ("fail", "Fail (E.R.)", "count", False),
               ("pass_pct", "Pass % (Pass ÷ Appeared)", "pct", True), ("pass_incl_comp_pct", "Pass % incl. Comp", "pct", True),
               ("pi", "Performance Index (PI)", "num", True), ("avg_pct", "Average %", "pct", True),
               ("n90", "Students ≥ 90%", "count", True), ("p90", "Share ≥ 90%", "pct", True),
               ("n95", "Students ≥ 95%", "count", True), ("kvs_100", "KVs with 100% result", "count", True),
               ("all_a1", "All-A1 students", "count", True)]
    overview = []
    for key, label, kind, hib in METRICS:
        vals = [(p[key] if key in ("kvs", "kvs_100", "all_a1") else p["region"]["T"][key]) if p["kvs"] else None for p in per_year]
        overview.append({"key": key, "label": label, "kind": kind, "values": vals, "invert": hib is False,
                         "d_prev": _delta(vals[-2], vals[-1]), "d_first": _delta(vals[0], vals[-1]), "trend": _trend(vals)})

    # ---- KV-wise matrix -------------------------------------------------------
    kv_ids = sorted({k for p in per_year for k in p["kv_fig"]}, key=lambda k: inst_by_id[k].get("name", "").upper())
    kv_rows = []
    for k in kv_ids:
        inst = inst_by_id[k]
        cells = []
        for p in per_year:
            f = p["kv_fig"].get(k)
            cells.append({"pi": f["pi"], "pass_pct": f["pass_pct"], "appeared": f["appeared"], "n90": f["n90"],
                          "rank": p["ranks"][k], "of": p["kvs"]} if f else None)
        pis = [c["pi"] if c else None for c in cells]
        cl, cp = cells[-1], cells[-2]
        d_pi = _delta(cp["pi"], cl["pi"]) if (cl and cp) else None
        d_rank = (cp["rank"] - cl["rank"]) if (cl and cp) else None
        kv_rows.append({"kv_id": k, "name": inst.get("name", ""), "kv_code": inst.get("kv_code", ""), "cells": cells,
                        "d_pi": d_pi, "d_pass": _delta(cp["pass_pct"], cl["pass_pct"]) if (cl and cp) else None,
                        "d_rank": d_rank, "trend": _trend(pis), "years_with_data": sum(1 for c in cells if c),
                        "status": ("improved" if d_pi is not None and d_pi >= CHANGE_POINTS else
                                   "declined" if d_pi is not None and d_pi <= -CHANGE_POINTS else
                                   "stable" if d_pi is not None else "n/a"),
                        "always_100": all(c and c["pass_pct"] >= 100 for c in cells),
                        "small": bool(cl and cl["appeared"] < SMALL_COHORT)})

    # ---- subject-wise ---------------------------------------------------------
    keys = sorted({k for p in per_year for k in p["subjects"]},
                  key=lambda k: (-sum(1 for p in per_year if k in p["subjects"]),
                                 -max((p["subjects"][k]["fig"]["appeared"] for p in per_year if k in p["subjects"]), default=0), k))
    subjects = []
    for i, k in enumerate(keys):
        cells = [p["subjects"].get(k) for p in per_year]
        name = next(c["name"] for c in cells if c)
        figs = [c["fig"] if c else None for c in cells]
        pis = [f["pi"] if f else None for f in figs]
        fl, fp = figs[-1], figs[-2]
        codes = sorted({x for c in cells if c for x in c["codes"]})
        subjects.append({"key": k, "slug": f"r{i}", "name": name, "code": " / ".join(codes), "figs": figs,
                         "kvs": [c["kvs"] if c else None for c in cells], "pis": pis,
                         "d_pi": _delta(fp["pi"], fl["pi"]) if (fl and fp) else None,
                         "d_pass": _delta(fp["pass_pct"], fl["pass_pct"]) if (fl and fp) else None,
                         "trend": _trend(pis), "grouped": k.startswith("F:")})

    streams = []
    for name in RF.STREAMS:
        cells = [p["streams"].get(name) for p in per_year]
        if any(cells):
            streams.append({"name": name, "cells": cells})

    # ---- observations ---------------------------------------------------------
    obs, review = [], []
    lr, pr_ = last["region"]["T"], prev["region"]["T"]
    span = f"{prev['exam_year']} → {last['exam_year']}"
    if last["kvs"] and prev["kvs"]:
        obs.append(f"Regional PI moved from {pr_['pi']:g} to {lr['pi']:g} ({_delta(pr_['pi'], lr['pi']):+g} points, {span}); "
                   f"pass % from {pr_['pass_pct']:g}% to {lr['pass_pct']:g}%.")
        obs.append(f"KVs with 100% result: {prev['kvs_100']} of {prev['kvs']} in {prev['exam_year']} and "
                   f"{last['kvs_100']} of {last['kvs']} in {last['exam_year']}.")
        obs.append(f"Students scoring 90% or more: {pr_['n90']} ({pr_['p90']:g}% of appeared) in {prev['exam_year']} and "
                   f"{lr['n90']} ({lr['p90']:g}%) in {last['exam_year']}.")
    cov = [p["kvs"] for p in per_year]
    if len(set(cov)) > 1:
        obs.append("The number of KVs with stored data differs between years (" +
                   ", ".join(f"{p['exam_year']}: {p['kvs']}" for p in per_year) +
                   "); regional figures of different years therefore cover different sets of KVs.")
    movers = [r for r in kv_rows if r["d_pi"] is not None and not r["small"]]
    up = sorted([r for r in movers if r["d_pi"] > 0], key=lambda r: -r["d_pi"])[:5]
    down = sorted([r for r in movers if r["d_pi"] < 0], key=lambda r: r["d_pi"])[:5]
    if up:
        obs.append("Largest KV PI gains (" + span + "): " + ", ".join(f"{r['name']} ({r['d_pi']:+g})" for r in up) + ".")
    if down:
        review.append("Largest KV PI declines (" + span + "): " + ", ".join(f"{r['name']} ({r['d_pi']:+g})" for r in down) + ".")
    if len(per_year) >= 3:
        falling = [r for r in kv_rows if r["trend"] == "falling" and r["years_with_data"] >= 3]
        rising = [r for r in kv_rows if r["trend"] == "rising" and r["years_with_data"] >= 3]
        if rising:
            obs.append(f"PI rose in every consecutive year for {len(rising)} KV(s): " + ", ".join(r["name"] for r in rising[:8]) +
                       ("…" if len(rising) > 8 else "") + ".")
        if falling:
            review.append(f"PI fell in every consecutive year for {len(falling)} KV(s): " + ", ".join(r["name"] for r in falling[:8]) +
                          ("…" if len(falling) > 8 else "") + ".")
    always = [r for r in kv_rows if r["always_100"]]
    if always:
        obs.append(f"{len(always)} KV(s) had a 100% result in every selected year: " + ", ".join(r["name"] for r in always[:10]) +
                   ("…" if len(always) > 10 else "") + ".")
    sub_down = sorted([s for s in subjects if s["d_pi"] is not None and s["d_pi"] <= -CHANGE_POINTS and s["figs"][-1]["appeared"] >= 30],
                      key=lambda s: s["d_pi"])[:5]
    sub_up = sorted([s for s in subjects if s["d_pi"] is not None and s["d_pi"] >= CHANGE_POINTS and s["figs"][-1]["appeared"] >= 30],
                    key=lambda s: -s["d_pi"])[:5]
    if sub_up:
        obs.append("Regional subject PI improved most in: " + ", ".join(f"{s['name']} ({s['d_pi']:+g})" for s in sub_up) + ".")
    if sub_down:
        review.append("Regional subject PI declined most in: " + ", ".join(f"{s['name']} ({s['d_pi']:+g})" for s in sub_down) + ".")

    formats = sorted({f for p in per_year for f in p["formats"]})
    return {
        "class_level": class_level, "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
        "region_name": region_name, "region_label": f"KVS RO {region_name.upper()}".strip() if region_name else "REGION",
        "labels": years, "years": per_year, "overview": overview, "kv_rows": kv_rows, "subjects": subjects,
        "streams": streams, "observations": obs, "review": review, "grouped": bool(group_subjects),
        "mixed_grading": len(formats) > 1, "total_kvs": len(institutions),
        "grades": RF.GRADES, "bands": RF.BANDS, "band_labels": RF.BAND_LABELS,
        "thresholds": {"change": CHANGE_POINTS, "small": SMALL_COHORT},
    }
