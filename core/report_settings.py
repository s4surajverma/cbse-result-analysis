"""
Choices for a school's Excel and PDF reports: address line and signatories (entered on the
Export page), and which sheets a workbook contains.
"""

DEFAULT_SIGNATORIES = ["Examination In-charge", "Principal"]


def clean_settings(raw):
    raw = raw if isinstance(raw, dict) else {}
    sig = [str(s).strip()[:80] for s in (raw.get("signatories") or []) if s and str(s).strip()][:4]
    return {"address": str(raw.get("address") or "").strip()[:160], "signatories": sig or list(DEFAULT_SIGNATORIES)}


# Parts of a workbook that can be exported on their own: (key, name, beginnings of the sheet names).
# Sheets not listed are the subject sheets and their index.
SHEET_GROUPS = [
    ("summary", "School summary", ("School_Summary",)),
    ("subjects", "Subject sheets", ()),
    ("students", "Student list with marks", ("Student_Details",)),
    ("streams", "Streams (Class XII)", ("Stream_Analysis",)),
    ("sections", "Sections", ("Section_Analysis", "SecSubject_Analysis")),
    ("shifts", "Shifts", ("Shift_Analysis",)),
    ("teachers", "Teachers", ("Teacher-Subject", "Teacher-Section")),
    ("toppers", "Overall and subject toppers", ("Overall_Toppers", "Subject_Toppers")),
    ("ninety", "90% and above", ("90Plus_",)),
    ("a1", "A1 in all subjects", ("A1_",)),
    ("failures", "Failure analysis", ("Failure_Analysis",)),
]
_NEEDS = {
    "teachers": "Enter the teachers first (Guided Setup).",
    "shifts": "The shift sheet is made when the school has students in two shifts.",
    "streams": "Streams are available for Class XII only.",
}


def sheet_group(title):
    return next((key for key, _, starts in SHEET_GROUPS if starts and str(title).startswith(starts)), "subjects")


def clean_sheet_groups(raw):
    """Keys chosen by the user, in workbook order; [] means the whole workbook."""
    chosen = {k.strip() for k in str(raw or "").split(",")}
    keys = [key for key, _, _ in SHEET_GROUPS if key in chosen]
    return [] if len(keys) == len(SHEET_GROUPS) else keys


class NothingToExport(ValueError):
    """The chosen sheets do not exist for this result."""


def keep_sheets(wb, groups):
    """Remove the sheets that were not chosen."""
    if not groups:
        return
    if not any(sheet_group(ws.title) in groups for ws in wb.worksheets):
        names = {key: name for key, name, _ in SHEET_GROUPS}
        raise NothingToExport(" ".join([f"There is nothing to export yet for: {', '.join(names[g] for g in groups)}."] +
                                       [_NEEDS[g] for g in groups if g in _NEEDS]))
    for ws in list(wb.worksheets):
        if sheet_group(ws.title) not in groups:
            wb.remove(ws)
