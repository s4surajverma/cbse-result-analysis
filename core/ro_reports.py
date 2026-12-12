"""
Regional Office result reports for ONE academic year.

Builds, from the KV profiles stored on the RO's device, every table of the
standard regional result-analysis set:

  * Overview of all KVs — Class X and Class XII side by side
  * Overall result, grade-wise result and boys/girls statement per KV
    (overall and, for Class XII, per stream)
  * Subject-wise result of the region, subject-wise result per KV and
    subject-wise PI ranking of KVs
  * Toppers (≥ 90%), students with A1 in all subjects, subject toppers
  * Lists of KVs by pass percentage (100%, ≥ 90/80/70/60%), KVs with 100%
    in both classes
  * Pass % comparison with the two previous years (from data stored for
    those years)

All figures use the definitions in core/result_figures.py.
"""
import datetime

from core import result_figures as RF
from core.regional import select_datasets

CLASS_INFO = {
    "CLASS_X": {"label": "Class X", "exam": "AISSE", "roman": "X", "code": "10"},
    "CLASS_XII": {"label": "Class XII", "exam": "AISSCE", "roman": "XII", "code": "12"},
}
PASS_THRESHOLDS = (90, 80, 70, 60)


def academic_year(exam_year):
    y = int(exam_year)
    return f"{y - 1}-{y}"


def _name_key(name):
    return " ".join(str(name or "").upper().split())


def _kv_meta(inst):
    return {"kv_id": int(inst["id"]), "name": inst.get("name", ""), "kv_code": inst.get("kv_code", ""),
            "state": inst.get("state", "") or "", "agency": inst.get("sponsoring_agency", "") or ""}


