"""
CBSE Result Parser - Ported from parser/cbse_parser.py
Parses CBSE gazette text files into structured student records.
Supports both formats where grades are supplied (marks + grades) and where grades are not supplied (marks only).
"""
import re


# ── Marks-to-Grade Conversion Table (KVS Clarification) ────────────────
# Reference: KVS HQ Clarification Letter
#   F.No. 11311/2024-25/KVSHQs/Acad dated 18.05.2026
# "CBSE has not declared Grades for the Class X First Board Examination
#  till date. Therefore, the P.I. reflected in the Board Result of
#  Class X 2025-26 has been calculated on the basis of the table below."
# Grades: A1 (91-100), A2 (81-90), B1 (71-80), B2 (61-70),
#         C1 (51-60), C2 (41-50), D1 (37-40), D2 (33-36), E (<33)
def marks_to_grade(marks):
    """
    Convert numeric marks to grade using the table specified in the
    KVS HQ clarification letter (F.No. 11311/2024-25/KVSHQs/Acad,
    dated 18.05.2026).

    Used ONLY for files where grades are not present in the gazette
    (2026-format marks-only files). Files with grades supplied by CBSE
    do NOT use this function.
    """
    try:
        m = int(marks)
    except (ValueError, TypeError):
        return ""
    if m >= 91:
        return "A1"
    elif m >= 81:
        return "A2"
    elif m >= 71:
        return "B1"
    elif m >= 61:
        return "B2"
    elif m >= 51:
        return "C1"
    elif m >= 41:
        return "C2"
    elif m >= 37:
        return "D1"   # 37-40: D1 grade (Below Average)
    elif m >= 33:
        return "D2"   # 33-36: D2 grade (Needs Improvement)
    else:
        return "E"    # 0-32: E grade (Failed in this subject)


_GRADE_TOKEN = re.compile(r"^(A1|A2|B1|B2|C1|C2|D1|D2|D|E|E1|E2)$")


def _detect_marks_line_format(tokens, num_subject_codes):
    """
    Detect whether a marks line is in 2025 format (marks + grades) or
    2026 format (marks only).

    2025: marks and grades alternate — 077 B2 066 C2 …  (≈ 2 tokens per subject)
    2026: marks only — 073 087 037 …                    (1 token per subject)

    Returns '2025', '2026', or None when the line cannot tell — e.g. an absent
    candidate's line "AB AB AB …" has no marks at all. The caller must then
    look at the next candidate instead of fixing the file's format on it.
    """
    if not tokens or num_subject_codes == 0:
        return None
    numeric = sum(1 for t in tokens if t.isdigit())
    if numeric == 0:
        return None
    grades = sum(1 for t in tokens if _GRADE_TOKEN.match(t.upper()))
    if len(tokens) > num_subject_codes and grades >= max(1, numeric * 0.5):
        return '2025'
    if len(tokens) <= num_subject_codes:
        return '2026'
    return '2025' if grades else '2026'


_ABSENT_TOKENS = {"AB", "ABST", "ABSENT"}


def _absent_without_codes(tokens):
    """
    Name of an absent candidate whose line shows "AB" in place of the subject codes:
        ROLL M NAME   AB  AB  AB  AB  AB  AB   ABST
    tokens: the line after roll number, gender and category. Returns None for any other line.
    """
    end = len(tokens)
    while end and tokens[end - 1].upper() in _ABSENT_TOKENS:
        end -= 1
    tail = tokens[end:]
    if end and tail and (len(tail) > 1 or tail[-1].upper() != "AB"):
        return " ".join(tokens[:end])
    return None


