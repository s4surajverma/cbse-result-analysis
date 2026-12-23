"""
Entry point for the in-browser engine (called from static/js/engine.worker.js).

Every command takes a JSON string and returns a JSON string. Binary inputs
(uploaded files) arrive as paths in the engine's in-memory file system.
No command performs network I/O.
"""
import json

from core import local_engine

_COMMANDS = {}


def command(name):
    def deco(fn):
        _COMMANDS[name] = fn
        return fn
    return deco


def init(templates_dir):
    local_engine.get_env(templates_dir)


def _read(path):
    with open(path, "rb") as fh:
        return fh.read()


def dispatch(cmd, payload_json):
    fn = _COMMANDS.get(cmd)
    if fn is None:
        raise ValueError(f"Unknown engine command: {cmd}")
    args = json.loads(payload_json) if payload_json else {}
    return json.dumps(fn(args), default=str)


# ---------------------------------------------------------------------------
# Single-year analysis (existing pages and their former server APIs)
# ---------------------------------------------------------------------------

@command("render_page")
def _render_page(args):
    return local_engine.render_page(args["path"], args.get("query") or {}, args.get("workspace") or {})


@command("api")
def _api(args):
    form = dict(args.get("form") or {})
    if args.get("__path_file"):
        form["file"] = _read(args["__path_file"])
    return local_engine.handle_api(args["method"], args["path"], args.get("workspace") or {}, form)


# ---------------------------------------------------------------------------
# Gazette inspection (KV Results Library uploads)
# ---------------------------------------------------------------------------

@command("inspect_gazette")
def _inspect(args):
    from core.gazette import decode_bytes, inspect_gazette
    raw = _read(args["__path_file"])
    res = inspect_gazette(decode_bytes(raw), args.get("filename", ""), len(raw))
    return res


# ---------------------------------------------------------------------------
# KV historical comparison (KV's own locally stored academic years)
# ---------------------------------------------------------------------------

def _kv_comparison(args):
    from core import historical
    cls = args["class_level"]
    mode = args.get("calc_mode") or "main_5"
    datasets = args.get("datasets") or []
    if not 2 <= len(datasets) <= 5:
        raise ValueError("Select between two and five academic years to compare.")
    years = [d["exam_year"] for d in datasets]
    if len(set(years)) != len(years):
        raise ValueError("Each academic year can be selected only once.")
    if any(d.get("class_level") != cls for d in datasets):
        raise ValueError("All selected datasets must be for the same class.")
    summaries = [historical.summarize_year(d["students"], cls, d, mode) for d in datasets]
    return historical.compare_years(summaries, group_subjects=bool(args.get("group_subjects")), class_level=cls), cls, mode


@command("kv_history")
def _kv_history(args):
    comp, cls, mode = _kv_comparison(args)
    html = local_engine.render_fragment("local/kv_history.html", {
        "c": comp, "kv_name": args.get("kv_name", ""), "calc_mode": mode,
        "class_label": "Class X" if cls == "CLASS_X" else "Class XII",
    })
    return {"html": html, "labels": comp["labels"]}


@command("kv_history_export")
def _kv_history_export(args):
    import base64
    from core import history_excel
    comp, cls, mode = _kv_comparison(args)
    name, data = history_excel.kv_workbook(comp, args.get("kv_name", ""), "Class X" if cls == "CLASS_X" else "Class XII",
                                           mode, args.get("region_name", ""), args.get("format") or "xlsx")
    return {"file_b64": base64.b64encode(data).decode("ascii"), "filename": name}


# ---------------------------------------------------------------------------
# Regional Office historical comparison (one class, 2–5 years)
# ---------------------------------------------------------------------------

def _ro_history_comp(args):
    from core import ro_history
    return ro_history.compare(args["institutions"], args.get("datasets") or [], args["class_level"],
                              args.get("years") or [], args.get("region_name", ""),
                              group_subjects=bool(args.get("group_subjects")))


