"""
Aggregation Logic — Full port from desktop aggregation/ modules.
Provides KV, section, subject, shift, stream, failure, and topper analysis.
"""
from core.subject_master import get_subject_name, detect_class_level

# ── Grade weights ────────────────────────────────────────────────────────
WEIGHTS = {"A1": 8, "A2": 7, "B1": 6, "B2": 5, "C1": 4, "C2": 3, "D": 2, "D1": 2, "D2": 1, "E": 0}  # D=legacy, D1/D2=standard (both 2025 CBSE-issued & 2026 KVS-clarification derived)
FAIL_GRADES = {"E", "COMP", "ER", "FAIL", "F", "AB", "ABSENT"}


# ═════════════════════════════════════════════════════════════════════════
# HELPERS
# ═════════════════════════════════════════════════════════════════════════

def _empty_gender_stats():
    return {
        'registered': 0, 'absent': 0, 'appeared': 0, 'passed': 0, 'comp': 0, 'fail': 0,
        'pi_sum': 0.0, 'pass_percentage': 0.0, 'average_pi': 0.0, 'nxw': 0,
        'max_marks': 0, 'min_marks': 999, 'total_marks_sum': 0,
        'buckets': {'< 33': 0, '33-44.9': 0, '45-59.9': 0, '60-74.9': 0, '75-89.9': 0, '90-100': 0},
        'grades': {g: 0 for g in WEIGHTS},
        'pi_calc_count': 0,
        'pct_sum': 0.0,
        'pct_count': 0,
    }


def _init_stats():
    return {
        'registered': 0, 'absent': 0, 'appeared': 0, 'passed': 0, 'comp': 0, 'fail': 0,
        'total_pi': 0.0, 'pi_count': 0, 'mean_pi': 0.0, 'pass_percentage': 0.0, 'nxw': 0,
        'max_marks': 0, 'min_marks': 999, 'total_marks_sum': 0,
        'pct_sum': 0.0, 'pct_count': 0,
        'grades': {g: 0 for g in WEIGHTS},
        'buckets': {'90-100': 0, '75-89.9': 0, '60-74.9': 0, '45-59.9': 0, '33-44.9': 0, '< 33': 0},
    }


def _finalize(stats):
    app = stats['appeared']
    if app > 0:
        pi_count = stats.get('pi_count', 0)
        stats['mean_pi'] = round(stats.get('total_pi', 0) / pi_count, 2) if pi_count > 0 else 0.0
        stats['average_pi'] = stats['mean_pi']
        stats['pass_percentage'] = round((stats['passed'] / app) * 100, 2)
        if 'total_marks_sum' in stats:
            stats['avg_marks'] = round(stats['total_marks_sum'] / app, 2)
    else:
        stats['mean_pi'] = 0.0
        stats['average_pi'] = 0.0
        stats['pass_percentage'] = 0.0
        stats['avg_marks'] = 0.0
    
    # Compute avg_pct from accumulated percentage data
    pct_count = stats.get('pct_count', 0)
    if pct_count > 0:
        stats['avg_pct'] = round(stats.get('pct_sum', 0.0) / pct_count, 2)
    else:
        stats['avg_pct'] = 0.0

    if stats.get('min_marks') == 999:
        stats['min_marks'] = 0


def _result_flags(status):
    s = str(status).strip().upper()
    is_absent = s in ('ABSENT', 'AB', 'ABST')
    is_pass = s == 'PASS'
    is_comp = 'COMP' in s
    is_ufm = s == 'UFM'
    # Everything that is not PASS, COMP, ABSENT, or UFM → Essential Repeat
    is_fail = not is_pass and not is_comp and not is_absent and not is_ufm
    return {
        'is_pass': is_pass,
        'is_comp': is_comp,
        'is_fail': is_fail,
        'is_absent': is_absent,
        'is_ufm': is_ufm,
    }


def _gender_cat(gender):
    g = str(gender).upper()
    if g in ('M', 'BOY', 'MALE'):
        return 'Boys'
    return 'Girls'


def _update_groups(groups, flags, pi, student_grades, percentage):
    # Determine if this student has standard status for bucket allocation
    # UFM students should NOT get buckets (no valid marks)
    has_buckets = flags['is_pass'] or flags['is_comp'] or flags['is_fail']
    for stats in groups:
        if flags['is_absent']:
            continue
        stats['appeared'] += 1
        if flags['is_pass']:
            stats['passed'] += 1
            stats['pi_count'] += 1
        elif flags['is_comp']:
            stats['comp'] += 1
            stats['pi_count'] += 1
        elif flags['is_fail']:
            # Essential Repeat — stays in appeared, does NOT contribute to PI denominator
            stats['fail'] += 1
        elif flags.get('is_ufm'):
            # UFM: increments appeared and ER/Fail column, but NO pass/comp/pi_count/buckets
            stats['fail'] += 1
        stats['total_pi'] += pi
        for g in student_grades:
            g_u = str(g).upper().strip()
            if g_u in stats['grades']:
                stats['grades'][g_u] += 1
        # Buckets strictly based on percentage for standard students (excludes UFM)
        if has_buckets:
            if percentage >= 90:
                stats['buckets']['90-100'] += 1
            elif percentage >= 75:
                stats['buckets']['75-89.9'] += 1
            elif percentage >= 60:
                stats['buckets']['60-74.9'] += 1
            elif percentage >= 45:
                stats['buckets']['45-59.9'] += 1
            elif percentage >= 33:
                stats['buckets']['33-44.9'] += 1
            else:
                stats['buckets']['< 33'] += 1
        # Track percentage average (excludes UFM)
        if has_buckets and percentage > 0:
            stats['pct_sum'] = stats.get('pct_sum', 0.0) + percentage
            stats['pct_count'] = stats.get('pct_count', 0) + 1


