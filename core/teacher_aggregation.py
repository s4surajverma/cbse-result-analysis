"""
Teacher-wise Aggregation Engine (web version).
Uses SQLAlchemy to query teacher & mapping data, then aggregates results.
"""
from core.subject_master import get_subject_name

WEIGHTS = {"A1": 8, "A2": 7, "B1": 6, "B2": 5, "C1": 4, "C2": 3, "D1": 2, "D2": 1, "E": 0}
FAIL_GRADES = {"E", "COMP", "ER", "FAIL", "F", "AB"}


def _empty_stats():
    return {
        "appeared": 0, "passed": 0, "comp": 0, "fail": 0,
        "gp_sum": 0,
        "grades": {g: 0 for g in WEIGHTS},
        "buckets": {"90-100": 0, "75-89.9": 0, "60-74.9": 0, "45-59.9": 0, "33-44.9": 0},
    }


def _empty_gender_block():
    return {"Boys": _empty_stats(), "Girls": _empty_stats(), "Total": _empty_stats()}


def _update_stats(stats, grade, marks):
    stats["appeared"] += 1
    grade_upper = grade.upper().strip() if grade else ""
    is_passed = grade_upper not in FAIL_GRADES and grade_upper != ""
    if is_passed:
        stats["passed"] += 1
    elif "COMP" in grade_upper:
        stats["comp"] += 1
    else:
        stats["fail"] += 1
    stats["gp_sum"] += WEIGHTS.get(grade_upper, 0)
    if grade_upper in stats["grades"]:
        stats["grades"][grade_upper] += 1
    try:
        m = int(marks) if str(marks).strip().isdigit() else 0
    except (ValueError, TypeError):
        m = 0
    if m >= 90:
        stats["buckets"]["90-100"] += 1
    elif m >= 75:
        stats["buckets"]["75-89.9"] += 1
    elif m >= 60:
        stats["buckets"]["60-74.9"] += 1
    elif m >= 45:
        stats["buckets"]["45-59.9"] += 1
    elif m >= 33:
        stats["buckets"]["33-44.9"] += 1


def _finalize_stats(stats):
    app = stats["appeared"]
    if app > 0:
        stats["pass_percentage"] = round((stats["passed"] / app) * 100, 2)
        stats["pi"] = round((stats["gp_sum"] / (app * 8)) * 100, 2)
    else:
        stats["pass_percentage"] = 0.0
        stats["pi"] = 0.0


def _gender_targets(block, gender):
    targets = [block["Total"]]
    g = gender.upper() if gender else "M"
    if g in ("M", "BOY", "MALE"):
        targets.append(block["Boys"])
    elif g in ("F", "GIRL", "FEMALE"):
        targets.append(block["Girls"])
    return targets


def aggregate_teacher_data(students_data, class_level, db):
    """
    Aggregate student results into per-teacher statistics.
    Uses SQLAlchemy session to query teacher & mapping data.
    """
    from models import Teacher, SubjectTeacherMapping

    if not students_data:
        return {}

    # Build mapping dict: (section, shift, subject_code) -> teacher_id
    mappings = db.query(SubjectTeacherMapping).filter(
        SubjectTeacherMapping.class_level == class_level
    ).all()
    mapping_dict = {}
    for m in mappings:
        key = (m.section, m.shift, m.subject_code)
        mapping_dict[key] = m.teacher_id

    if not mapping_dict:
        return {}

    # Build teacher info dict
    all_teachers = {t.id: t for t in db.query(Teacher).all()}

    teacher_data = {}

    def _ensure_teacher(tid):
        if tid not in teacher_data:
            t = all_teachers.get(tid)
            teacher_data[tid] = {
                "name": t.name if t else f"Unknown ({tid})",
                "designation": t.designation if t else "",
                "emp_code": t.emp_code if t else "",
                "overall": _empty_gender_block(),
                "subjects": {},
                "sections": {},
            }

    def _ensure_subject(tid, sub_code, sub_name):
        if sub_code not in teacher_data[tid]["subjects"]:
            teacher_data[tid]["subjects"][sub_code] = {
                "subject_name": sub_name, "subject_code": sub_code,
                **_empty_gender_block(),
            }

    def _ensure_section(tid, section):
        if section not in teacher_data[tid]["sections"]:
            teacher_data[tid]["sections"][section] = _empty_gender_block()

    for student in students_data:
        section = str(student.get("section", "A")).strip().upper()
        try:
            shift = int(student.get("shift", 1))
        except (ValueError, TypeError):
            shift = 1
        gender = student.get("gender", "M")

        for sub in student.get("subjects", []):
            sub_code = str(sub.get("subject_code", ""))
            grade = str(sub.get("grade", "")).strip()
            marks = sub.get("marks", 0)
            tid = mapping_dict.get((section, shift, sub_code))
            if not tid:
                continue  # Skip unmapped
            _ensure_teacher(tid)
            sub_name = sub.get("subject_name", "") or get_subject_name(class_level, sub_code)
            _ensure_subject(tid, sub_code, sub_name)
            _ensure_section(tid, section)

            for t in _gender_targets(teacher_data[tid]["overall"], gender):
                _update_stats(t, grade, marks)
            sub_block = teacher_data[tid]["subjects"][sub_code]
            for t in _gender_targets(sub_block, gender):
                _update_stats(t, grade, marks)
            for t in _gender_targets(teacher_data[tid]["sections"][section], gender):
                _update_stats(t, grade, marks)

    # Finalize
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