@command("ro_history")
def _ro_history(args):
    h = _ro_history_comp(args)
    return {"html": local_engine.render_fragment("local/ro_history.html", {"h": h}), "labels": h["labels"]}


def _letterhead(args):
    """The letterhead lines and signatories the RO has filled in (Result Reports); empty ones are left out."""
    lh = args.get("letterhead") or {}
    out = {k: str(lh.get(k) or "").strip()[:160] for k in ("org", "office", "address") if str(lh.get(k) or "").strip()}
    sig = [str(s).strip()[:80] for s in (lh.get("signatories") or []) if str(s).strip()]
    if sig:
        out["signatories"] = sig[:4]
    return out


@command("ro_history_export")
def _ro_history_export(args):
    import base64
    from core import history_excel
    h = _ro_history_comp(args)
    name, data = history_excel.ro_workbook(h, _letterhead(args), args.get("format") or "xlsx")
    return {"file_b64": base64.b64encode(data).decode("ascii"), "filename": name}


# ---------------------------------------------------------------------------
# Regional Office: file processing → institutional aggregates only
# ---------------------------------------------------------------------------

def _status_counts(studs):
    counts = {}
    for st in studs:
        k = str(st.get("result_status", "")).upper() or "UNKNOWN"
        counts[k] = counts.get(k, 0) + 1
    return counts


def _parse_gazette(args, field="file"):
    from core.gazette import decode_bytes, inspect_gazette
    raw = _read(args["__path_" + field])
    return inspect_gazette(decode_bytes(raw), args.get("filename", ""), len(raw))


@command("ro_process_file")
def _ro_process(args):
    """
    Validate a gazette and return per-school AGGREGATE profiles. Student records never leave this function.
    shift_maps: {school_code: {"map": {roll: 1|2}, "blank_as": 1|2|None}} — split those schools into
    Shift-1 / Shift-2 profiles (the mapping is used here only and not returned).
    """
    from core.gazette import split_by_school
    from core.institutional import build_profile
    from core.shift_mapping import split_students
    res = _parse_gazette(args)
    out = {k: res[k] for k in ("ok", "errors", "warnings", "class_level", "class_source", "exam_year",
                               "academic_year", "format_version", "footer_total")}
    out["schools"] = []
    if not res["ok"]:
        return out
    cls = args.get("class_level") or res["class_level"]
    if cls not in ("CLASS_X", "CLASS_XII"):
        out["ok"] = False
        out["errors"].append("Choose Class X or Class XII for this file.")
        return out
    out["class_level"] = cls
    groups = split_by_school(res["students"])
    shift_maps = args.get("shift_maps") or {}
    for s in res["schools"]:
        studs = groups.get(s["school_code"], [])
        meta = {"exam_year": res["exam_year"], "format_version": res["format_version"], "school_name": s["school_name"]}
        entry = {"school_code": s["school_code"], "school_name": s["school_name"], "count": len(studs),
                 "status_counts": _status_counts(studs), "profile": build_profile(studs, cls, meta),
                 "shift_report": None, "parts": []}
        sm = shift_maps.get(s["school_code"])
        if sm:
            parts, report = split_students(studs, {str(k): v for k, v in (sm.get("map") or {}).items()}, sm.get("blank_as"))
            entry["shift_report"] = report
            if not (report.get("error") or report.get("needs_blank") or report.get("single")):
                for sh in (1, 2):
                    entry["parts"].append({"shift": sh, "count": len(parts[sh]), "status_counts": _status_counts(parts[sh]),
                                           "profile": build_profile(parts[sh], cls, meta)})
        out["schools"].append(entry)
    return out


