"""
Synthetic CBSE gazette generator for tests.

Produces text in the same fixed-width layout as real CBSE gazette files
(2025 "marks + grade" format and 2026 "marks only" format) using clearly
fake student names. Every name contains the marker ``QZX`` so privacy tests
can assert that no student identifier ever reaches the server or the
Regional Office interface.

Nothing in this module is derived from real student data.
"""
import random

NAME_MARKER = "QZX"

FIRST = ["AARAV", "ANIKA", "BHAVYA", "CHIRAG", "DIVYA", "EKTA", "FARHAN", "GAURI",
         "HARSH", "ISHA", "JATIN", "KAVYA", "LAKSH", "MEERA", "NIKHIL", "OJAS",
         "PRIYA", "RAHUL", "SANYA", "TANVI", "UDAY", "VANYA", "YASH", "ZOYA"]
LAST = ["KUMAR", "KUMARI", "SINGH", "VERMA", "SHARMA", "YADAV", "GUPTA", "RAJ"]

X_COMBOS = [
    ["002", "101", "041", "086", "087", "417"],
    ["101", "119", "041", "086", "087", "417"],
    ["002", "101", "241", "086", "087", "417"],
    ["085", "184", "041", "086", "087", "402"],
    ["002", "184", "241", "086", "087"],
]
XII_COMBOS = [
    ["301", "041", "042", "043", "083", "048"],   # Science (CS)
    ["301", "042", "043", "044", "048"],          # Science (Bio, 5 subjects)
    ["301", "055", "054", "030", "041", "048"],   # Commerce
    ["301", "027", "028", "029", "039", "048"],   # Humanities
    ["302", "055", "054", "030", "065"],          # Commerce (IP)
]

HEADER_X = "C.B.S.E. - ALL INDIA SECONDARY SCHOOL EXAMINATION (MAIN)-{year}"
HEADER_XII = "C.B.S.E. - ALL INDIA SENIOR SCHOOL CERTIFICATE EXAMINATION (MAIN)-{year}"


def _grade_for(marks):
    if marks >= 91:
        return "A1"
    if marks >= 81:
        return "A2"
    if marks >= 71:
        return "B1"
    if marks >= 61:
        return "B2"
    if marks >= 51:
        return "C1"
    if marks >= 41:
        return "C2"
    if marks >= 37:
        return "D1"
    if marks >= 33:
        return "D2"
    return "E"


def _page_header(class_level, year, page):
    head = (HEADER_X if class_level == "CLASS_X" else HEADER_XII).format(year=year)
    return [
        "",
        "",
        f"DATE:- 13-05-{year}    {head}      REGION: TESTREGION         PAGE:-       {page}",
        "                                    ***** (SCHOOL / ROLL NO WISE GAZETTE) *****",
        "",
        "-" * 150,
        "ROLL    F S NAME OF CANDIDATE                                   -----------------SUBJECTS-----------------------  RESULT            COMP",
        "NO      L X                                                     SUB CD SUB CD SUB CD SUB CD SUB CD SUB CD SUB CD                    SUB",
        "                                                                MKS GR MKS GR MKS GR MKS GR MKS GR MKS GR MKS GR",
        "-" * 150,
        "",
    ]


