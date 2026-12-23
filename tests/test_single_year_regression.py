"""
Single-year analysis must be preserved exactly.

The expected hashes were captured from the ORIGINAL server-side implementation
before processing moved to the browser. Here the same synthetic gazettes are
pushed through the local engine (the code that runs in the browser) and every
page body, page script block, JSON API response and Excel workbook is compared.

Entries whose figures were deliberately corrected later are named under
``_revised`` in the golden file (see tests/golden_utils.py).
"""
import base64
import json
import os

import pytest

from core import excel_export, local_engine as le
from tests import golden_utils as gu
from tests.fixtures.gazette_factory import make_gazette

GOLDEN = json.load(open(os.path.join(os.path.dirname(__file__), "golden", "single_year_golden.json"),
                        encoding="utf-8"))


def _workspace(fmt):
    year = 2025 if fmt == "2025" else 2026
    ws = {}
    for cl in ("CLASS_X", "CLASS_XII"):
        txt = make_gazette(cl, year, fmt, schools=gu.GOLDEN_SCHOOL, seed=gu.GOLDEN_SEED)
        status, body, ws = le.upload_result(ws, txt.encode(), None, f"{cl}.txt")
        assert status == 200, body
    ws.update(json.loads(json.dumps(GOLDEN["formats"][fmt]["advanced_state"])))
    return json.loads(json.dumps(ws))  # same round trip as browser storage


@pytest.fixture(scope="module", params=["2025", "2026"])
def fmt_ws(request):
    return request.param, _workspace(request.param)


def _q(qs):
    return dict(p.split("=", 1) for p in qs.split("&")) if qs else {}


def test_pages_identical(fmt_ws):
    fmt, ws = fmt_ws
    bad = []
    originals = GOLDEN["formats"][fmt]["original_text"]
    for path_q, exp in GOLDEN["formats"][fmt]["pages"].items():
        path, _, qs = path_q.partition("?")
        out = le.render_page(path, _q(qs), json.loads(json.dumps(ws)))
        if path_q in originals:
            # Deliberately edited templates: original output + documented substitutions only.
            if gu.norm_html(out["content"]) != gu.apply_intentional_changes(originals[path_q]["main"]):
                bad.append(("content(edited)", path_q))
            if gu.norm_html(out["extra_scripts"]) != gu.apply_intentional_changes(originals[path_q]["scripts"]):
                bad.append(("scripts(edited)", path_q))
            continue
        if gu.page_hash(out["content"]) != exp["main"]:
            bad.append(("content", path_q))
        if gu.scripts_hash(out["extra_scripts"]) != exp["scripts"]:
            bad.append(("scripts", path_q))
    assert not bad, bad
    assert len(GOLDEN["formats"][fmt]["pages"]) == 35


def test_json_apis_identical(fmt_ws):
    fmt, ws = fmt_ws
    bad = [u for u, h in GOLDEN["formats"][fmt]["apis"].items()
           if gu.json_hash(le.handle_api("GET", u, json.loads(json.dumps(ws)))["json"]) != h]
    assert not bad, bad


@pytest.mark.parametrize("key,url", [
    ("CLASS_X", "/api/export/CLASS_X"),
    ("CLASS_XII", "/api/export/CLASS_XII"),
    ("combined", "/api/export_combined"),
    ("student_template", "/api/advanced-analysis/students/template"),
    ("mapping_template_CLASS_X", "/api/advanced-analysis/mapping/template/CLASS_X"),
    ("mapping_template_CLASS_XII", "/api/advanced-analysis/mapping/template/CLASS_XII"),
])
def test_workbooks_identical(fmt_ws, key, url, monkeypatch):
    # Figures only. The A4 layout is applied last; test_excel_print.py checks that it changes no figure.
    monkeypatch.setattr(excel_export, "finish_workbook", lambda *a, **k: None)
    fmt, ws = fmt_ws
    res = le.handle_api("GET", url, ws)
    assert res["status"] == 200
    got = gu.xlsx_hash_from_values(gu.xlsx_canonical(base64.b64decode(res["file_b64"])))
    assert got == GOLDEN["formats"][fmt]["xlsx"][key]


def test_upload_validation_messages_preserved():
    ws = {}
    st, body, ws = le.upload_result(ws, make_gazette("CLASS_X", 2025, "2025", seed=1).encode())
    assert st == 200 and body["class_level"] == "CLASS_X"
    other = make_gazette("CLASS_XII", 2025, "2025",
                         schools=[{"code": "99002", "name": "KENDRIYA VIDYALAYA TEST TWO", "n": 5}], seed=2)
    st, body, new = le.upload_result(ws, other.encode())
    assert st == 400 and body["error"].startswith("School mismatch!") and new is None
    other_year = make_gazette("CLASS_XII", 2026, "2026", seed=3)
    st, body, new = le.upload_result(ws, other_year.encode())
    assert st == 400 and body["error"].startswith("Exam year mismatch!")
    st, body, new = le.upload_result({}, b"hello world")
    assert st == 400 and "Invalid class level" in body["error"]
    st, body, new = le.upload_result({}, b"\x00\x01\x02binary")
    assert st == 400


def test_delete_results_clears_meta_when_empty():
    ws = {}
    _, _, ws = le.upload_result(ws, make_gazette("CLASS_X", 2025, "2025", seed=1).encode())
    _, _, ws = le.delete_results(ws, "CLASS_X")
    assert "CLASS_X" not in ws and "meta" not in ws