def parse_cbse_file_content(content: str):
    """
    Parses CBSE gazette text content based on strict positional and line-match rules.
    Auto-detects 2025 (marks+grades) vs 2026 (marks-only) format.

    Args:
        content (str): Text content of the gazette file.

    Returns:
        tuple: (list[dict], dict) - (students, metadata)
    """
    students = []

    meta_exam_year = None
    meta_school_code = None
    meta_school_name = None
    current_school_code = None
    current_school_name = None
    detected_format = None  # Will be set to '2025' or '2026'

    exam_year_pattern = re.compile(r"EXAMINATION.*?-.*?(\d{4})", re.IGNORECASE)
    school_line_pattern = re.compile(r"^SCHOOL.*?(\d+)\s+(.*)", re.IGNORECASE)

    def _normalize_category(token: str):
        cat = token.upper().replace(".", "").strip()
        if cat in {"SC", "ST", "OBC"}:
            return cat
        if cat in {"GEN", "GN"}:
            return "GN"
        return None

    lines = content.splitlines()
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i].strip()

        if not meta_exam_year and "EXAMINATION" in line:
            match = exam_year_pattern.search(line)
            if match:
                meta_exam_year = match.group(1)

        if line.startswith("SCHOOL"):
            match = school_line_pattern.match(line)
            if match:
                current_school_code = match.group(1)
                current_school_name = match.group(2).strip()
                if not meta_school_code:
                    meta_school_code = current_school_code
                    meta_school_name = current_school_name
            i += 1
            continue

        tokens = line.split()
        if not tokens:
            i += 1
            continue

        if not (tokens[0].isdigit() and len(tokens[0]) >= 5):
            i += 1
            continue

        roll_no = tokens[0]
        cursor = 1
        gender = ""
        category = "GN"

        if cursor < len(tokens) and tokens[cursor] in {"M", "F"}:
            gender = tokens[cursor]
            cursor += 1

        if cursor < len(tokens):
            norm_cat = _normalize_category(tokens[cursor])
            if norm_cat:
                category = norm_cat
                cursor += 1

        subj_start_idx = -1
        for idx in range(cursor, len(tokens)):
            token = tokens[idx]
            if len(token) == 3 and token.isdigit():
                subj_start_idx = idx
                break

        if subj_start_idx == -1:
            absent_name = _absent_without_codes(tokens[cursor:])
            if absent_name:     # registered but absent; the file does not name the subjects
                students.append({
                    "roll_no": roll_no, "name": absent_name, "gender": gender, "category": category,
                    "school_code": current_school_code, "school_name": current_school_name,
                    "result_status": "ABST", "subjects": [],
                })
            i += 1
            continue

        name_tokens = tokens[cursor:subj_start_idx]
        name = " ".join(name_tokens).strip()
        if not name:
            i += 1
            continue

        subject_codes = []
        curr_idx = subj_start_idx
        while curr_idx < len(tokens):
            token = tokens[curr_idx]
            if len(token) == 3 and token.isdigit():
                subject_codes.append(token)
                curr_idx += 1
            else:
                break

        result_status_tokens = tokens[curr_idx:]
        valid_statuses = {"PASS", "COMP", "FAIL", "ABSENT", "AB", "RT", "UFM"}
        found_status = None

        for k in range(len(result_status_tokens) - 1, -1, -1):
            t = result_status_tokens[k].upper()
            if t in valid_statuses:
                found_status = t
                break
            if t == "REPEAT" and k > 0 and result_status_tokens[k - 1].upper() == "ESSENTIAL":
                found_status = "ESSENTIAL REPEAT"
                break

        result_status = found_status if found_status else " ".join(result_status_tokens).strip()

        j = i + 1
        marks_line = None
        while j < n:
            next_line = lines[j].strip()
            if next_line:
                next_tokens = next_line.split()
                if next_tokens and next_tokens[0].isdigit() and len(next_tokens[0]) >= 5:
                    break
                # If we hit a page header/footer, this student has no marks line
                nl_up = next_line.upper()
                if nl_up.startswith('DATE:-') or nl_up.startswith('PAGE:-') or next_line.startswith('*') or next_line.startswith('-'):
                    break
                marks_line = next_line
                break
            j += 1

        student_subjects = []
        # If marks line was successfully found and appears to have tokens
        if marks_line:
            m_tokens = marks_line.split()

            # Auto-detect the file's format from the first marks line that contains marks
            # (an absent candidate's "AB AB …" line cannot tell the format).
            if detected_format is None:
                detected_format = _detect_marks_line_format(m_tokens, len(subject_codes))
            # Until the format is known, read the line by its token count: one token per
            # subject = marks only; two per subject = marks + grade.
            line_format = detected_format or ('2026' if len(m_tokens) <= len(subject_codes) else '2025')

            if line_format == '2026':
                # ── 2026 Format: marks only, one token per subject ──
                for idx in range(len(subject_codes)):
                    if idx < len(m_tokens):
                        marks_val = m_tokens[idx]
                        derived_grade = marks_to_grade(marks_val) if marks_val.isdigit() else ""
                        student_subjects.append({
                            "subject_code": subject_codes[idx],
                            "marks": marks_val,
                            "grade": derived_grade,
                            "grade_derived": True
                        })
                    else:
                        student_subjects.append({
                            "subject_code": subject_codes[idx],
                            "marks": "",
                            "grade": "",
                            "grade_derived": True
                        })
            else:
                # ── 2025 Format: marks + grade pairs ──
                k = 0
                for idx in range(len(subject_codes)):
                    if k + 1 < len(m_tokens):
                        student_subjects.append({
                            "subject_code": subject_codes[idx],
                            "marks": m_tokens[k],
                            "grade": m_tokens[k + 1],
                            "grade_derived": False
                        })
                        k += 2
                    else:
                        student_subjects.append({
                            "subject_code": subject_codes[idx],
                            "marks": "",
                            "grade": "",
                            "grade_derived": False
                        })
        else:
            # UFM or no marks line found, append blanks
            for code in subject_codes:
                student_subjects.append({
                    "subject_code": code,
                    "marks": "",
                    "grade": "",
                    "grade_derived": detected_format == '2026' if detected_format else False
                })

        # Post-processing: If status is not explicitly printed as a known status,
        # determine it from subject grades.
        # UFM: all subjects blank — student denied results due to unfair means.
        # For other unrecognized statuses, count E-grades:
        #   Class X:  3+ failed subjects → ESSENTIAL REPEAT, 1-2 → COMP
        # Class XII: 3+ failed subjects → ESSENTIAL REPEAT, 1-2 → COMP
        known_statuses = {"PASS", "COMP", "ABSENT", "AB", "ABST", "ESSENTIAL REPEAT", "UFM"}
        if result_status.upper() not in known_statuses:
            all_blank = all(
                str(sub.get('grade', '')).strip() == '' for sub in student_subjects
            )
            if all_blank and student_subjects:
                result_status = "UFM"
            else:
                e_count = sum(
                    1 for sub in student_subjects
                    if str(sub.get('grade', '')).strip().upper() == 'E'
                )
                if e_count >= 3:
                    result_status = "ESSENTIAL REPEAT"
                elif e_count >= 1:
                    result_status = "COMP"

        student_record = {
            "roll_no": roll_no,
            "name": name,
            "gender": gender,
            "category": category,
            "school_code": current_school_code,
            "school_name": current_school_name,
            "result_status": result_status,
            "subjects": student_subjects,
        }
        students.append(student_record)

        if marks_line:
            i = j

        i += 1

    # Default format if never detected (e.g., no students)
    if detected_format is None:
        detected_format = '2025'

    metadata = {
        "exam_year": meta_exam_year,
        "school_code": meta_school_code,
        "school_name": meta_school_name,
        "format_version": detected_format,
    }
    return students, metadata
