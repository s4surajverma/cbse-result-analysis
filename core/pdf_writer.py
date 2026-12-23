"""
A small PDF writer: text, lines, boxes, circles and links on A4 pages.

It uses the Helvetica and Symbol fonts that every PDF reader has, so nothing is
downloaded or embedded and files stay small. Coordinates are in points from the
top left corner of the page.
"""
import re
import unicodedata
import zlib

A4 = (595.28, 841.89)

_ASCII = {   # widths of the characters 32 to 126, per 1000 units of the font size
    "F1": "278 278 355 556 556 889 667 191 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 556 556 556 278 278 584 584 584 556 "
          "1015 667 667 722 722 667 611 778 722 278 500 667 556 833 722 778 667 778 722 667 611 722 667 944 667 667 611 278 278 278 469 556 "
          "333 556 556 500 556 556 278 556 556 222 222 500 222 833 556 556 556 556 333 500 278 556 500 722 500 500 500 334 260 334 584",
    "F2": "278 333 474 556 556 889 722 238 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 556 556 556 333 333 584 584 584 611 "
          "975 722 722 722 722 667 611 778 722 278 556 722 611 833 722 778 667 778 722 667 611 722 667 944 667 667 611 333 278 333 584 556 "
          "333 556 611 556 611 556 333 611 611 278 278 556 278 889 611 611 611 611 389 556 333 611 556 778 556 556 500 389 280 389 584",
}
_WIDTH = {f: {chr(32 + i): int(w) for i, w in enumerate(s.split())} for f, s in _ASCII.items()}
for _f in _WIDTH:       # the few characters above ASCII that the reports use
    _WIDTH[_f].update({"–": 556, "—": 1000, "·": 278, "•": 350, "×": 584, "÷": 584, "±": 584, "…": 1000, "°": 400, "\u00a0": 278,
                       "‘": 222 if _f == "F1" else 278, "’": 222 if _f == "F1" else 278, "“": 333 if _f == "F1" else 500, "”": 333 if _f == "F1" else 500})
_SYMBOL = {"≥": (0xB3, 549), "≤": (0xA3, 549), "−": (0x2D, 549), "→": (0xAE, 987), "Σ": (0x53, 592), "Δ": (0x44, 612)}      # not in Helvetica


def clean(text):
    """The text with only characters this writer can print (accents are dropped, line breaks become spaces)."""
    out = []
    for ch in re.sub(r"\s+", " ", str(text).replace("\u00a0", " ")).strip():
        if ch in _WIDTH["F1"] or ch in _SYMBOL:
            out.append(ch)
        else:
            out.append("".join(c for c in unicodedata.normalize("NFKD", ch) if c in _WIDTH["F1"]))
    return "".join(out)


def printable(text):
    """False when letters would be lost, for example a name typed in Devanagari."""
    letters = [c for c in str(text or "") if not c.isspace()]
    return all(clean(c) for c in letters)


def text_width(text, size, bold=False):
    table = _WIDTH["F2" if bold else "F1"]
    return sum(_SYMBOL[c][1] if c in _SYMBOL else table.get(c, 556) for c in text) * size / 1000


def wrap(text, width, size, bold=False):
    """Lines of the text that fit the width; a single word that is too long is cut into pieces."""
    lines, cur = [], ""
    for word in clean(text).split(" "):
        while text_width(word, size, bold) > width and len(word) > 1:
            n = len(word)
            while n > 1 and text_width(word[:n], size, bold) > width:
                n -= 1
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(word[:n])
            word = word[n:]
        trial = f"{cur} {word}" if cur else word
        if cur and text_width(trial, size, bold) > width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    lines.append(cur)
    return lines


def _n(v):
    return f"{v:.2f}".rstrip("0").rstrip(".") or "0"


def _rgb(hex_color, op):
    h = hex_color.lstrip("#")
    return " ".join(_n(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4)) + f" {op}"


