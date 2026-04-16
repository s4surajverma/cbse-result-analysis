"""
PI Calculation Logic - Ported from core/calculation.py
Supports both 2025 (file grades) and 2026 (derived grades) formats.
"""

GRADE_POINTS = {
    'A1': 8, 'A2': 7,
    'B1': 6, 'B2': 5,
    'C1': 4, 'C2': 3,
    'D1': 2, 'D2': 1,
    'E': 0, 'E1': 0, 'E2': 0,
    'AB': 0, 'ABST': 0,
    'FAIL': 0
}

# AI subject code (Artificial Intelligence) — excluded in "Best 5 excl AI"
AI_SUBJECT_CODE = '417'


def _get_grade_points(grade):
    g = str(grade).upper().strip()
    return GRADE_POINTS.get(g, 0)


def _get_marks_int(marks_val):
    """Safely convert marks to int, returns 0 for invalid values."""
    if isinstance(marks_val, (int, float)):
        return int(marks_val)
    if isinstance(marks_val, str) and marks_val.strip().isdigit():
        return int(marks_val.strip())
    return 0


def calculate_student_pi(student, class_level="CLASS_X"):
    new_student = student.copy()
    all_subjects = student.get('subjects', [])

    main_subjects = []
    for s in all_subjects:
        code_str = str(s.get('subject_code', '')).strip().zfill(3)
        try:
            code_int = int(code_str)
        except:
            code_int = 0

        is_main = True
        if class_level == "CLASS_X":
            if code_int >= 400:
                is_main = False
        else:
            if code_str == '048':
                is_main = False
            elif code_int >= 500:
                is_main = False

        if is_main:
            main_subjects.append(s)

    pi_subjects = main_subjects[:5] if main_subjects else all_subjects[:5]

    def _loc_get_points(grade):
        g_map = {'A1': 8, 'A2': 7, 'B1': 6, 'B2': 5, 'C1': 4, 'C2': 3, 'D1': 2, 'D2': 1, 'E': 0, 'AB': 0, 'ABST': 0}
        return g_map.get(str(grade).strip().upper(), 0)

    failures_indices = [
        i for i, s in enumerate(pi_subjects)
        if _loc_get_points(s.get('grade', '')) == 0 and s.get('grade', '').upper() == 'E'
    ]

    if failures_indices:
        pool = []
        for s in all_subjects:
            code_str = str(s.get('subject_code', '')).strip().zfill(3)
            try:
                code_int = int(code_str)
            except:
                code_int = 0
            if code_int in [500, 502, 503]:
                continue
            if s not in pi_subjects:
                pool.append(s)

        pool.sort(key=lambda x: _loc_get_points(x.get('grade', '')), reverse=True)

        for idx in failures_indices:
            if not pool:
                break
            candidate = pool[0]
            cand_grade = candidate.get('grade', '').upper()
            cand_pts = _loc_get_points(cand_grade)
            if cand_pts > 0 and cand_grade != 'E':
                pi_subjects[idx] = candidate
                pool.pop(0)

    total_points = sum(_loc_get_points(s.get('grade', '')) for s in pi_subjects)
    total_marks = 0
    for s in pi_subjects:
        m = s.get('marks', '0')
        if str(m).isdigit():
            val = int(m)
            if val <= 100:
                total_marks += val

    count = len(pi_subjects)
    pi_value = 0.0
    if count > 0:
        pi_value = (total_points / (count * 8)) * 100
        pi_value = round(pi_value, 2)

    new_student['pi_subjects'] = pi_subjects
    new_student['pi_value'] = pi_value
    new_student['total_marks'] = total_marks

    # ── NEW: Calculate percentage columns ──────────────────────────────
    all_marks = []
    marks_excl_ai = []
    for s in all_subjects:
        m = _get_marks_int(s.get('marks', 0))
        code = str(s.get('subject_code', '')).strip().zfill(3)
        if m > 0 and m <= 100:
            all_marks.append(m)
            if code != AI_SUBJECT_CODE:
                marks_excl_ai.append(m)

    # Percentage of ALL subjects (all 6 or however many exist)
    if all_marks:
        new_student['percentage_all_subjects'] = round(sum(all_marks) / (len(all_marks)) , 2)
        new_student['total_all_subjects'] = sum(all_marks)
    else:
        new_student['percentage_all_subjects'] = 0.0
        new_student['total_all_subjects'] = 0

    # Best 5 subjects (highest 5 marks from all)
    sorted_all = sorted(all_marks, reverse=True)
    if len(sorted_all) >= 5:
        best5_total = sum(sorted_all[:5])
        new_student['percentage_best_5'] = round(best5_total / 5, 2)
        new_student['total_best_5'] = best5_total
    elif sorted_all:
        new_student['percentage_best_5'] = round(sum(sorted_all) / len(sorted_all), 2)
        new_student['total_best_5'] = sum(sorted_all)
    else:
        new_student['percentage_best_5'] = 0.0
        new_student['total_best_5'] = 0

    # Best 5 subjects excluding AI (code 417)
    sorted_excl_ai = sorted(marks_excl_ai, reverse=True)
    if len(sorted_excl_ai) >= 5:
        best5_excl_total = sum(sorted_excl_ai[:5])
        new_student['percentage_best_5_excl_ai'] = round(best5_excl_total / 5, 2)
        new_student['total_best_5_excl_ai'] = best5_excl_total
    elif sorted_excl_ai:
        new_student['percentage_best_5_excl_ai'] = round(sum(sorted_excl_ai) / len(sorted_excl_ai), 2)
        new_student['total_best_5_excl_ai'] = sum(sorted_excl_ai)
    else:
        new_student['percentage_best_5_excl_ai'] = 0.0
        new_student['total_best_5_excl_ai'] = 0

    return new_student


def calculate_batch_pi(students, class_level="CLASS_X"):
    return [calculate_student_pi(s, class_level) for s in students]
