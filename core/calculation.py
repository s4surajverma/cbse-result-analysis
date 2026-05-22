"""
PI Calculation Logic - Ported from core/calculation.py
Supports both 2025 (file grades) and 2026 (derived grades) formats.
"""

GRADE_POINTS = {
    'A1': 8, 'A2': 7,
    'B1': 6, 'B2': 5,
    'C1': 4, 'C2': 3,
    'D': 2,             # Legacy single-D grade (kept for backward compatibility)
    'D1': 2, 'D2': 1,  # D1/D2: used in both 2025 (CBSE-issued) and 2026 (derived per KVS clarification)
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


def calculate_student_pi(student, class_level="CLASS_X", calc_mode="main_5"):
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
        
        # Ensure only up to 5 subjects can be classified as main subjects
        if len(main_subjects) >= 5:
            is_main = False

        if is_main:
            main_subjects.append(s)
            
    # Helper to rank subjects (by marks descending)
    def rank_subjects(subs):
        return sorted(subs, key=lambda x: _get_marks_int(x.get('marks', 0)), reverse=True)

    def _loc_get_points(grade):
        g_map = {
            'A1': 8, 'A2': 7, 'B1': 6, 'B2': 5, 'C1': 4, 'C2': 3,
            'D': 2,            # Legacy single-D (backward compat)
            'D1': 2, 'D2': 1, # Standard: both CBSE-issued and KVS-clarification derived
            'E': 0, 'AB': 0, 'ABST': 0
        }
        return g_map.get(str(grade).strip().upper(), 0)

    # Determine base subjects for calculation
    if calc_mode == "all":
        pi_subjects = list(all_subjects)
    elif calc_mode == "best_5":
        valid_subs = [s for s in all_subjects if _get_marks_int(s.get('marks', 0)) > 0]
        pi_subjects = rank_subjects(valid_subs)[:5] if valid_subs else all_subjects[:5]
    elif calc_mode.startswith("best_5_excl_"):
        excl_code = str(calc_mode.replace("best_5_excl_", "")).strip().zfill(3)
        valid_subs = [s for s in all_subjects if _get_marks_int(s.get('marks', 0)) > 0 and str(s.get('subject_code', '')).strip().zfill(3) != excl_code]
        pi_subjects = rank_subjects(valid_subs)[:5] if valid_subs else all_subjects[:5]
    else:
        # Default: main_5
        pi_subjects = main_subjects[:5] if main_subjects else all_subjects[:5]
        
        # Original main_5 failure replacement logic
        failures_indices = [
            i for i, s in enumerate(pi_subjects)
            if _loc_get_points(s.get('grade', '')) == 0 and s.get('grade', '').upper() == 'E'
        ]

        if failures_indices:
            pool = []
            for s in all_subjects:
                code_str = str(s.get('subject_code', '')).strip().zfill(3)
                try: code_int = int(code_str)
                except: code_int = 0
                
                if code_int in [500, 502, 503]:
                    continue
                if s not in pi_subjects:
                    pool.append(s)

            pool.sort(key=lambda x: _loc_get_points(x.get('grade', '')), reverse=True)

            for idx in failures_indices:
                if not pool: break
                candidate = pool[0]
                cand_grade = candidate.get('grade', '').upper()
                cand_pts = _loc_get_points(cand_grade)
                if cand_pts > 0 and cand_grade != 'E':
                    pi_subjects[idx] = candidate
                    pool.pop(0)

    total_points = sum(_loc_get_points(s.get('grade', '')) for s in pi_subjects)
    total_marks = 0
    valid_mark_count = 0
    for s in pi_subjects:
        m = s.get('marks', '0')
        if str(m).isdigit():
            val = int(m)
            if val <= 100:
                total_marks += val
                if val > 0:
                    valid_mark_count += 1

    count = len(pi_subjects)
    pi_value = 0.0
    if count > 0:
        pi_value = (total_points / (count * 8)) * 100
        pi_value = round(pi_value, 2)

    new_student['pi_subjects'] = pi_subjects
    new_student['pi_value'] = pi_value
    new_student['total_marks'] = total_marks

    # ── NEW: Calculate strict unified percentage columns ──────────────────────────────
    if count > 0 and valid_mark_count > 0:
        # We average only the marks of the selected subjects (ignoring 0 logic for simplicity if empty, but usually len counts)
        # Note: If it's "all" subjects and there are 6 subjects, total marks are out of 600.
        # But percentages are typically total / count
        new_student['percentage'] = round((total_marks / count), 2)
    else:
        new_student['percentage'] = 0.0

    return new_student


def calculate_batch_pi(students, class_level="CLASS_X", calc_mode="main_5"):
    return [calculate_student_pi(s, class_level, calc_mode) for s in students]