class Pdf:
    def __init__(self, landscape=True):
        self.pages, self.sizes, self.marks, self.links = [], [], [], []
        self.turn(landscape)

    def turn(self, landscape):
        """Orientation of the pages that follow."""
        self.w, self.h = (A4[1], A4[0]) if landscape else A4

    def new_page(self):
        self.pages.append([])
        self.sizes.append((self.w, self.h))
        return len(self.pages)

    def link(self, x, y, w, h, target, page=None):
        """A clickable area (y: its upper edge) that opens the page with the index `target`."""
        self.links.append((len(self.pages) - 1 if page is None else page, x, y, w, h, target))

    def bookmark(self, title, y, level=0):
        self.marks.append((clean(title), len(self.pages) - 1, self.sizes[-1][1] - y, level))

    # ------------------------------------------------------------- drawing
    def text(self, x, y, text, size=8, bold=False, color="#1a1a1a", align="left", page=None):
        """One line of text; y is its baseline. x is the left edge, the centre or the right edge."""
        s = clean(text)
        if not s:
            return
        w = text_width(s, size, bold)
        x -= w / 2 if align == "center" else w if align == "right" else 0
        font, runs = "F2" if bold else "F1", []
        height = self.sizes[-1 if page is None else page][1]
        for ch in s:
            f, b = ("F3", _SYMBOL[ch][0]) if ch in _SYMBOL else (font, ch.encode("cp1252")[0])
            if not runs or runs[-1][0] != f:
                runs.append((f, bytearray()))
            runs[-1][1].append(b)
        parts = ["BT", _rgb(color, "rg"), f"{_n(x)} {_n(height - y)} Td"]
        for f, b in runs:
            safe = "".join(f"\\{c:03o}" if c > 126 or c < 32 else "\\" + chr(c) if chr(c) in "()\\" else chr(c) for c in b)
            parts.append(f"/{f} {_n(size)} Tf ({safe}) Tj")
        (self.pages[-1] if page is None else self.pages[page]).append(" ".join(parts) + " ET")

    def box(self, x, y, w, h, fill=None, stroke=None, line=0.5):
        if w <= 0 or h <= 0:
            return
        ops = [_rgb(fill, "rg")] if fill else []
        if stroke:
            ops += [_rgb(stroke, "RG"), f"{_n(line)} w"]
        ops.append(f"{_n(x)} {_n(self.h - y - h)} {_n(w)} {_n(h)} re {'B' if fill and stroke else 'f' if fill else 'S'}")
        self.pages[-1].append(" ".join(ops))

    def line(self, x1, y1, x2, y2, color="#808080", width=0.5, dash=False, page=None):
        h = self.sizes[-1 if page is None else page][1]
        op = f"{_rgb(color, 'RG')} {_n(width)} w {'[4 3] 0 d' if dash else '[] 0 d'} {_n(x1)} {_n(h - y1)} m {_n(x2)} {_n(h - y2)} l S"
        (self.pages[-1] if page is None else self.pages[page]).append(op)

    def grid(self, cells, color="#aab1bf", width=0.4):
        """The outlines of many cells (x, y, w, h) in one go."""
        if cells:
            path = " ".join(f"{_n(x)} {_n(self.h - y - h)} {_n(w)} {_n(h)} re" for x, y, w, h in cells)
            self.pages[-1].append(f"{_rgb(color, 'RG')} {_n(width)} w [] 0 d {path} S")

    def dot(self, x, y, r, fill):
        k, y = r * 0.5523, self.h - y
        c = [(x + r, y + k, x + k, y + r, x, y + r), (x - k, y + r, x - r, y + k, x - r, y),
             (x - r, y - k, x - k, y - r, x, y - r), (x + k, y - r, x + r, y - k, x + r, y)]
        self.pages[-1].append(f"{_rgb(fill, 'rg')} {_n(x + r)} {_n(y)} m " + " ".join(" ".join(map(_n, p)) + " c" for p in c) + " f")

    # -------------------------------------------------------------- output
    def output(self, title=""):
        objs = []

        def add(body):
            objs.append(body if isinstance(body, bytes) else body.encode("latin-1"))
            return len(objs)

        def string(s):
            return "<" + (b"\xfe\xff" + s.encode("utf-16-be")).hex() + ">"

        catalog, tree = add(b""), add(b"")
        fonts = [add(f"<< /Type /Font /Subtype /Type1 /BaseFont /{name}{enc} >>") for name, enc in
                 (("Helvetica", " /Encoding /WinAnsiEncoding"), ("Helvetica-Bold", " /Encoding /WinAnsiEncoding"), ("Symbol", ""))]
        res = "<< /Font << " + " ".join(f"/F{i + 1} {n} 0 R" for i, n in enumerate(fonts)) + " >> >>"
        kids = []
        first = len(objs) + 2                        # a page is written as its content and then the page itself
        for n, (ops, (w, h)) in enumerate(zip(self.pages, self.sizes)):
            data = zlib.compress("\n".join(ops).encode("latin-1"), 6)
            stream = add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data) + data + b"\nendstream")
            areas = " ".join(f"<< /Type /Annot /Subtype /Link /Border [0 0 0] /Rect [{_n(x)} {_n(h - y - lh)} {_n(x + lw)} {_n(h - y)}] "
                             f"/Dest [{first + 2 * target} 0 R /Fit] >>" for p, x, y, lw, lh, target in self.links if p == n)
            kids.append(add(f"<< /Type /Page /Parent {tree} 0 R /MediaBox [0 0 {_n(w)} {_n(h)}] /Resources {res} /Contents {stream} 0 R"
                            f"{f' /Annots [{areas}]' if areas else ''} >>"))
        objs[tree - 1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()
        outline = ""
        if self.marks:
            root = len(objs) + 1
            ids = [root + 1 + i for i in range(len(self.marks))]
            add(f"<< /Type /Outlines /First {ids[0]} 0 R /Last {ids[-1]} 0 R /Count {len(ids)} >>")
            for i, (t, page, y, _) in enumerate(self.marks):
                links = (f" /Prev {ids[i - 1]} 0 R" if i else "") + (f" /Next {ids[i + 1]} 0 R" if i + 1 < len(ids) else "")
                add(f"<< /Title {string(t)} /Parent {root} 0 R{links} /Dest [{kids[page]} 0 R /XYZ 0 {_n(y)} 0] >>")
            outline = f" /Outlines {root} 0 R /PageMode /UseOutlines"
        objs[catalog - 1] = f"<< /Type /Catalog /Pages {tree} 0 R{outline} /ViewerPreferences << /DisplayDocTitle true >> >>".encode()
        info = add(f"<< /Title {string(title)} >>")
        out, at = bytearray(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n"), []
        for i, body in enumerate(objs, 1):
            at.append(len(out))
            out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
        start = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in at)
        out += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, info, start)
        return bytes(out)