# ═════════════════════════════════════════════════════════════════════════
# 1. KV-LEVEL AGGREGATION
# ═════════════════════════════════════════════════════════════════════════

def aggregate_kv_data(students, school_name="Unknown KV"):
    summary = {
        "school_name": school_name,
        "total_students": 0, "total_passed": 0, "total_comp": 0,
        "total_essential_repeat": 0, "total_fail": 0, "total_absent": 0,
        "pass_percentage": 0.0, "average_pi": 0.0, "highest_pi": 0.0, "lowest_pi": 0.0,
    }
    grade_counts = {g: 0 for g in WEIGHTS}
    if not students:
        return {"school_summary": summary, "grade_distribution": grade_counts, "gender_breakdown": {}}

    pi_values = []
    boys = _empty_gender_stats()
    girls = _empty_gender_stats()
    total = _empty_gender_stats()
    
    has_ai = False

    for student in students:
        status = str(student.get('result_status', '')).upper()
        if status == 'PASS':
            summary['total_passed'] += 1
        elif status == 'COMP':
            summary['total_comp'] += 1
        elif status in ('ABSENT', 'AB', 'ABST'):
            summary['total_absent'] += 1
        else:
            # Everything else (FAIL, ESSENTIAL REPEAT, UFM, etc.) → E.R.
            summary['total_essential_repeat'] += 1

        pi = float(student.get('pi_value', 0.0) or 0.0)
        pi_values.append(pi)
        for sub in student.get('pi_subjects', []):
            g = str(sub.get('grade', '')).upper().strip()
            if g in grade_counts:
                grade_counts[g] += 1
                
        if not has_ai:
            for sub in student.get('subjects', []):
                code = str(sub.get('subject_code', '')).strip().zfill(3)
                if code in ('417', '843'):
                    has_ai = True
                    break

        gender = student.get('gender', 'M').upper()
        targets = [total]
        if gender == 'M':
            targets.append(boys)
        elif gender == 'F':
            targets.append(girls)

        tm = student.get('total_marks', 0)
        perc = (tm / 500) * 100 if tm > 0 else 0.0
        
        is_absent = status in ('ABSENT', 'AB', 'ABST')
        
        pi_subs = student.get('pi_subjects', [])

        # Get percentage values from student
        perc = student.get('percentage', 0.0)

        for st in targets:
            st['registered'] += 1
            
            if is_absent:
                st['absent'] += 1
                continue
            
            st['appeared'] += 1
            st['pi_sum'] += pi
            
            for sub in pi_subs:
                g_u = str(sub.get('grade', '')).upper().strip()
                if g_u in st['grades']:
                    st['grades'][g_u] += 1
            
            if status == 'PASS':
                st['pi_calc_count'] += 1
                st['passed'] += 1
            elif status == 'COMP':
                st['pi_calc_count'] += 1
                st['comp'] += 1
            elif status == 'UFM':
                # UFM counts as E.R. visually but gets no buckets/PI
                st['fail'] += 1
            else:
                # Everything else → E.R.
                st['fail'] += 1

            # Buckets based on standard percentage for standard students
            if status not in ('UFM',):
                def _add_to_bucket(bkt_dict, val):
                    if val >= 90: bkt_dict['90-100'] += 1
                    elif val >= 75: bkt_dict['75-89.9'] += 1
                    elif val >= 60: bkt_dict['60-74.9'] += 1
                    elif val >= 45: bkt_dict['45-59.9'] += 1
                    elif val >= 33: bkt_dict['33-44.9'] += 1
                    else: bkt_dict['< 33'] += 1
                    
                _add_to_bucket(st['buckets'], perc)

            # Accumulate percentage values
            if status not in ('UFM',) and perc > 0:
                st['pct_sum'] += perc
                st['pct_count'] += 1

    summary['total_students'] = len(students)
    if students:
        appeared_count = summary['total_passed'] + summary['total_comp'] + summary['total_essential_repeat']
        summary['pass_percentage'] = round(((summary['total_passed'] + summary['total_comp']) / appeared_count * 100), 2) if appeared_count > 0 else 0.0
    # PI calculation: only include students with valid PI (PASS/COMP)
    valid_pi = [p for p in pi_values if p > 0]
    if valid_pi:
        summary['average_pi'] = round(sum(valid_pi) / len(valid_pi), 2)
        summary['highest_pi'] = round(max(valid_pi), 2)
        summary['lowest_pi'] = round(min(valid_pi), 2)

    for st in [boys, girls, total]:
        # Legacy KVS logic calculates average PI per passed/comp student, or those with positive PI
        if st['pi_calc_count'] > 0:
            st['average_pi'] = round(st['pi_sum'] / st['pi_calc_count'], 2)
        else:
            st['average_pi'] = 0.0
        
        if st['appeared'] > 0:
            st['pass_percentage'] = round((st['passed'] / st['appeared'] * 100), 2)

        # Finalize percentage averages
        if st.get('pct_count', 0) > 0:
            st['avg_pct'] = round(st['pct_sum'] / st['pct_count'], 2)
        else:
            st['avg_pct'] = 0.0

    return {
        "school_summary": summary,
        "grade_distribution": grade_counts,
        "gender_breakdown": {"M": boys, "F": girls, "Total": total},
        "has_ai": has_ai,
    }