@command("ro_shift_templates")
def _ro_shift_templates(args):
    """
    Shift-mapping workbooks for the KVs to fill. items: [{field, school_code, class_level}], one staged
    gazette file per field. One workbook, or a .zip when several are requested.
    """
    import base64
    from core.gazette import split_by_school
    from core.report_xlsx import zip_bytes
    from core.shift_mapping import build_template, template_filename
    files = []
    for it in args.get("items") or []:
        res = _parse_gazette(args, it["field"])
        if not res["ok"]:
            raise ValueError("The result file could not be read again: " + "; ".join(res["errors"][:2]))
        cls = it.get("class_level") or res["class_level"]
        code = str(it.get("school_code") or "")
        studs = split_by_school(res["students"]).get(code)
        if not studs:
            raise ValueError(f"CBSE School Code {code} was not found in the result file.")
        name = next((s["school_name"] for s in res["schools"] if s["school_code"] == code), "")
        files.append((template_filename(code, cls, res["exam_year"]),
                      build_template(studs, code, name, cls, res["exam_year"])))
    if not files:
        raise ValueError("Choose at least one school.")
    if len(files) == 1:
        name, data = files[0]
    else:
        name, data = "Shift_Mapping_files.zip", zip_bytes(files)
    return {"file_b64": base64.b64encode(data).decode("ascii"), "filename": name, "count": len(files)}


@command("ro_read_shift_map")
def _ro_read_shift_map(args):
    """Read a returned shift-mapping workbook: school details (when present) and roll → shift entries."""
    from core.shift_mapping import read_mapping
    return read_mapping(_read(args["__path_file"]))


_RO_CACHE = {}


def _ro_state(args):
    from core import regional
    key = args.get("cache_key")
    if key and key in _RO_CACHE and not args.get("datasets"):
        return _RO_CACHE[key]
    if args.get("datasets") is None:
        raise LookupError("RO_CACHE_MISS")
    a = regional.analyze(args["institutions"], args["datasets"], args["class_level"], args["exam_year"])
    state = {"analysis": a, "profiles": {int(d["kv"]["id"]): d["profile"] for d in args["datasets"]},
             "authorized": [int(i["id"]) for i in args["institutions"]]}
    if key:
        if len(_RO_CACHE) >= 4:
            _RO_CACHE.pop(next(iter(_RO_CACHE)))
        _RO_CACHE[key] = state
    return state


@command("ro_analyze")
def _ro_analyze(args):
    from core import regional
    st = _ro_state(args)
    a = st["analysis"]
    html = local_engine.render_fragment("local/ro_analysis.html", {
        "a": a, "mx": regional.subject_matrix(a), "region_name": args.get("region_name", "")})
    return {"html": html, "coverage": a["coverage"], "count": len(a["rankings"])}


@command("ro_kv_detail")
def _ro_kv_detail(args):
    from core import regional
    st = _ro_state(args)
    kid = int(args["kv_id"])
    if kid not in st["authorized"]:
        raise regional.RegionAuthorizationError("This KV is not mapped to your Regional Office.")
    d = regional.kv_detail(st["analysis"], kid, st["profiles"][kid])
    html = local_engine.render_fragment("local/ro_kv_detail.html", {"d": d, "a": st["analysis"]})
    return {"html": html}


@command("ro_analysis_export")
def _ro_analysis_export(args):
    """One section, one KV, a comparison or everything of the regional analysis as Excel or PDF."""
    import base64
    from core import ro_analysis_export
    st = _ro_state(args)
    name, data = ro_analysis_export.export(st, str(args["scope"]), args.get("format"), kv_ids=args.get("kv_ids"),
                                           region_name=str(args.get("region_name") or ""), letterhead=_letterhead(args))
    return {"file_b64": base64.b64encode(data).decode("ascii"), "filename": name}


@command("ro_compare")
def _ro_compare(args):
    from core import regional
    st = _ro_state(args)
    c = regional.compare(st["analysis"], args.get("kv_ids") or [], st["authorized"], st["profiles"])
    html = local_engine.render_fragment("local/ro_compare.html", {"c": c, "a": st["analysis"]})
    return {"html": html, "count": c["count"]}


# ---------------------------------------------------------------------------
# Regional Office: result reports (one academic year, both classes)
# ---------------------------------------------------------------------------

_REPORT_CACHE = {}