def make_gazette(class_level="CLASS_X", year=2025, fmt="2025", schools=None, seed=1,
                 include_footer=True, page_size=20):
    """
    Build a synthetic gazette.

    schools: list of dicts {code, name, n, mean, sd, comp_rate, er_rate,
             absent, ufm, roll_base}
    """
    rng = random.Random(seed)
    if schools is None:
        schools = [{"code": "99001", "name": "KENDRIYA VIDYALAYA TEST ONE", "n": 40}]
    combos = X_COMBOS if class_level == "CLASS_X" else XII_COMBOS

    lines = []
    page = 1
    lines += _page_header(class_level, year, page)
    printed_on_page = 0
    totals = {"cand": 0, "pass": 0, "comp": 0, "er": 0, "absent": 0}

    for s_idx, sch in enumerate(schools):
        lines.append(f"SCHOOL : - {sch['code']}   {sch['name']}             ")
        lines.append("")
        roll_base = sch.get("roll_base", 22100000 + s_idx * 1000 + year % 100 * 10000)
        mean = sch.get("mean", 72)
        sd = sch.get("sd", 12)
        comp_rate = sch.get("comp_rate", 0.05)
        er_rate = sch.get("er_rate", 0.02)
        n_absent = sch.get("absent", 1)
        n_ufm = sch.get("ufm", 0)
        n = sch["n"]
        for i in range(n):
            roll = roll_base + i
            gender = "F" if (i + s_idx) % 2 == 0 else "M"
            name = f"{NAME_MARKER}{FIRST[(i * 7 + s_idx) % len(FIRST)]} {LAST[(i + s_idx * 3) % len(LAST)]}"
            subs = combos[(i + s_idx) % len(combos)]
            kind = "PASS"
            if i < n_absent:
                kind = "ABSENT"
            elif i < n_absent + n_ufm:
                kind = "UFM"
            else:
                r = rng.random()
                if r < er_rate:
                    kind = "ER"
                elif r < er_rate + comp_rate:
                    kind = "COMP"

            marks = []
            for _ in subs:
                m = int(round(rng.gauss(mean, sd)))
                marks.append(max(34, min(100, m)))
            fail_idx = []
            if kind == "COMP":
                fail_idx = [rng.randrange(0, min(5, len(subs)))]
            elif kind == "ER":
                fail_idx = rng.sample(range(0, min(5, len(subs))), 3)
            for fi in fail_idx:
                marks[fi] = rng.randint(8, 31)

            status = {"PASS": "PASS", "COMP": "COMP", "ER": "ESSENTIAL REPEAT",
                      "ABSENT": "ABSENT", "UFM": "UFM"}[kind]
            comp_col = subs[fail_idx[0]] if kind == "COMP" else ""
            totals["cand"] += 1
            if kind == "PASS":
                totals["pass"] += 1
            elif kind == "COMP":
                totals["comp"] += 1
            elif kind in ("ER", "UFM"):
                totals["er"] += 1
            elif kind == "ABSENT":
                totals["absent"] += 1

            sub_str = "    ".join(subs)
            lines.append(f"{roll:<8}   {gender} {name:<52}{sub_str:<46}  {status:<16}  {comp_col}")
            if kind not in ("ABSENT", "UFM"):
                if fmt == "2025":
                    toks = [f"{m:03d} {_grade_for(m)}" for m in marks]
                else:
                    toks = [f"{m:03d}" for m in marks]
                lines.append(" " * 64 + "    ".join(toks) if fmt == "2026" else " " * 64 + " ".join(toks))
            printed_on_page += 1
            if printed_on_page >= page_size:
                page += 1
                lines += _page_header(class_level, year, page)
                printed_on_page = 0
        lines.append("")

    if include_footer:
        lines += ["", "", "",
                  f"TOTAL CANDIDATES :    {totals['cand']} TOTAL PASS :    {totals['pass']} "
                  f"TOTAL COMPTT. :     {totals['comp']} TOTAL ESSENTIAL REPEAT :     {totals['er']} "
                  f"TOTAL ABSENT :     {totals['absent']}"]
    return "\n".join(lines) + "\n"


def region_schools(count=6, seed=7, base_code=99100):
    """A set of synthetic schools with deliberately varied performance."""
    rng = random.Random(seed)
    out = []
    for k in range(count):
        out.append({
            "code": str(base_code + k),
            "name": f"KENDRIYA VIDYALAYA SYNTH {chr(65 + k)}",
            "n": rng.randint(25, 70),
            "mean": rng.choice([58, 64, 70, 76, 82]),
            "sd": rng.choice([9, 12, 15]),
            "comp_rate": rng.choice([0.0, 0.03, 0.08, 0.15]),
            "er_rate": rng.choice([0.0, 0.01, 0.04]),
            "absent": rng.choice([0, 1, 2]),
            "ufm": 0,
            "roll_base": 23000000 + k * 1000,
        })
    return out


if __name__ == "__main__":  # pragma: no cover - manual helper
    import sys
    print(make_gazette(sys.argv[1] if len(sys.argv) > 1 else "CLASS_X"))
