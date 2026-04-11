"""
PI Calculation Logic - Ported from core/calculation.py
"""

GRADE_POINTS = {
    'A1': 8, 'A2': 7,
    'B1': 6, 'B2': 5,
    'C1': 4, 'C2': 3,
    'D1': 2, 'D2': 1,
    'E': 0, 'E1': 0, 'E2': 0,
    'AB': 0,
    'FAIL': 0
}


def _get_grade_points(grade):
    g = str(grade).upper().strip()
    return GRADE_POINTS.get(g, 0)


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
        g_map = {'A1': 8, 'A2': 7, 'B1': 6, 'B2': 5, 'C1': 4, 'C2': 3, 'D1': 2, 'D2': 1, 'E': 0, 'AB': 0}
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

    return new_student


def calculate_batch_pi(students, class_level="CLASS_X"):
    return [calculate_student_pi(s, class_level) for s in students]
