"""
Gazette layout detection (marks + grades vs marks only) — in particular files whose
first candidate is absent, which once made a marks-only file look like a
marks + grades file (every P.I. then came out as 0).
"""
import copy
import os
import re

import pytest

from core import local_engine as le
from core import regional
from core import result_figures as RF
from core.calculation import calculate_batch_pi
from core.gazette import decode_bytes, inspect_gazette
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


@pytest.mark.parametrize("cls", ["CLASS_X", "CLASS_XII"])
@pytest.mark.parametrize("fmt", ["2025", "2026"])
def test_absent_candidate_without_subject_codes(cls, fmt):
    """The line shows "AB" in place of the subject codes: the candidate still counts as registered and absent."""
    school = [{"code": "97600", "name": "KV NO CODES", "n": 30, "absent": 1, "ufm": 0}]
    text = make_gazette(cls, int(fmt), fmt, schools=school, seed=3)
    lines = text.splitlines()
    i = next(k for k, l in enumerate(lines) if l.rstrip().endswith("ABSENT"))
    lines[i] = lines[i][:64] + "AB  AB  AB  AB  AB  AB".ljust(48) + "ABST"
    cut = "\n".join(lines) + "\n"
    name = lines[i].split()[2:4]

    a, b = inspect_gazette(text), inspect_gazette(cut)
    assert len(b["students"]) == len(a["students"]) == 30 and not b["warnings"]
    s = b["students"][0]
    assert (s["name"], s["gender"], s["result_status"], s["subjects"]) == (" ".join(name), "F", "ABST", [])
    assert b["students"][1:] == a["students"][1:]           # everyone else is read exactly as before

    ws = {}
    for t in (text, cut):
        st, body, w = le.upload_result({}, t.encode())
        assert st == 200, body
        ws[t] = w
    summary = [le.handle_api("GET", f"/api/analysis/{cls}", ws[t])["json"]["summary"] for t in (text, cut)]
    assert summary[0] == summary[1] and summary[1]["total_absent"] == 1

    # every page and workbook copes with a candidate who has no subjects
    for p in ("", "/students", "/subjects", "/failures", "/sections", "/shifts", "/streams", "/teachers",
              "/toppers/a1", "/toppers/ninety", "/toppers/subjects"):
        assert le.render_page(f"/analysis/{cls}{p}", {}, ws[cut])["content"]
    assert name[0] in le.render_page(f"/analysis/{cls}/students", {}, ws[cut])["content"] + \
        le.render_page(f"/analysis/{cls}/students", {}, ws[cut])["extra_scripts"]
    for u in (f"/api/export/{cls}", f"/api/advanced-analysis/mapping/template/{cls}", "/api/advanced-analysis/students/template"):
        assert le.handle_api("GET", u, ws[cut])["status"] == 200
    ta, tb = (build_profile(x["students"], cls, x)["totals"] for x in (a, b))
    assert ta == tb


def test_ordinary_lines_are_not_taken_for_absent_candidates():
    from core.parser import _absent_without_codes as f
    assert f("QZXA RAJ AB AB AB ABST".split()) == "QZXA RAJ"
    assert f("QZXA RAJ PASS".split()) is None and f("QZXA AB".split()) is None and f("AB AB ABST".split()) is None