# ═════════════════════════════════════════════════════════════════════════
# 2. SECTION-WISE AGGREGATION
# ═════════════════════════════════════════════════════════════════════════

def aggregate_section_by_shift(students):
    """
    Returns section-wise analysis grouped by shift:
    { shift_num: { section_name: { 'Boys': stats, 'Girls': stats, 'Total': stats } } }
    """
    if not students:
        return {}
    result = {}
    for s in students:
        try:
            shift = int(s.get('shift') or 1 or 1)
        except (ValueError, TypeError):
            shift = 1
        sec = str(s.get('section') or 'A').strip().upper()
        gender = str(s.get('gender', 'M') or 'M').upper()

        if shift not in result:
            result[shift] = {}
        if sec not in result[shift]:
            result[shift][sec] = {'Boys': _init_stats(), 'Girls': _init_stats(), 'Total': _init_stats()}

        groups = [result[shift][sec]['Total']]
        if gender in ['M', 'BOY', 'MALE']:
            groups.append(result[shift][sec]['Boys'])
        elif gender in ['F', 'GIRL', 'FEMALE']:
            groups.append(result[shift][sec]['Girls'])

        flags = _result_flags(s.get('result_status', ''))
        pi = s.get('pi_value', 0)
        percentage = s.get('percentage', 0.0)
        student_grades = [sub.get('grade', '') for sub in s.get('pi_subjects', s.get('subjects', [])) if sub.get('grade')]

        # Track registered and absent manually (not done by _update_groups)
        for st in groups:
            st['registered'] += 1
            if flags['is_absent']:
                st['absent'] += 1

        _update_groups(groups, flags, pi, student_grades, percentage)

    for shift_num, sections in result.items():
        for sec_name, cats in sections.items():
            for cat_name, stats in cats.items():
                _finalize(stats)
    return result


def aggregate_section_data(students):
    if not students:
        return {}
    sections = {}
    for s in students:
        sec = s.get('section') or 'A'
        gender = s.get('gender', 'Unknown').upper()
        if sec not in sections:
            sections[sec] = {'Boys': _init_stats(), 'Girls': _init_stats(), 'Total': _init_stats()}
        groups = [sections[sec]['Total']]
        if gender in ['M', 'BOY', 'MALE']:
            groups.append(sections[sec]['Boys'])
        elif gender in ['F', 'GIRL', 'FEMALE']:
            groups.append(sections[sec]['Girls'])

        flags = _result_flags(s.get('result_status', ''))
        pi = s.get('pi_value', 0)
        percentage = s.get('percentage', 0.0)
        student_grades = [sub.get('grade', '') for sub in s.get('pi_subjects', s.get('subjects', [])) if sub.get('grade')]

        # Track registered and absent manually
        for st in groups:
            st['registered'] += 1
            if flags['is_absent']:
                st['absent'] += 1

        _update_groups(groups, flags, pi, student_grades, percentage)

    for sec, g in sections.items():
        for name, stats in g.items():
            _finalize(stats)
    return sections


# ═════════════════════════════════════════════════════════════════════════
# 3. SUBJECT-WISE AGGREGATION
# ═════════════════════════════════════════════════════════════════════════