def _report_state(args):
    from core import ro_reports
    key = args.get("cache_key")
    if key and key in _REPORT_CACHE and args.get("datasets") is None:
        return _REPORT_CACHE[key]
    if args.get("datasets") is None:
        raise LookupError("RO_CACHE_MISS")
    rep = ro_reports.build_year_report(args["institutions"], args["datasets"], args["exam_year"],
                                       args.get("region_name", ""), history=args.get("history") or [])
    if key:
        if len(_REPORT_CACHE) >= 3:
            _REPORT_CACHE.pop(next(iter(_REPORT_CACHE)))
        _REPORT_CACHE[key] = rep
    return rep


def _with_letterhead(rep, lh):
    """Copy of the report with the RO's letterhead settings (address, office line, signatories)."""
    out = dict(rep)
    merged = dict(rep["letterhead"])
    for k in ("org", "office", "address"):
        v = str((lh or {}).get(k) or "").strip()
        if v:
            merged[k] = v[:160]
    sig = [str(s).strip()[:80] for s in ((lh or {}).get("signatories") or []) if str(s).strip()]
    if sig:
        merged["signatories"] = sig[:4]
    out["letterhead"] = merged
    return out


@command("ro_report_view")
def _ro_report_view(args):
    rep = _report_state(args)
    available = {k: bool(v) for k, v in rep["classes"].items()}
    cls = args.get("class_level")
    if not available.get(cls):
        cls = "CLASS_X" if available["CLASS_X"] else "CLASS_XII"
    c = rep["classes"].get(cls)
    html = local_engine.render_fragment("local/ro_reports.html", {"r": rep, "c": c}) if c else ""
    return {"html": html, "available": available, "class_level": cls,
            "counts": {k: (len(v["kvs"]) if v else 0) for k, v in rep["classes"].items()}}


@command("ro_report_subject")
def _ro_report_subject(args):
    rep = _report_state(args)
    c = rep["classes"].get(args.get("class_level"))
    s = next((x for x in (c or {}).get("subjects", []) if x["code"] == str(args.get("code"))), None)
    if not s:
        raise ValueError("This subject has no candidates in the selected class and year.")
    return {"html": local_engine.render_fragment("local/ro_report_subject.html", {"r": rep, "c": c, "s": s})}


@command("ro_report_export")
def _ro_report_export(args):
    """One of the reports A – G (which) or one section of the page (section, and code for one subject) as Excel or PDF."""
    import base64
    from core import ro_excel
    rep, fmt = _with_letterhead(_report_state(args), args.get("letterhead")), args.get("format") or "xlsx"
    if args.get("section"):
        name, data = ro_excel.section_file(rep, args.get("class_level"), args["section"], fmt, args.get("code"))
    else:
        name, data = ro_excel.report_files(rep, args.get("which"), fmt)
    return {"file_b64": base64.b64encode(data).decode("ascii"), "filename": name}


@command("zip_export")
def _zip_export(args):
    """Files made before, together in one .zip; a name may start with a folder."""
    import base64
    from core.report_xlsx import zip_bytes
    data = zip_bytes([(str(f["name"]), base64.b64decode(f["file_b64"])) for f in args["files"]])
    return {"file_b64": base64.b64encode(data).decode("ascii"), "filename": str(args["filename"])}


@command("ro_year_overview")
def _ro_year_overview(args):
    """Headline figures for Class X and Class XII of ONE academic year, each computed separately."""
    from core import regional
    out = {}
    for cls in ("CLASS_X", "CLASS_XII"):
        ds = [d for d in args.get("datasets") or [] if d.get("class_level") == cls]
        a = regional.analyze(args["institutions"], ds, cls, args["exam_year"])
        R = a["region"]
        out[cls] = {"with_data": a["coverage"]["with_data"], "total": a["coverage"]["total_kvs"],
                    "coverage_pct": a["coverage"]["pct"], "appeared": R["appeared"], "pi": R["pi"],
                    "pass_pct": R["pass_pct"], "n90": R["n90"], "p90": R["p90"],
                    "not_cleared_rate": R["not_cleared_rate"]}
    return out