def _class_report(institutions, datasets, class_level, exam_year, history):
    inst_by_id = {int(i["id"]): i for i in institutions}
    included, excluded = select_datasets(institutions, datasets, class_level, exam_year)
    if not included:
        return None, excluded
    included.sort(key=lambda d: _name_key(inst_by_id[int(d["kv"]["id"])].get("name")))
    info = CLASS_INFO[class_level]

    # ---- overall result per KV ---------------------------------------------
    kvs = []
    for d in included:
        p = d["profile"]
        row = _kv_meta(inst_by_id[int(d["kv"]["id"])])
        row["fig"] = RF.block_figures(p["overall"])
        kvs.append(row)
    for i, r in enumerate(kvs, 1):
        r["sl"] = i
    total = RF.block_figures(RF.merge_blocks([d["profile"]["overall"] for d in included]))

    # ---- streams (Class XII) ------------------------------------------------
    streams = []
    if class_level == "CLASS_XII":
        for name in RF.STREAMS:
            rows, blocks = [], []
            for d in included:
                blk = (d["profile"].get("streams") or {}).get(name)
                if blk and blk.get("T", {}).get("appeared"):
                    row = _kv_meta(inst_by_id[int(d["kv"]["id"])])
                    row["fig"] = RF.block_figures(blk)
                    rows.append(row)
                    blocks.append(blk)
            for i, r in enumerate(rows, 1):
                r["sl"] = i
            streams.append({"name": name, "kvs": rows,
                            "total": RF.block_figures(RF.merge_blocks(blocks)) if blocks else None})

    # ---- subjects -----------------------------------------------------------
    sub = {}
    for d in included:
        meta = _kv_meta(inst_by_id[int(d["kv"]["id"])])
        for code, s in (d["profile"].get("subject_blocks") or {}).items():
            a = sub.setdefault(code, {"code": code, "subject": s["subject"], "kv_rows": [],
                                      "merged": {k: RF.empty_subject_stats() for k in RF.GENDERS}})
            for k in RF.GENDERS:
                a["merged"][k] = RF.merge_subject_stats(a["merged"][k], s.get(k))
            a["kv_rows"].append(dict(meta, fig={k: RF.subject_figures(s.get(k)) for k in RF.GENDERS}))
    subjects = []
    for a in sub.values():
        tot = {k: RF.subject_figures(a["merged"][k]) for k in RF.GENDERS}
        if not tot["T"]["appeared"]:
            continue
        rows = a["kv_rows"]
        for i, r in enumerate(rows, 1):
            r["sl"] = i
        ranked = sorted([r for r in rows if r["fig"]["T"]["appeared"]],
                        key=lambda r: (-r["fig"]["T"]["pi"], _name_key(r["name"])))
        ranking = RF.competition_rank([dict(name=r["name"], kv_id=r["kv_id"], kv_code=r["kv_code"], pi=r["fig"]["T"]["pi"],
                                           fig=r["fig"]["T"]) for r in ranked], "pi")
        subjects.append({"code": a["code"], "subject": a["subject"], "total": tot, "kvs": rows, "ranking": ranking,
                         "label": f"{a['subject'].upper()} [{a['code']}]"})
    subjects.sort(key=lambda s: (-s["total"]["T"]["appeared"], s["code"]))

    # ---- honours lists ------------------------------------------------------
    toppers, all_a1, sub_top = [], [], {}
    for d in included:
        kvname = inst_by_id[int(d["kv"]["id"])].get("name", "")
        h = d["profile"].get("honours") or {}
        for p in h.get("ninety", []):
            toppers.append(dict(p, kv=kvname))
        for p in h.get("all_a1", []):
            all_a1.append(dict(p, kv=kvname))
        for code, t in (h.get("subject_top") or {}).items():
            cur = sub_top.get(code)
            if cur is None or t["marks"] > cur["marks"]:
                sub_top[code] = {"marks": t["marks"], "students": []}
                cur = sub_top[code]
            if t["marks"] == cur["marks"]:
                cur["students"] += [dict(s, kv=kvname) for s in t.get("students", [])]
    toppers.sort(key=lambda x: (-x.get("total", 0), _name_key(x.get("name"))))
    RF.competition_rank(toppers, "total")
    toppers_by_stream = {}
    if class_level == "CLASS_XII":
        for name in RF.STREAMS:
            lst = [dict(t) for t in toppers if t.get("stream") == name]
            toppers_by_stream[name] = RF.competition_rank(lst, "total")
    all_a1.sort(key=lambda x: (_name_key(x.get("name")), _name_key(x.get("kv"))))
    for i, x in enumerate(all_a1, 1):
        x["sl"] = i
    subj_names = {s["code"]: s["subject"] for s in subjects}
    subject_toppers = []
    for s in subjects:
        t = sub_top.get(s["code"])
        if t and t["students"]:
            studs = sorted(t["students"], key=lambda x: (_name_key(x.get("kv")), _name_key(x.get("name"))))
            subject_toppers.append({"code": s["code"], "subject": subj_names[s["code"]], "label": s["label"],
                                    "marks": t["marks"], "students": studs})

    # ---- lists by pass % ----------------------------------------------------
    def pass_list(pred):
        out = [r for r in kvs if pred(r["fig"]["T"]["pass_pct"])]
        return [dict(sl=i, name=r["name"], state=r["state"], kv_id=r["kv_id"], pass_pct=r["fig"]["T"]["pass_pct"],
                     appeared=r["fig"]["T"]["appeared"]) for i, r in enumerate(out, 1)]
    lists = {"100": pass_list(lambda v: v >= 100)}
    for t in PASS_THRESHOLDS:
        lists[str(t)] = pass_list(lambda v, t=t: v >= t)

    # ---- comparison with previous two years ---------------------------------
    years = [str(int(exam_year) - 2), str(int(exam_year) - 1), str(exam_year)]
    per_year = {}
    for y in years[:2]:
        inc, _ = select_datasets(institutions, history or [], class_level, y)
        per_year[y] = {int(d["kv"]["id"]): d for d in inc}
    per_year[years[2]] = {int(d["kv"]["id"]): d for d in included}
    comp_rows = []
    for r in kvs:
        vals = []
        for y in years:
            d = per_year[y].get(r["kv_id"])
            vals.append(RF.figures(d["profile"]["overall"]["T"])["pass_pct"] if d else None)
        comp_rows.append({"sl": r["sl"], "name": r["name"], "values": vals})
    comp_region, comp_100, comp_kvs = [], [], []
    for y in years:
        ds = list(per_year[y].values())
        if ds:
            comp_region.append(RF.figures(RF.merge_blocks([d["profile"]["overall"] for d in ds])["T"])["pass_pct"])
            comp_100.append(sum(1 for d in ds if RF.figures(d["profile"]["overall"]["T"])["pass_pct"] >= 100))
        else:
            comp_region.append(None)
            comp_100.append(None)
        comp_kvs.append(len(ds))
    comparison = {"years": years, "rows": comp_rows, "region": comp_region, "kvs_100": comp_100, "kvs_with_data": comp_kvs}

    covered = {int(d["kv"]["id"]) for d in included}
    missing = sorted([i for i in institutions if int(i["id"]) not in covered], key=lambda i: _name_key(i.get("name")))
    return {
        "class_level": class_level, **info,
        "kvs": kvs, "total": total, "streams": streams, "subjects": subjects,
        "toppers": toppers, "toppers_by_stream": toppers_by_stream, "all_a1": all_a1,
        "subject_toppers": subject_toppers, "lists": lists, "comparison": comparison,
        "coverage": {"total_kvs": len(institutions), "with_data": len(included),
                     "missing": [{"name": i.get("name", ""), "kv_code": i.get("kv_code", "")} for i in missing]},
        "excluded": [e for e in excluded if "different academic year" not in e["reason"]],
        "formats": sorted({d["profile"].get("format_version") or "" for d in included} - {""}),
    }, excluded