def aggregate_subject_wise(students_data, class_level=None):
    agg = {}

    def _sub_init():
        return {
        'registered': 0, 'absent': 0, 'appeared': 0, 'passed': 0, 'nxw': 0.0, 'fail': 0, 'pi_count': 0,
        'max_marks': 0, 'min_marks': 999, 'total_marks_sum': 0,
        'min_marks_student': None,  # Track student with minimum marks for RED highlight
                "grades": {g: 0 for g in WEIGHTS},
                "buckets": {"90-100": 0, "75-89.9": 0, "60-74.9": 0, "45-59.9": 0, "33-44.9": 0, "< 33": 0}}

    for student in students_data:
        subjects = student.get('subjects', [])
        if not subjects:
            continue
        if class_level is None:
            sub_codes = [str(s.get('subject_code')) for s in subjects]
            cl = detect_class_level(sub_codes)
        else:
            cl = class_level
        if not cl:
            continue

        gender = student.get('gender', 'M').upper()
        if gender not in ("M", "F"):
            gender = "M"
        section = str(student.get('section', 'A')).strip().upper()

        for sub in subjects:
            code = str(sub.get('subject_code', ''))
            grade = str(sub.get('grade', '')).strip().upper()
            marks_str = str(sub.get('marks', '0')).strip()
            sub_marks = int(marks_str) if marks_str.isdigit() else 0

            if code not in agg:
                agg[code] = {
                    "subject_code": code,
                    "subject_name": get_subject_name(cl, code),
                    "gender_breakdown": {"M": _sub_init(), "F": _sub_init(), "Total": _sub_init()},
                    "sections": {},
                }
            if section not in agg[code]["sections"]:
                agg[code]["sections"][section] = {"M": _sub_init(), "F": _sub_init(), "Total": _sub_init()}

            w = WEIGHTS.get(grade, 0)
            
            # Decouple flags
            student_status = str(student.get('result_status', '')).strip().upper()
            is_absent = grade in ('AB', 'ABSENT', 'ABST') or student_status in ('ABSENT', 'AB', 'ABST')
            is_missing = (grade == '')
            has_marks = marks_str.isdigit()
            
            # Fail detection: grade E OR marks < 33
            is_fail = (grade == 'E')
            if not is_fail and has_marks and sub_marks < 33:
                is_fail = True
            is_passed = (not is_absent) and (not is_missing) and (not is_fail)
            
            buckets = [agg[code]["gender_breakdown"]["Total"], agg[code]["sections"][section]["Total"]]
            if gender == "M":
                buckets += [agg[code]["gender_breakdown"]["M"], agg[code]["sections"][section]["M"]]
            else:
                buckets += [agg[code]["gender_breakdown"]["F"], agg[code]["sections"][section]["F"]]

            for b in buckets:
                b["registered"] += 1
                if is_absent:
                    b["absent"] += 1
                    continue

                b["appeared"] += 1
                
                if is_passed:
                    b["passed"] += 1
                if is_fail:
                    b["fail"] = b.get("fail", 0) + 1
                    
                b["nxw"] += w
                if grade in WEIGHTS:
                    b["pi_count"] = b.get("pi_count", 0) + 1
                if grade in b["grades"]:
                    b["grades"][grade] += 1
                
                # Track marks stats strictly if numeric payload exists
                if has_marks and sub_marks > 0:
                    if sub_marks > b["max_marks"]:
                        b["max_marks"] = sub_marks
                    if sub_marks < b["min_marks"]:
                        b["min_marks"] = sub_marks
                        b["min_marks_student"] = {
                            'roll_no': student.get('roll_no'),
                            'name': student.get('name'),
                            'marks': sub_marks,
                        }
                    b["total_marks_sum"] += sub_marks
                elif has_marks and sub_marks == 0:
                    # Mark of 0 is valid min only if appeared
                    if sub_marks < b["min_marks"]:
                        b["min_marks"] = sub_marks
                        b["min_marks_student"] = {
                            'roll_no': student.get('roll_no'),
                            'name': student.get('name'),
                            'marks': sub_marks,
                        }

                # Marks % buckets strictly check marks
                if has_marks:
                    if sub_marks >= 90:
                        b["buckets"]["90-100"] += 1
                    elif sub_marks >= 75:
                        b["buckets"]["75-89.9"] += 1
                    elif sub_marks >= 60:
                        b["buckets"]["60-74.9"] += 1
                    elif sub_marks >= 45:
                        b["buckets"]["45-59.9"] += 1
                    elif sub_marks >= 33:
                        b["buckets"]["33-44.9"] += 1
                    else:
                        b["buckets"]["< 33"] += 1

    for code, data in agg.items():
        for cat, stats in data["gender_breakdown"].items():
            _finalize_subject_stats(stats)
        for sec, gd in data["sections"].items():
            for cat, stats in gd.items():
                _finalize_subject_stats(stats)
    return agg


def _finalize_subject_stats(stats):
    app = stats["appeared"]
    pi_count = stats.get("pi_count", 0)
    if app > 0:
        stats["average_pi"] = round((stats["nxw"] / (pi_count * 8)) * 100, 2) if pi_count > 0 else 0.0
        stats["pass_percentage"] = round((stats["passed"] / app) * 100, 2)
        stats["avg_marks"] = round((stats["total_marks_sum"] / app), 2)
    else:
        stats["average_pi"] = 0.0
        stats["pass_percentage"] = 0.0
        stats["avg_marks"] = 0.0
    
    if stats.get('min_marks') == 999:
        stats['min_marks'] = 0


# ═════════════════════════════════════════════════════════════════════════
# 3b. SUBJECT-BY-SHIFT-SECTION AGGREGATION  (for Subject-wise tab on Sections page)
# ═════════════════════════════════════════════════════════════════════════

