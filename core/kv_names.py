"""
Short, readable KV names for crowded places (tables, charts, group lists).

Result files print names such as "PM SHRI KENDRIYA VIDYALAYA A F S BIHTA PATNA
BIHAR". The short name leaves out what every KV shares (PM SHRI, Kendriya
Vidyalaya, the state) and uses normal capitals: "AFS Bihta Patna". A name the
Regional Office typed itself (not all capitals) is kept as it is.
"""
import re

_LEAD = re.compile(r"^(?:PM[\s.]*SHRI\s+)?(?:KENDRIYA\s+(?:VIDYALAYA|VID\.?|V\.?)|K\.?\s*V\.?)(?=[\s,.\-]|$)[\s,.\-]*")
_STATES = sorted((
    "ANDHRA PRADESH", "ARUNACHAL PRADESH", "ASSAM", "BIHAR", "CHHATTISGARH", "GOA", "GUJARAT", "HARYANA",
    "HIMACHAL PRADESH", "JHARKHAND", "KARNATAKA", "KERALA", "MADHYA PRADESH", "MAHARASHTRA", "MANIPUR", "MEGHALAYA",
    "MIZORAM", "NAGALAND", "ODISHA", "ORISSA", "PUNJAB", "RAJASTHAN", "SIKKIM", "TAMIL NADU", "TAMILNADU", "TELANGANA",
    "TRIPURA", "UTTAR PRADESH", "UTTARAKHAND", "UTTRAKHAND", "WEST BENGAL", "JAMMU AND KASHMIR", "J AND K", "LADAKH",
    "BR", "UP", "MP", "JH", "WB", "HR", "PB", "RJ", "RAJ", "GJ", "MH", "TN", "AP", "TS", "CG", "HP", "UK", "J&K"), key=len, reverse=True)
_TRAIL = re.compile(r"[\s,.\-]+(?:" + "|".join(re.escape(s) for s in _STATES) + r")[\s.]*$")
_SHIFT = re.compile(r"\s*\((S[12])\)\s*$")
_UPPER = {"AFS", "AFB", "AF", "ASC", "AMC", "AOC", "ARC", "AIIMS", "BEG", "BEL", "BEML", "BSF", "CISF", "COD", "CRPF", "DIET", "EME",
          "GAIL", "HAL", "IAF", "IFFCO", "IIM", "IISC", "IISER", "IIT", "INS", "IOC", "IOCL", "ITBP", "ITI", "MEG", "NAD", "NAL", "NIT",
          "OCF", "OEF", "OF", "OFN", "ONGC", "PO", "RAU", "SAC", "SSB", "SVNIT", "VSSC", "AMU", "JNU", "BHU", "ISRO", "CLRI", "II", "III", "IV", "VI"}
_ABBR = {"RLY", "NGR", "CLG", "SCH", "RD", "DISTT", "ST", "DT", "MT", "BLDG", "PVT", "DR", "JN", "CTR", "STN", "BZR", "VDY", "PTN"}


def _word(m, keep=()):
    w = m.group(0)
    if w in _UPPER or w in keep or len(w) == 1:
        return w
    if w not in _ABBR and not re.search(r"[AEIOUY]", w):      # CRPF, NTPC, HFC …
        return w
    return w.capitalize()


def short_name(name):
    text = re.sub(r"\s+", " ", str(name or "")).strip()
    if not text or text != text.upper() or not re.search(r"[A-Z]", text):
        return text
    m = _SHIFT.search(text)
    shift = f" ({m.group(1)})" if m else ""
    base = text[:m.start()] if m else text
    initials = set()                              # "A F S" is written "AFS"

    def join(x):
        initials.add(x.group(0).replace(" ", ""))
        return x.group(0).replace(" ", "")

    base = re.sub(r"\b(?:[A-Z] )+[A-Z]\b(?![.'])", join, _LEAD.sub("", base, count=1)).strip(" ,.-")
    cut = _TRAIL.sub("", base)
    base = cut or base
    if not base:
        return text
    out = re.sub(r"[A-Z]+", lambda x: _word(x, initials), base)
    if re.match(r"(?:No\b|No\.|\d)", out):       # "No 2 Gaya" reads better as "KV No 2 Gaya"
        out = "KV " + out
    return out + shift


def add_short_names(rows, key="name"):
    """row["short"] for every row; a short name that two KVs would share stays the full name."""
    short = [short_name(r.get(key)) for r in rows]
    for r, s in zip(rows, short):
        r["short"] = s if s and short.count(s) == 1 else str(r.get(key) or "")
    return rows