def build_year_report(institutions, datasets, exam_year, region_name="", history=None, letterhead=None):
    """
    datasets: stored RO records of the selected year (both classes).
    history:  stored RO records of earlier years (used only for the 3-year
              pass % comparison and the count of KVs with 100% result).
    """
    exam_year = str(exam_year)
    classes = {}
    for cls in ("CLASS_X", "CLASS_XII"):
        rep, _ = _class_report(institutions, datasets, cls, exam_year, history)
        classes[cls] = rep

    # Overview (Class X and XII side by side) — every KV with data in either class
    rows = {}
    for cls, rep in classes.items():
        if not rep:
            continue
        for r in rep["kvs"]:
            row = rows.setdefault(r["kv_id"], {"name": r["name"], "kv_code": r["kv_code"], "state": r["state"],
                                               "CLASS_X": None, "CLASS_XII": None})
            row[cls] = r["fig"]["T"]
    overview = sorted(rows.values(), key=lambda r: _name_key(r["name"]))
    for i, r in enumerate(overview, 1):
        r["sl"] = i
    overview_total = {cls: (rep["total"]["T"] if rep else None) for cls, rep in classes.items()}

    both_100 = []
    if classes["CLASS_X"] and classes["CLASS_XII"]:
        x100 = {r["kv_id"] for r in classes["CLASS_X"]["lists"]["100"]}
        for r in classes["CLASS_XII"]["lists"]["100"]:
            if r["kv_id"] in x100:
                both_100.append({"sl": len(both_100) + 1, "name": r["name"], "state": r["state"]})

    lh = dict(letterhead or {})
    lh.setdefault("org", "KENDRIYA VIDYALAYA SANGATHAN")
    lh.setdefault("office", f"REGIONAL OFFICE {region_name.upper()}".strip() if region_name else "REGIONAL OFFICE")
    lh.setdefault("address", "")
    lh.setdefault("signatories", ["Assistant Commissioner", "Deputy Commissioner"])
    return {
        "exam_year": exam_year, "academic_year": academic_year(exam_year), "region_name": region_name,
        "region_label": f"KVS RO {region_name.upper()}".strip() if region_name else "REGION",
        "classes": classes, "overview": overview, "overview_total": overview_total, "both_100": both_100,
        "letterhead": lh, "generated_on": datetime.date.today().strftime("%d-%m-%Y"),
        "grades": RF.GRADES, "bands": RF.BANDS, "band_labels": RF.BAND_LABELS, "streams": RF.STREAMS,
    }