def aggregate_subject_by_shift_section(students_data, class_level=None):
    """
    Returns subject stats grouped by shift → section.
    Structure:
    {
      subject_code: {
        "subject_name": str,
        "shifts": {
          shift_num (int): {
            section_name (str): {
              "appeared": int, "passed": int, "fail": int,
              "pass_percentage": float, "avg_marks": float,
              "max_marks": int, "min_marks": int,
              "grades": {grade: count, ...},
              "buckets": {"90-100": int, "75-89.9": int, ...}
            }
          }
        }
      }
    }
    No existing functions are modified by this function.
    """
    if not students_data:
        return {}

    def _sec_init():
        return {
            'appeared': 0, 'passed': 0, 'fail': 0,
            'total_marks_sum': 0, 'max_marks': 0, 'min_marks': 999,
            'grades': {g: 0 for g in WEIGHTS},
            'buckets': {
                '90-100': 0, '75-89.9': 0, '60-74.9': 0,
                '45-59.9': 0, '33-44.9': 0, '< 33': 0
            },
        }

    result = {}

    for student in students_data:
        # ── Resolve shift (int, default 1)
        try:
            shift = int(student.get('shift') or 1 or 1)
        except (ValueError, TypeError):
            shift = 1

        section = str(student.get('section') or 'A').strip().upper()
        student_status = str(student.get('result_status', '')).strip().upper()

        subjects = student.get('subjects', [])
        if not subjects:
            continue

        # ── Detect class level if not provided
        if class_level is None:
            sub_codes = [str(s.get('subject_code', '')) for s in subjects]
            cl = detect_class_level(sub_codes)
        else:
            cl = class_level
        if not cl:
            continue

        for sub in subjects:
            code = str(sub.get('subject_code', '')).strip()
            if not code:
                continue

            grade = str(sub.get('grade', '')).strip().upper()
            marks_str = str(sub.get('marks', '')).strip()
            has_marks = marks_str.isdigit()
            sub_marks = int(marks_str) if has_marks else 0

            # ── Initialise result tree
            if code not in result:
                result[code] = {
                    'subject_name': get_subject_name(cl, code) or f'Subject {code}',
                    'shifts': {},
                }
            shifts_map = result[code]['shifts']
            if shift not in shifts_map:
                shifts_map[shift] = {}
            if section not in shifts_map[shift]:
                shifts_map[shift][section] = _sec_init()

            stats = shifts_map[shift][section]

            # ── Skip absent students (subject-level or overall)
            is_absent = (
                grade in ('AB', 'ABSENT', 'ABST')
                or student_status in ('ABSENT', 'AB', 'ABST')
            )
            if is_absent:
                continue

            stats['appeared'] += 1

            # ── Pass / Fail detection (mirrors aggregate_subject_wise logic)
            is_fail = (grade == 'E')
            if not is_fail and has_marks and sub_marks < 33:
                is_fail = True

            if is_fail:
                stats['fail'] += 1
            elif grade not in ('',):
                stats['passed'] += 1

            # ── Grade tally
            if grade in stats['grades']:
                stats['grades'][grade] += 1

            # ── Marks stats and buckets
            if has_marks:
                stats['total_marks_sum'] += sub_marks
                if sub_marks > stats['max_marks']:
                    stats['max_marks'] = sub_marks
                if sub_marks < stats['min_marks']:
                    stats['min_marks'] = sub_marks

                # Marks-% buckets (same thresholds as rest of codebase)
                if sub_marks >= 90:
                    stats['buckets']['90-100'] += 1
                elif sub_marks >= 75:
                    stats['buckets']['75-89.9'] += 1
                elif sub_marks >= 60:
                    stats['buckets']['60-74.9'] += 1
                elif sub_marks >= 45:
                    stats['buckets']['45-59.9'] += 1
                elif sub_marks >= 33:
                    stats['buckets']['33-44.9'] += 1
                else:
                    stats['buckets']['< 33'] += 1

    # ── Finalise: compute derived fields for every section
    for code_data in result.values():
        for shift_sections in code_data['shifts'].values():
            for sec_stats in shift_sections.values():
                app = sec_stats['appeared']
                if app > 0:
                    sec_stats['pass_percentage'] = round(
                        (sec_stats['passed'] / app) * 100, 2
                    )
                    sec_stats['avg_marks'] = round(
                        sec_stats['total_marks_sum'] / app, 2
                    )
                else:
                    sec_stats['pass_percentage'] = 0.0
                    sec_stats['avg_marks'] = 0.0
                if sec_stats['min_marks'] == 999:
                    sec_stats['min_marks'] = 0

    return result


# ═════════════════════════════════════════════════════════════════════════
# 4. SHIFT-WISE AGGREGATION
# ═════════════════════════════════════════════════════════════════════════


def aggregate_shift_data(students):
    if not students:
        return {}
    shifts = {}
    for s in students:
        shift = s.get('shift') or 1
        try:
            shift = int(shift)
        except (ValueError, TypeError):
            shift = 1
        if shift not in shifts:
            shifts[shift] = {'Boys': _init_stats(), 'Girls': _init_stats(), 'Total': _init_stats()}
        cat = _gender_cat(s.get('gender', 'M'))
        groups = [shifts[shift][cat], shifts[shift]['Total']]
        flags = _result_flags(s.get('result_status', ''))
        pi = float(s.get('pi_value', 0.0) or 0.0)
        student_grades = [sub.get('grade', '') for sub in s.get('pi_subjects', s.get('subjects', [])) if sub.get('grade')]
        percentage = s.get('percentage', 0.0)
        
        # Track registered and absent manually
        for st in groups:
            st['registered'] += 1
            if flags['is_absent']:
                st['absent'] += 1
                
        _update_groups(groups, flags, pi, student_grades, percentage)

    final = {}
    for shift_num, categories in shifts.items():
        final[shift_num] = {}
        for cat_name, stats in categories.items():
            _finalize(stats)
            final[shift_num][cat_name] = stats
    return final


# ═════════════════════════════════════════════════════════════════════════
# 5. STREAM-WISE AGGREGATION (Class XII)
# ═════════════════════════════════════════════════════════════════════════

def _detect_stream_from_subjects(subjects):
    codes = set(str(s.get('subject_code')) for s in subjects)
    if "042" in codes and "043" in codes:
        return "Science"
    elif "055" in codes or "054" in codes:
        return "Commerce"
    elif any(c in codes for c in ["027", "028", "029", "039"]):
        return "Humanities"
    return "Vocational"


