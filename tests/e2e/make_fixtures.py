"""Generate the synthetic gazette files used by the browser tests (tests/e2e/artifacts/files)."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from tests.fixtures.gazette_factory import make_gazette, region_schools  # noqa: E402

OUT = os.path.join(HERE, "artifacts", "files")
ONE = {"code": "99001", "name": "KENDRIYA VIDYALAYA TEST ONE", "n": 46, "absent": 2, "ufm": 1,
       "comp_rate": 0.12, "er_rate": 0.06, "mean": 74, "sd": 14}


def write(name, text):
    with open(os.path.join(OUT, name), "w", newline="\n", encoding="utf-8") as fh:
        fh.write(text)


def main():
    os.makedirs(OUT, exist_ok=True)
    for cl in ("CLASS_X", "CLASS_XII"):
        for yr, fmt in ((2021, "2025"), (2022, "2025"), (2023, "2025"), (2024, "2025"), (2025, "2025"), (2026, "2026")):
            write(f"{cl}_{yr}.txt", make_gazette(cl, yr, fmt, schools=[dict(ONE, mean=66 + (yr - 2021) * 2, n=40 + (yr % 7))], seed=yr))
    reg = region_schools(8, seed=21)
    for cl in ("CLASS_X", "CLASS_XII"):
        write(f"REGION_{cl}_2025_combined.txt", make_gazette(cl, 2025, "2025", schools=reg[:5], seed=31))
        for i, s in enumerate(reg[5:]):
            write(f"REGION_{cl}_2025_{s['code']}.txt", make_gazette(cl, 2025, "2025", schools=[s], seed=40 + i))
    # A school mapped to a different Regional Office
    write("OTHER_REGION_CLASS_X_2025.txt", make_gazette("CLASS_X", 2025, "2025",
          schools=[{"code": "99999", "name": "KENDRIYA VIDYALAYA ELSEWHERE", "n": 20}], seed=77))
    # A large region (45 KVs) in one file, for unlimited multi-KV comparison
    big = region_schools(45, seed=5, base_code=98000)
    write("BIGREGION_CLASS_X_2024.txt", make_gazette("CLASS_X", 2024, "2025", schools=big, seed=88))
    # Result Reports / regional Historical Comparison: 12 KVs, coverage growing over three years
    rep = region_schools(12, seed=9, base_code=97000)
    for yr, n, fmt in ((2024, 10, "2025"), (2025, 11, "2025"), (2026, 12, "2026")):
        write(f"REPORTS_CLASS_X_{yr}.txt", make_gazette("CLASS_X", yr, fmt, schools=rep[:n], seed=100 + yr))
    for yr, n, fmt in ((2025, 8, "2025"), (2026, 9, "2026")):
        write(f"REPORTS_CLASS_XII_{yr}.txt", make_gazette("CLASS_XII", yr, fmt, schools=rep[:n], seed=200 + yr))
    write("not_a_gazette.txt", "Hello, this is not a result file.\n")
    with open(os.path.join(OUT, "binary.txt"), "wb") as fh:
        fh.write(bytes(range(256)) * 10)
    trunc = make_gazette("CLASS_X", 2025, "2025", schools=reg[:1], seed=5)
    write("truncated_CLASS_X_2025.txt", trunc[: len(trunc) // 2])
    print("fixtures written to", OUT)


if __name__ == "__main__":
    main()
