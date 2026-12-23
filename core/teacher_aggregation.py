"""
Teacher-wise Aggregation Engine (web version).
Uses SQLAlchemy to query teacher & mapping data, then aggregates results.

Single source of truth: CBSE gazette text file.
The Excel import is used ONLY for mapping section/shift/gender onto students.
"""
from core.subject_master import get_subject_name

WEIGHTS = {"A1": 8, "A2": 7, "B1": 6, "B2": 5, "C1": 4, "C2": 3, "D": 2, "D1": 2, "D2": 1, "E": 0}  # D=legacy, D1/D2=standard (both 2025 CBSE-issued & 2026 KVS-clarification derived)
FAIL_GRADES = {"E", "COMP", "ER", "FAIL", "F"}

# Status / grade values that indicate an absent student (from CBSE gazette)
ABSENT_STATUSES = {"ABSENT", "AB", "ABST"}
ABSENT_GRADES   = {"AB", "ABST", "ABSENT"}


def _empty_stats():
    return {
        "registered": 0,
        "absent": 0,
        "appeared": 0,
        "passed": 0,
        "comp": 0,
        "fail": 0,
        "gp_sum": 0,
        "gp_count": 0,
        "max_marks": 0,
        "min_marks": 999,
        "total_marks_sum": 0,
        "grades": {g: 0 for g in WEIGHTS},
        "buckets": {
            "90-100": 0, "75-89.9": 0, "60-74.9": 0,
            "45-59.9": 0, "33-44.9": 0, "< 33": 0,
        },
    }


def _empty_gender_block():
    return {"Boys": _empty_stats(), "Girls": _empty_stats(), "Total": _empty_stats()}


def _update_stats(stats, grade, marks, result_status=""):
    """
    Update a stats bucket for one student/subject record.

    result_status comes from the CBSE gazette file (PASS, COMP, ABSENT, etc.).
    grade is the per-subject grade from the gazette.
    marks is the per-subject numeric marks from the gazette.
    """
    stats["registered"] += 1

    grade_upper  = grade.upper().strip() if grade else ""
    status_upper = result_status.upper().strip() if result_status else ""

    # --- Absent check (CBSE gazette result_status OR per-subject absent grade) ---
    is_absent = (status_upper in ABSENT_STATUSES) or (grade_upper in ABSENT_GRADES)
    if is_absent:
        stats["absent"] += 1
        return  # Absent students contribute only to registered + absent

    # --- Appeared student ---
    stats["appeared"] += 1

    # --- Marks tracking (do this before pass/fail to inform decision) ---
    try:
        m = int(marks) if str(marks).strip().isdigit() else 0
    except (ValueError, TypeError):
        m = 0

    has_marks = str(marks).strip().isdigit()

    # --- Pass/Fail/Comp determination ---
    # Subject-level fail: grade E OR marks < 33
    is_fail = (grade_upper == 'E') or (has_marks and m < 33)

    if "COMP" in grade_upper:
        stats["comp"] += 1
    elif is_fail:
        stats["fail"] += 1
    elif grade_upper != "":
        stats["passed"] += 1
    else:
        stats["fail"] += 1

    # Grade-point accumulation (for PI)
    if grade_upper in WEIGHTS:
        stats["gp_sum"]   += WEIGHTS[grade_upper]
        stats["gp_count"] += 1

    if grade_upper in stats["grades"]:
        stats["grades"][grade_upper] += 1

    # --- Marks stats ---
    if m > 0:
        if m > stats["max_marks"]:
            stats["max_marks"] = m
        if m < stats["min_marks"]:
            stats["min_marks"] = m
        stats["total_marks_sum"] += m

    # --- Percentage buckets (based on raw subject marks) ---
    if has_marks:
        if m >= 90:
            stats["buckets"]["90-100"]  += 1
        elif m >= 75:
            stats["buckets"]["75-89.9"] += 1
        elif m >= 60:
            stats["buckets"]["60-74.9"] += 1
        elif m >= 45:
            stats["buckets"]["45-59.9"] += 1
        elif m >= 33:
            stats["buckets"]["33-44.9"] += 1
        else:
            stats["buckets"]["< 33"]    += 1


def _finalize_stats(stats):
    app      = stats["appeared"]
    gp_count = stats.get("gp_count", 0)

    if app > 0:
        stats["pass_percentage"] = round((stats["passed"] / app) * 100, 2)
        stats["pi"]              = round((stats["gp_sum"] / (gp_count * 8)) * 100, 2) if gp_count > 0 else 0.0
        stats["avg_marks"]       = round(stats["total_marks_sum"] / app, 2)
    else:
        stats["pass_percentage"] = 0.0
        stats["pi"]              = 0.0
        stats["avg_marks"]       = 0.0

    # Reset sentinel min value when no marks were recorded
    if stats.get("min_marks") == 999:
        stats["min_marks"] = 0