def aggregate_stream_wise(students):
    if not students:
        return {}
    STREAM_MAP = {
        'science': 'Science', 'sci': 'Science', 'sc': 'Science',
        'commerce': 'Commerce', 'comm': 'Commerce', 'com': 'Commerce',
        'humanities': 'Humanities', 'hum': 'Humanities', 'arts': 'Humanities',
        'vocational': 'Vocational', 'voc': 'Vocational',
    }
    streams = {}

    for student in students:
        subjects = student.get('subjects', [])
        mapped = str(student.get('stream', '')).strip()
        stream = STREAM_MAP.get(mapped.lower(), '') if mapped else ''
        if not stream:
            stream = _detect_stream_from_subjects(subjects)
        if stream not in streams:
            streams[stream] = {'Boys': _init_stats(), 'Girls': _init_stats(), 'Total': _init_stats()}

        cat = _gender_cat(student.get('gender', 'M'))
        groups = [streams[stream][cat], streams[stream]['Total']]
        flags = _result_flags(student.get('result_status', ''))
        pi = float(student.get('pi_value', 0.0) or 0.0)
        student_grades = [sub.get('grade', '') for sub in student.get('pi_subjects', student.get('subjects', [])) if sub.get('grade')]
        percentage = student.get('percentage', 0.0)
        
        # Track registered and absent manually
        for st in groups:
            st['registered'] += 1
            if flags['is_absent']:
                st['absent'] += 1
                
        _update_groups(groups, flags, pi, student_grades, percentage)

    final = {}
    for stream_name, categories in streams.items():
        final[stream_name] = {}
        for cat_name, stats in categories.items():
            _finalize(stats)
            final[stream_name][cat_name] = stats
    return final


# ═════════════════════════════════════════════════════════════════════════
# 6. FAILURE ANALYSIS
# ═════════════════════════════════════════════════════════════════════════

def get_failure_analysis(students, class_level="CLASS_X"):
    TARGET_STATUSES = ["COMP", "FAIL", "ESSENTIAL REPEAT", "REPEAT"]
    FAIL_GR = ["E", "F", "AB", "ABSENT"]
    results = []
    for student in students:
        status = str(student.get('result_status', '')).upper()
        # Strictly checking overall status
        is_target = any(ts in status for ts in TARGET_STATUSES)
        if is_target:
            failed_subs = []
            for sub in student.get('subjects', []):
                grade = str(sub.get('grade', '')).strip().upper()
                marks_str = str(sub.get('marks', '')).strip()
                marks_val = int(marks_str) if marks_str.isdigit() else -1
                # A subject is failed if grade is E/F/AB or marks < 33 (for derived grades)
                is_failed_sub = grade in FAIL_GR
                if not is_failed_sub and marks_val >= 0 and marks_val < 33:
                    is_failed_sub = True
                
                # IMPORTANT: As discussed, AB/ABSENT shouldn't be counted as a 'failed subject'
                # but legacy logic included it. I will keep it in overall for now per "earlier logics need not to be altered"
                if is_failed_sub:
                    code = sub.get('subject_code', '???')
                    name = get_subject_name(class_level, code) or code
                    detail = f"{name}-{code} (Marks: {marks_val}" if marks_val >= 0 else f"{name}-{code} ({grade}"
                    if grade:
                        detail += f", Grade: {grade})"
                    else:
                        detail += ")"
                    failed_subs.append(detail)

            # Classify status category for filtering
            if "COMP" in status:
                status_category = "Compartment"
            else:
                status_category = "Essential Repeat"

            results.append({
                "roll_no": student.get('roll_no'),
                "name": student.get('name'),
                "section": student.get('section') or 'A',
                "gender": student.get('gender', ''),
                "result_status": status,
                "status_category": status_category,
                "failed_subjects": ", ".join(failed_subs),
            })
    return results

def get_subject_failures(students, class_level="CLASS_X"):
    FAIL_GR = ["E", "F"] # AB/ABSENT explicitly excluded from subject failures as per functional parity logic
    
    subject_failures = {}
    for student in students:
        for sub in student.get('subjects', []):
            grade = str(sub.get('grade', '')).strip().upper()
            marks_str = str(sub.get('marks', '')).strip()
            marks_val = int(marks_str) if marks_str.isdigit() else -1
            
            # Absent students are not failures
            if grade in ("AB", "ABSENT", "ABST"):
                continue

            is_failed_sub = grade in FAIL_GR
            if not is_failed_sub and marks_str.isdigit() and marks_val >= 0 and marks_val < 33:
                is_failed_sub = True
                
            if is_failed_sub:
                code = sub.get('subject_code', '???')
                if code not in subject_failures:
                    subject_failures[code] = {
                        "name": get_subject_name(class_level, code) or code,
                        "code": code,
                        "students": []
                    }
                subject_failures[code]["students"].append({
                    "roll_no": student.get('roll_no'),
                    "name": student.get('name'),
                    "section": student.get('section') or 'A',
                    "gender": student.get('gender', ''),
                    "result_status": student.get('result_status', ''),
                    "marks": marks_val,
                    "grade": grade,
                })
                
    return dict(sorted(subject_failures.items(), key=lambda x: x[1]["name"]))

# ═════════════════════════════════════════════════════════════════════════
# 7. TOPPERS — Overall (Main 5 & Best 5)
# ═════════════════════════════════════════════════════════════════════════

