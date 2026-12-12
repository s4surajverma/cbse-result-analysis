"""
Gazette layout detection (marks + grades vs marks only) — in particular files whose
first candidate is absent, which once made a marks-only file look like a
marks + grades file (every P.I. then came out as 0).
"""
import copy
import os
import re

import pytest

from core import regional
from core import result_figures as RF
from core.calculation import calculate_batch_pi
from core.gazette import decode_bytes
from core.institutional import build_profile
from core.parser import _detect_marks_line_format, parse_cbse_file_content
from tests.fixtures.gazette_factory import make_gazette

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL = os.path.join(ROOT, "TEST_SAMPLE_FILES", "CBSE_TEXT_FILES_2026_PATNA_REGION", "69032.TXT")


@pytest.mark.parametrize("line,n,expected", [
    ("AB AB AB AB AB AB", 6, None),                       # absent candidate: says nothing about the layout
    ("", 6, None),
    ("073 087 037 062 083 081", 6, "2026"),
    ("073 AB AB 062 083 081", 6, "2026"),                 # marks only, absent in two subjects
    ("077 B2 066 C2 074 B1 075 B1 089 A2", 5, "2025"),
    ("022 E 071 B1 015 E 068 B2 031 E", 5, "2025"),
    ("AB AB 066 C2 074 B1 075 B1 089 A2", 5, "2025"),
])
def test_detect_marks_line_format(line, n, expected):
    assert _detect_marks_line_format(line.split(), n) == expected


def _absent_first(text):
    """Make the first candidate of a gazette absent (status ABST, every mark AB)."""
    lines = text.splitlines()
    i = next(k for k, ln in enumerate(lines) if re.match(r"^\d{8}\s", ln.strip()))
    lines[i] = re.sub(r"ESSENTIAL REPEAT|\bPASS\b|\bCOMP\b", "ABST", lines[i])
    j = next(k for k in range(i + 1, len(lines)) if lines[k].strip())
    assert not re.match(r"^\d{8}\s", lines[j].strip()), "the first candidate must have a marks line"
    lines[j] = re.sub(r"\S+", "AB", lines[j])
    return "\n".join(lines)


@pytest.mark.parametrize("fmt,year", [("2026", 2026), ("2025", 2025)])
def test_first_candidate_absent(fmt, year):
    text = make_gazette("CLASS_X", year, fmt, schools=[{"code": "97600", "name": "KV ABSENT FIRST", "n": 30, "absent": 0, "ufm": 0}], seed=3)
    base, meta0 = parse_cbse_file_content(text)
    students, meta = parse_cbse_file_content(_absent_first(text))
    assert meta["format_version"] == meta0["format_version"] == fmt
    assert students[0]["result_status"] == "ABST" and all(sub["marks"] == "AB" for sub in students[0]["subjects"])
    # every other candidate is read exactly as before, and no grade is a number
    assert students[1:] == base[1:]
    assert not any(re.fullmatch(r"\d+", str(sub["grade"])) for s in students for sub in s["subjects"])
    calc = calculate_batch_pi(copy.deepcopy(students), "CLASS_X", "main_5")
    assert RF.figures(RF.result_block(calc)["T"])["pi"] > 0


@pytest.mark.skipif(not os.path.exists(REAL), reason="sample result files not present")
def test_real_file_with_absent_first_candidate():
    students, meta = parse_cbse_file_content(decode_bytes(open(REAL, "rb").read()))
    assert meta["format_version"] == "2026"
    calc = calculate_batch_pi(copy.deepcopy(students), "CLASS_X", "main_5")
    f = RF.figures(RF.result_block(calc)["T"])
    assert (f["appeared"], f["entries"], f["pi"]) == (36, 180, 70.14)


def test_misread_profile_is_excluded_from_regional_figures():
    students, meta = parse_cbse_file_content(make_gazette("CLASS_X", 2026, "2026", schools=[{"code": "97601", "name": "KV T", "n": 30}], seed=4))
    good = build_profile(students, "CLASS_X", meta)
    bad = copy.deepcopy(good)
    g = bad["overall"]["T"]["grades"]
    g.update({k: 0 for k in g})
    g["E"] = 120                                         # what a misread marks-only file produced
    insts = [{"id": 1, "name": "KV A"}, {"id": 2, "name": "KV B"}]
    ds = [{"kv": {"id": 1}, "class_level": "CLASS_X", "exam_year": "2026", "profile": good},
          {"kv": {"id": 2}, "class_level": "CLASS_X", "exam_year": "2026", "profile": bad}]
    included, excluded = regional.select_datasets(insts, ds, "CLASS_X", "2026")
    assert [d["kv"]["id"] for d in included] == [1]
    assert "Read incorrectly" in excluded[0]["reason"]