def _gender_targets(block, gender):
    targets = [block["Total"]]
    g = gender.upper() if gender else "M"
    if g in ("M", "BOY", "MALE"):
        targets.append(block["Boys"])
    elif g in ("F", "GIRL", "FEMALE"):
        targets.append(block["Girls"])
    return targets


def teachers_by_class(mappings, class_level):
    """
    {(section, shift, subject_code): [teacher_id, …]} for one class.

    A section/subject can be shared by several teachers. The files do not say which
    student was taught by whom, so the full section is counted for each of them.
    """
    out = {}
    for m in mappings or []:
        if m.get("class_level") != class_level:
            continue
        key = (str(m.get("section") or "A").strip().upper(), m.get("shift") or 1, str(m.get("subject_code") or ""))
        ids = out.setdefault(key, [])
        if m.get("teacher_id") not in ids:
            ids.append(m.get("teacher_id"))
    return out


def shared_classes(mappings, teachers, class_level):
    """Section/subject combinations mapped to more than one teacher (shown as a notice)."""
    return [{"section": sec, "shift": shift, "subject_code": code,
             "subject": get_subject_name(class_level, code) or code,
             "teachers": [(teachers.get(t) or {}).get("name") or f"Unknown ({t})" for t in ids]}
            for (sec, shift, code), ids in sorted(teachers_by_class(mappings, class_level).items(), key=str)
            if len(ids) > 1]


def aggregate_teacher_data(students_data, class_level, session_mappings, session_teachers):
    """
    Aggregate student results into per-teacher statistics.

    Data source: students_data comes from the CBSE gazette file (parsed + PI-calculated).
    session_mappings / session_teachers come from the Excel import (mapping only).
    """
    if not students_data:
        return {}

    mapping_dict = teachers_by_class(session_mappings, class_level)

    if not mapping_dict:
        return {}

    all_teachers = session_teachers
    teacher_data = {}

    def _ensure_teacher(tid):
        if tid not in teacher_data:
            t = all_teachers.get(tid, {})
            teacher_data[tid] = {
                "name":        t.get("name") if t.get("name") else f"Unknown ({tid})",
                "designation": t.get("designation", ""),
                "emp_code":    t.get("emp_code", ""),
                "overall":     _empty_gender_block(),
                "subjects":    {},
                "sections":    {},
            }

    def _ensure_subject(tid, sub_code, sub_name):
        if sub_code not in teacher_data[tid]["subjects"]:
            teacher_data[tid]["subjects"][sub_code] = {
                "subject_name": sub_name,
                "subject_code": sub_code,
                **_empty_gender_block(),
            }

    def _ensure_section(tid, section):
        if section not in teacher_data[tid]["sections"]:
            teacher_data[tid]["sections"][section] = _empty_gender_block()

    for student in students_data:
        section = str(student.get("section", "A")).strip().upper()
        try:
            shift = int(student.get("shift") or 1)
        except (ValueError, TypeError):
            shift = 1
        gender        = student.get("gender", "M")
        result_status = str(student.get("result_status", "")).strip()

        for sub in student.get("subjects", []):
            sub_code = str(sub.get("subject_code", ""))
            grade    = str(sub.get("grade", "")).strip()
            marks    = sub.get("marks", 0)
            sub_name = sub.get("subject_name", "") or get_subject_name(class_level, sub_code)

            for tid in mapping_dict.get((section, shift, sub_code), ()):  # unmapped subjects are skipped
                _ensure_teacher(tid)
                _ensure_subject(tid, sub_code, sub_name)
                _ensure_section(tid, section)

                # Pass result_status so absent students are handled correctly
                for block in (teacher_data[tid]["overall"], teacher_data[tid]["subjects"][sub_code],
                              teacher_data[tid]["sections"][section]):
                    for t in _gender_targets(block, gender):
                        _update_stats(t, grade, marks, result_status)

    # Finalize all stat blocks
    for tid, tdata in teacher_data.items():
        for s in tdata["overall"].values():
            _finalize_stats(s)
        for sub_code, sub_data in tdata["subjects"].items():
            for cat in ("Boys", "Girls", "Total"):
                _finalize_stats(sub_data[cat])
        for sec_name, sec_data in tdata["sections"].items():
            for s in sec_data.values():
                _finalize_stats(s)
        tdata["sections_list"] = sorted(tdata["sections"].keys())
        tdata["subjects_list"] = sorted(
            [(code, sdata["subject_name"]) for code, sdata in tdata["subjects"].items()],
            key=lambda x: x[1],
        )

    return teacher_data