def get_overall_toppers(students, limit=10):
    """
    Returns a dict with two lists:
      main_5  — Top students ranked by their total_marks (main 5 subjects score).
      best_5  — Top students ranked by sum of their highest 5 subject marks.
    Each entry includes a 'rank' field (1-based).
    """

    def _parse_marks(sub):
        m = sub.get('marks')
        if isinstance(m, (int, float)):
            return m
        if isinstance(m, str) and m.isdigit():
            return int(m)
        return 0

    # ── Main 5: use student's total_marks field (sum of main 5 subjects) ──
    main_enriched = []
    for s in students:
        tm = s.get('total_marks', 0) or 0
        main_enriched.append((tm, s))
    main_enriched.sort(key=lambda x: x[0], reverse=True)

    main_5_results = []
    for rank, (tm, s) in enumerate(main_enriched[:limit], 1):
        pct = (tm / 500) * 100 if tm else 0.0
        main_5_results.append({
            "rank": rank, "roll_no": s.get('roll_no'), "name": s.get('name'),
            "section": s.get('section') or 'A', "total_marks": tm,
            "gender": s.get('gender', ''), "percentage": pct,
            "subjects": s.get('subjects', []),
            "result_status": s.get('result_status', ''),
            "stream": s.get('stream', ''),
        })

    # ── Best 5: sum of highest 5 marks across all subjects ──
    best_enriched = []
    for s in students:
        subs = s.get('subjects', [])
        marks_list = sorted([_parse_marks(sub) for sub in subs], reverse=True)
        best_total = sum(marks_list[:5])
        best_enriched.append((best_total, s))
    best_enriched.sort(key=lambda x: x[0], reverse=True)

    best_5_results = []
    for rank, (bt, s) in enumerate(best_enriched[:limit], 1):
        pct = (bt / 500) * 100 if bt else 0.0
        best_5_results.append({
            "rank": rank, "roll_no": s.get('roll_no'), "name": s.get('name'),
            "section": s.get('section') or 'A', "total_marks": bt,
            "gender": s.get('gender', ''), "percentage": pct,
            "subjects": s.get('subjects', []),
            "result_status": s.get('result_status', ''),
            "stream": s.get('stream', ''),
        })

    return {"main_5": main_5_results, "best_5": best_5_results}


# ═════════════════════════════════════════════════════════════════════════
# 8. TOPPERS — Subject-wise
# ═════════════════════════════════════════════════════════════════════════

def get_subject_toppers(students, class_level, teacher_map=None, teacher_names=None):
    from collections import defaultdict
    subject_buckets = defaultdict(list)
    for s in students:
        sec = s.get('section', 'A')
        shift = s.get('shift') or 1
        for sub in s.get('subjects', []):
            code = str(sub.get('subject_code'))
            m = sub.get('marks')
            marks = 0
            if isinstance(m, (int, float)):
                marks = int(m)
            elif isinstance(m, str) and m.isdigit():
                marks = int(m)
            subject_buckets[code].append({
                "student_name": s.get('name'), "marks": marks,
                "roll_no": s.get('roll_no'), "section": sec, "shift": shift
            })
    final_list = []
    for code, records in subject_buckets.items():
        if not records:
            continue
        records.sort(key=lambda x: x['marks'], reverse=True)
        max_marks = records[0]['marks']
        toppers = [r for r in records if r['marks'] == max_marks]
        sub_name = get_subject_name(class_level, code)
        if sub_name == "UNKNOWN":
            sub_name = f"Subject {code}"
        for t in toppers:
            t_name = ""
            if teacher_map and teacher_names:
                key = (code, t['section'], t['shift'])
                if key in teacher_map:
                    t_name = teacher_map[key].get("teacher_name", "")
            final_list.append({
                "subject_code": code, "subject_name": sub_name,
                "roll_no": t['roll_no'],
                "student_name": t['student_name'], "marks": t['marks'], "section": t['section'],
                "teacher_name": t_name
            })
    final_list.sort(key=lambda x: (-x['marks'], x['subject_name']))
    return final_list


# ═════════════════════════════════════════════════════════════════════════
# 9. TOPPERS — 90%+ Students
# ═════════════════════════════════════════════════════════════════════════

def get_90plus_main_students(students, class_level):
    targets = []
    for s in students:
        pi_subs = s.get('pi_subjects', [])
        if not pi_subs:
            continue
        
        # Check if marks >= 90 in all main subjects
        # Marks must be numeric
        sum_main = 0
        for sub in pi_subs:
            m = sub.get('marks', 0)
            if isinstance(m, str) and m.isdigit():
                m = int(m)
            elif not isinstance(m, (int, float)):
                m = 0
            sum_main += m
                
        if sum_main >= 450:
            pct = (sum_main / 500) * 100
            
            student_subjects = []
            for sub in pi_subs:
                m = sub.get('marks', 0)
                if isinstance(m, str) and m.isdigit():
                    m = int(m)
                elif not isinstance(m, (int, float)):
                    m = 0
                student_subjects.append({
                    "code": sub.get('subject_code'),
                    "name": get_subject_name(class_level, sub.get('subject_code')) or sub.get('subject_code'),
                    "grade": sub.get('grade', ''), "marks": m,
                })

            targets.append({
                "roll_no": s.get('roll_no'), "name": s.get('name'),
                "section": s.get('section') or 'A', "gender": s.get('gender', ''),
                "total_marks": sum_main, "percentage": round(pct, 2),
                "subjects": student_subjects
            })
    targets.sort(key=lambda x: x['total_marks'], reverse=True)
    return targets


def get_90plus_best5_students(students, class_level):
    targets = []
    for s in students:
        subs = s.get('subjects', [])
        if not subs:
            continue
        student_subjects = []
        for sub in subs:
            m = sub.get('marks', 0)
            if isinstance(m, str) and m.isdigit():
                m = int(m)
            elif not isinstance(m, (int, float)):
                m = 0
            student_subjects.append({
                "code": sub.get('subject_code'),
                "name": get_subject_name(class_level, sub.get('subject_code')) or sub.get('subject_code'),
                "grade": str(sub.get('grade', '')).strip().upper(), "marks": m,
            })
        if len(student_subjects) < 5:
            continue
        sorted_subs = sorted(student_subjects, key=lambda x: x['marks'], reverse=True)
        best_5 = sorted_subs[:5]
        
        best_5_sum = sum(s_info['marks'] for s_info in best_5)
        
        if best_5_sum >= 450:
            pct = (best_5_sum / 500) * 100
            targets.append({
                "roll_no": s.get('roll_no'), "name": s.get('name'),
                "section": s.get('section') or 'A', "gender": s.get('gender', ''),
                "total_marks": best_5_sum, "percentage": round(pct, 2),
                "subjects": best_5,
            })
    targets.sort(key=lambda x: x['total_marks'], reverse=True)
    return targets


# ═════════════════════════════════════════════════════════════════════════
# 10. TOPPERS — All-A1 Students
# ═════════════════════════════════════════════════════════════════════════

def get_all_a1_students(students, class_level):
    targets = []
    for s in students:
        subs = s.get('subjects', [])
        if not subs:
            continue
        a1_count = 0
        total_subjects = 0
        student_subjects = []
        for sub in subs:
            g = str(sub.get('grade', '')).strip().upper()
            if not g:
                continue
            total_subjects += 1
            if g == 'A1':
                a1_count += 1
            student_subjects.append({
                "code": sub.get('subject_code'),
                "name": get_subject_name(class_level, sub.get('subject_code')) or sub.get('subject_code'),
                "grade": g, "marks": sub.get('marks', 0),
            })
        if a1_count == total_subjects and total_subjects >= 5:
            total_marks = s.get('total_marks', 0)
            pct = (total_marks / 500) * 100 if total_marks else 0.0
            targets.append({
                "roll_no": s.get('roll_no'), "name": s.get('name'),
                "section": s.get('section') or 'A', "gender": s.get('gender', ''),
                "total_marks": total_marks, "percentage": round(pct, 2),
                "a1_count": a1_count, "subjects": student_subjects,
            })
    targets.sort(key=lambda x: (x['total_marks'], x['a1_count']), reverse=True)
    return targets


# ═════════════════════════════════════════════════════════════════════════
# 11. TOPPERS — A1 in Best 5
# ═════════════════════════════════════════════════════════════════════════

def get_a1_best5_students(students, class_level):
    targets = []
    for s in students:
        subs = s.get('subjects', [])
        if not subs:
            continue
        student_subjects = []
        for sub in subs:
            g = str(sub.get('grade', '')).strip().upper()
            if not g:
                continue
            marks = sub.get('marks', 0)
            if isinstance(marks, str) and marks.isdigit():
                marks = int(marks)
            elif not isinstance(marks, (int, float)):
                marks = 0
            student_subjects.append({
                "code": sub.get('subject_code'),
                "name": get_subject_name(class_level, sub.get('subject_code')) or sub.get('subject_code'),
                "grade": g, "marks": marks,
            })
        if len(student_subjects) < 5:
            continue
        sorted_subs = sorted(student_subjects, key=lambda x: x['marks'], reverse=True)
        best_5 = sorted_subs[:5]
        if all(s_info['grade'] == 'A1' for s_info in best_5):
            total_marks = s.get('total_marks', 0)
            pct = (total_marks / 500) * 100 if total_marks else 0.0
            targets.append({
                "roll_no": s.get('roll_no'), "name": s.get('name'),
                "section": s.get('section') or 'A', "gender": s.get('gender', ''),
                "total_marks": total_marks, "percentage": round(pct, 2),
                "subjects": best_5,
            })
    targets.sort(key=lambda x: x['total_marks'], reverse=True)
    return targets


# ═════════════════════════════════════════════════════════════════════════
# 12. TOPPERS — A1 in Main Subjects
# ═════════════════════════════════════════════════════════════════════════

def get_a1_main_students(students, class_level):
    targets = []
    for s in students:
        pi_subs = s.get('pi_subjects', [])
        if not pi_subs:
            continue
        # check if all main academic subjects are A1
        if all(str(sub.get('grade', '')).upper() == 'A1' for sub in pi_subs):
            total_marks = s.get('total_marks', 0)
            pct = (total_marks / 500) * 100 if total_marks else 0.0
            
            student_subjects = []
            for sub in pi_subs:
                marks = sub.get('marks', 0)
                if isinstance(marks, str) and marks.isdigit():
                    marks = int(marks)
                elif not isinstance(marks, (int, float)):
                    marks = 0
                student_subjects.append({
                    "code": sub.get('subject_code'),
                    "name": get_subject_name(class_level, sub.get('subject_code')) or sub.get('subject_code'),
                    "grade": 'A1', "marks": marks,
                })

            targets.append({
                "roll_no": s.get('roll_no'), "name": s.get('name'),
                "section": s.get('section') or 'A', "gender": s.get('gender', ''),
                "total_marks": total_marks, "percentage": round(pct, 2),
                "subjects": student_subjects
            })
    targets.sort(key=lambda x: x['total_marks'], reverse=True)
    return targets

