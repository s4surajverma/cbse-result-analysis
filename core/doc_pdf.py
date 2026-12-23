"""
PDF files of the analysis pages (landscape A4).

Tables are laid out from their data, never from the screen: column widths follow
the content, long names wrap, headings are repeated on every page, and a table
that is wider than the page continues in further parts with its naming columns
repeated. No row and no column is ever cut off.
"""
import math

from core.pdf_writer import Pdf, clean, printable, text_width, wrap
from core.report_doc import Kv, number, signed

NAVY, BLUE, INK, MUTED, RULE = "#1f3864", "#2f5597", "#1a1a1a", "#666666", "#c9ced8"
SUBHEAD, TOTAL, ZEBRA, GOOD, BAD = "#d9e2f3", "#ececec", "#f7f8fb", "#dff0d8", "#fbdcd2"
UP, DOWN = "#2f6fd0", "#d07a1c"
MARGIN, TOP, BOTTOM = 30, 34, 32
SIZE, HEAD, PAD = 7.6, 7.0, 3.2
# Text size, line height and space in a row. The closer ones are used when a table then fits one page.
ROWS = ((SIZE, 9.2, 4), (7.2, 8.6, 2.4), (7.0, 8.2, 1.8), (6.8, 8.0, 1.3))
BAR = 60            # shortest bar next to a figure


def _cell(value, kind):
    if isinstance(value, Kv):
        return value.short if printable(value.short) else f"KV {''.join(c for c in value if c.isdigit())}".strip()
    return signed(value) if kind == "s" else number(value)


def _longest_word(text, size, bold=False):
    return max((text_width(w, size, bold) for w in clean(text).split(" ")), default=0)


class _Writer:
    def __init__(self, doc):
        self.doc, self.pdf = doc, Pdf(landscape=True)
        self.x, self.width = MARGIN, self.pdf.w - 2 * MARGIN
        self.limit = self.pdf.h - BOTTOM
        self.section = ""
        self.body = 0
        self.y = 0

    # ------------------------------------------------------------- pages
    def new_page(self):
        n = self.pdf.new_page()
        self.y = TOP
        if n > 1:
            self.pdf.text(self.x, 22, f"{self.doc['title']} · {self.doc['context']}", 7, color=MUTED)
            self.pdf.text(self.x + self.width, 22, self.section, 7, color=MUTED, align="right")
            self.pdf.line(self.x, 26, self.x + self.width, 26, RULE)
            self.y = 38

    def room(self, height):
        if self.y + height > self.limit:
            self.new_page()
            return True
        return False

    def letterhead(self):
        lh = self.doc.get("letterhead") or {}
        mid = self.x + self.width / 2
        for key, size, bold in (("org", 13, True), ("office", 11, True), ("address", 8.5, False)):
            if lh.get(key) and printable(lh[key]):
                self.y += size
                self.pdf.text(mid, self.y, lh[key], size, bold, NAVY, "center")
                self.y += 4
        self.y += 12
        self.pdf.text(mid, self.y, self.doc["title"], 12.5, True, INK, "center")
        self.y += 13
        self.pdf.text(mid, self.y, self.doc["context"], 9, False, MUTED, "center")
        self.y += 8
        self.pdf.line(self.x, self.y, self.x + self.width, self.y, NAVY, 1)
        self.y += 6

    def paragraph(self, text, size=8, color=INK, bold=False, x=None, width=None):
        x, width = self.x if x is None else x, self.width if width is None else width
        for ln in wrap(text, width, size, bold):
            self.room(size + 3)
            self.y += size + 2.4
            self.pdf.text(x, self.y, ln, size, bold, color)

    def heading(self, text, note=""):
        self.y += 13
        self.pdf.text(self.x, self.y, text, 9.5, True, INK)
        if note:
            self.pdf.text(self.x + text_width(clean(text), 9.5, True) + 8, self.y, note, 7.5, color=MUTED)
        self.y += 5

    # ------------------------------------------------------------ blocks
    def kpis(self, b):
        n = len(b["items"])
        gap, h = 6, 40
        w = (self.width - gap * (n - 1)) / n
        self.room(h + 8)
        self.y += 6
        for i, (label, value, sub) in enumerate(b["items"]):
            x = self.x + i * (w + gap)
            self.pdf.box(x, self.y, w, h, ZEBRA, RULE)
            self.pdf.text(x + 7, self.y + 11, label, 7.2, color=MUTED)
            self.pdf.text(x + 7, self.y + 25, number(value), 13, True)
            self.pdf.text(x + 7, self.y + 35, sub, 6.8, color=MUTED)
        self.y += h + 4

    def bullets(self, b):
        if not b["items"]:
            return
        self.room(40)
        self.heading(b["title"])
        for item in b["items"]:
            lines = wrap(item, self.width - 12, 8)
            self.room(min(len(lines), 4) * 10.4)
            self.pdf.dot(self.x + 4, self.y + 7.6, 1.2, BLUE)
            for ln in lines:
                self.room(10.4)
                self.y += 10.4
                self.pdf.text(self.x + 12, self.y, ln, 8)
            self.y += 2.5

    def columns(self, b):
        """One column per KV, up or down from the regional figure; the numbers are ranks."""
        items, height = b["items"], 150
        self.room(height + 46)
        self.heading(b["title"], b["note"])
        vals = [i["value"] - b["centre"] for i in items]
        top, low = max(vals + [0.0]), min(vals + [0.0])
        step = next(s for s in (1, 2, 5, 10, 20, 50) if (top - low) / s <= 6)
        hi, lo = math.ceil(top / step) * step or step, math.floor(low / step) * step
        x0, y0, w = self.x + 26, self.y + 6, self.width - 26
        Y = lambda v: y0 + (hi - v) / (hi - lo) * height  # noqa: E731
        for k in range(round((hi - lo) / step) + 1):
            v = lo + k * step
            self.pdf.line(x0, Y(v), x0 + w, Y(v), INK if v == 0 else "#dfe3ea", 0.6 if v == 0 else 0.4)
            self.pdf.text(x0 - 5, Y(v) + 2.5, signed(v), 7, color=MUTED, align="right")
        slot = w / len(items)
        bar = min(slot * 0.7, 20)
        every = 1 if slot >= 11 else 5
        for i, (it, v) in enumerate(zip(items, vals)):
            x = x0 + slot * i + (slot - bar) / 2
            self.pdf.box(x, min(Y(0), Y(v)), bar, abs(Y(v) - Y(0)), UP if v >= 0 else DOWN)
            if every == 1 or i == 0 or (i + 1) % every == 0:
                self.pdf.text(x + bar / 2, y0 + height + 10, it["rank"], 6.5, color=MUTED, align="center")
        self.y = y0 + height + 16

    def points(self, b):
        pts, height, w = b["items"], 190, self.width * 0.62
        if len(pts) < 2:
            return
        self.room(height + 50)
        self.heading(b["title"], b["note"])

        def axis(vals, floor=None):
            step = next(s for s in (1, 2, 5, 10, 20, 50) if (max(vals) - min(vals)) / s <= 6)
            lo = math.floor(min(vals) / step) * step
            return (min(lo, floor) if floor is not None else lo), math.ceil(max(vals) / step + 0.01) * step, step

        xlo, xhi, xs = axis([p["x"] for p in pts])
        ylo, yhi, ys = axis([p["y"] for p in pts], 0)
        x0, y0 = self.x + 34, self.y + 6
        X = lambda v: x0 + (v - xlo) / (xhi - xlo) * (w - 34)  # noqa: E731
        Y = lambda v: y0 + (yhi - v) / (yhi - ylo) * height  # noqa: E731
        for k in range(round((yhi - ylo) / ys) + 1):
            self.pdf.line(x0, Y(ylo + k * ys), x0 + w - 34, Y(ylo + k * ys), "#dfe3ea", 0.4)
            self.pdf.text(x0 - 5, Y(ylo + k * ys) + 2.5, number(ylo + k * ys), 7, color=MUTED, align="right")
        for k in range(round((xhi - xlo) / xs) + 1):
            self.pdf.text(X(xlo + k * xs), y0 + height + 11, number(xlo + k * xs), 7, color=MUTED, align="center")
        for p in pts:
            self.pdf.dot(X(p["x"]), Y(p["y"]), 3.4, "#ffffff")
            self.pdf.dot(X(p["x"]), Y(p["y"]), 2.6, UP)
        self.pdf.text(x0 + (w - 34) / 2, y0 + height + 21, b["x"], 7.5, color=MUTED, align="center")
        self.y = y0 + height + 26

    # ------------------------------------------------------------ tables
    def _widths(self, t, rows):
        """(narrowest, comfortable) width of every column."""
        out = []
        for c, (head, kind) in enumerate(t["cols"]):
            texts = [_cell(r[c], kind) for r in rows]
            body = max((text_width(clean(x), SIZE, True) for x in texts), default=0) + 2 * PAD
            word = _longest_word(head, HEAD, True) + 2 * PAD
            if kind == "t":
                least = max([_longest_word(x, SIZE, True) for x in texts] + [0]) + 2 * PAD
                out.append((max(word, least, min(body, 96)), max(word, min(body, 320))))
            else:
                w = max(word, body + BAR) if c in t["bars"] else max(word, body, 20)
                while len(wrap(head, w - 2 * PAD, HEAD, True)) > 3:
                    w += 2
                out.append((w, w))
        return out

    def _parts(self, t, widths, room):
        """Columns of each part of the table: one part when everything fits the page."""
        n, keys = len(widths), list(range(min(t["keys"], len(widths))))
        if sum(w[0] for w in widths) <= room:
            return [list(range(n))]
        left = room - sum(widths[c][0] for c in keys)
        rest = [c for c in range(n) if c not in keys]

        def fill(target):
            parts, used = [[]], 0
            for c in rest:
                w = widths[c][0]
                if parts[-1] and used + w > target:
                    parts.append([])
                    used = 0
                parts[-1].append(c)
                used += w
            return parts

        best = fill(left)
        total = sum(widths[c][0] for c in rest)
        for i in range(1, 21):                       # same number of parts, but evenly filled
            target = total / len(best) * (1 + i / 20)
            if target < left and len(fill(target)) == len(best):
                best = fill(target)
                break
        return [keys + p for p in best]

    def _fit(self, cols, widths, room):
        """Final widths: text columns take the space that is left, numbers get a little air."""
        w = {c: widths[c][0] for c in cols}
        extra = room - sum(w.values())
        wish = {c: widths[c][1] - widths[c][0] for c in cols}
        total = sum(wish.values())
        if total:
            for c in cols:
                w[c] += wish[c] * min(1, extra / total)
            extra -= min(extra, total)
        if extra > 0:       # small tables stay compact, half-page tables fill their half
            each = min(extra / len(cols), 26 if len(cols) > 4 else 60) if room == self.width else extra / len(cols)
            for c in cols:
                w[c] += each
        return w

    def table(self, t, x=None, room=None):
        x, room = self.x if x is None else x, self.width if room is None else room
        groups = t["groups"] if t["groups"] is not None else [(None, "", t["rows"])]
        rows = [r for g in groups for r in g[2]]
        if not rows:
            return
        widths = self._widths(t, rows)
        parts = self._parts(t, widths, room)
        for i, cols in enumerate(parts):
            self._part(t, groups, cols, self._fit(cols, widths, room), x,
                       f"part {i + 1} of {len(parts)}, all {len(rows)} rows" if len(parts) > 1 else "",
                       14 if t["note"] and i == len(parts) - 1 else 0)
        if t["note"]:
            self.y -= 2
            self.paragraph(t["note"], 7, MUTED, x=x, width=room)
            self.y += 7

    def _part(self, t, groups, cols, w, x, part, note_h):
        pdf, kinds = self.pdf, [k for _, k in t["cols"]]
        full = sum(w[c] for c in cols)
        size, lead, air = ROWS[0]
        heads = {c: wrap(t["cols"][c][0], w[c] - 2 * PAD, HEAD, True) for c in cols}
        head_h = max(len(v) for v in heads.values()) * 8.2 + 5

        def measure(r, bold):
            lines = {c: wrap(_cell(r[c], kinds[c]), w[c] - 2 * PAD, size, bold) for c in cols}
            return lines, max(len(v) for v in lines.values()) * lead + air

        def head():
            pdf.box(x, self.y, full, head_h, NAVY)
            cx = x
            for c in cols:
                top = self.y + (head_h - len(heads[c]) * 8.2) / 2
                for j, ln in enumerate(heads[c]):
                    by = top + 6.6 + j * 8.2
                    if kinds[c] == "t":
                        pdf.text(cx + PAD, by, ln, HEAD, True, "#ffffff")
                    else:
                        pdf.text(cx + w[c] / 2, by, ln, HEAD, True, "#ffffff", "center")
                cx += w[c]
            self.y += head_h

        def band(text, note, again=False):
            pdf.box(x, self.y, full, 13.5, SUBHEAD)
            s = text + (" (continued)" if again else "")
            pdf.text(x + PAD, self.y + 9.4, s, SIZE + 0.4, True, NAVY)
            if note:
                pdf.text(x + PAD + text_width(clean(s), SIZE + 0.4, True) + 8, self.y + 9.4, note, 7, color=MUTED)
            self.y += 13.5

        # The heading of a table is never left alone at the bottom of a page
        every = [r for g in groups for r in g[2]]
        whole = lambda: 20 + note_h + head_h + sum(measure(r, True)[1] for r in every) + (13.5 * len(groups) if t["groups"] else 0)  # noqa: E731
        page = self.limit - 38
        least = 18 + head_h + 13.5 + min(sum(measure(r, False)[1] for r in every[:3]), page * 0.3)
        if len(every) <= 14:        # a short table is not split over two pages
            least = max(least, whole()) if whole() < page * 0.6 else least
        elif len(every) <= 60 and self.y + whole() > self.limit:        # nor is a long one, when it fits a page of its own
            room = page if self.y > self.body + 60 else self.limit - self.y
            for size, lead, air in ROWS:
                if whole() <= room:
                    least = whole()
                    break
            else:
                size, lead, air = ROWS[0]
        self.room(least)
        if t["title"]:
            self.y += 13
            pdf.text(x, self.y, t["title"], 9.5, True)
            if part:
                pdf.text(x + text_width(clean(t["title"]), 9.5, True) + 8, self.y, part, 7.5, color=MUTED)
            self.y += 5
        head()
        top = {c: max((abs(r[c]) for r in every if isinstance(r[c], (int, float))), default=0) for c in t["bars"]}
        figure = {c: max(text_width(clean(_cell(r[c], kinds[c])), size, True) for r in every) for c in t["bars"]}
        n = 0
        for name, note, rows in groups:
            for k, r in enumerate(rows):
                bold = n in t["bold"]
                lines, h = measure(r, bold)
                start = name is not None and k == 0
                need = h + (note_h if n == len(every) - 1 else 0) + (13.5 if start else 0) + (measure(rows[1], False)[1] if start and len(rows) > 1 else 0)
                if self.y + need > self.limit:
                    pdf.line(x, self.y, x + full, self.y, RULE)
                    self.new_page()
                    head()
                    if name is not None and not start:
                        band(name, "", True)
                if start:
                    band(name, note)
                fill = TOTAL if bold else ZEBRA if k % 2 else None
                if fill:
                    pdf.box(x, self.y, full, h, fill)
                cx = x
                for c in cols:
                    mark = t["marks"].get((n, c))
                    if mark:
                        pdf.box(cx, self.y, w[c], h, GOOD if mark == "good" else BAD)
                    if c in t["bars"] and isinstance(r[c], (int, float)):
                        full_bar = w[c] - figure[c] - 4 * PAD
                        pdf.box(cx + PAD, self.y + h / 2 - 3, full_bar, 6, "#e6e9f0")
                        pdf.box(cx + PAD, self.y + h / 2 - 3, full_bar * abs(r[c]) / (top[c] or 1), 6, UP)
                        pdf.text(cx + w[c] - PAD, self.y + h / 2 + 2.7, lines[c][0], size, bold, align="right")
                        cx += w[c]
                        continue
                    y0 = self.y + (h - len(lines[c]) * lead) / 2 + lead * 0.75
                    for j, ln in enumerate(lines[c]):
                        if kinds[c] == "t":
                            pdf.text(cx + PAD, y0 + j * lead, ln, size, bold)
                        else:
                            pdf.text(cx + w[c] / 2, y0 + j * lead, ln, size, bold, align="center")
                    cx += w[c]
                self.y += h
                pdf.line(x, self.y, x + full, self.y, "#e3e6ec", 0.4)
                n += 1
        pdf.line(x, self.y, x + full, self.y, RULE, 0.6)
        self.y += 7

    def pair(self, b):
        """Two small tables side by side; under each other when they do not fit the page."""
        tables = [t for t in b["tables"] if t and (t["rows"] or t["groups"])]
        room = (self.width - 18) / 2
        rows = max((len(t["rows"]) for t in tables), default=0)
        if len(tables) < 2 or rows * 14 + 60 > self.limit - TOP:
            for t in tables:
                self.table(t)
            return
        self.room(rows * 14 + 60)
        y, page, low = self.y, len(self.pdf.pages), []
        for i, t in enumerate(tables):
            self.y = y
            self.table(t, self.x + i * (room + 18), room)
            low.append(self.y if len(self.pdf.pages) == page else self.limit)
        self.y = max(low) if len(self.pdf.pages) == page else self.y

    # ---------------------------------------------------------- document
    def write(self):
        self.section = self.doc["sections"][0]["title"]
        self.new_page()
        self.letterhead()
        for i, s in enumerate(self.doc["sections"]):
            self.section = s["title"]
            if i and (s.get("new_page") or self.y > self.pdf.h * 0.55):
                self.new_page()
            self.room(80)
            self.y += 8 if i else 2
            self.pdf.bookmark(s["title"], self.y)
            self.pdf.box(self.x, self.y, self.width, 19, SUBHEAD)
            self.pdf.text(self.x + 7, self.y + 13.2, s["title"], 11, True, NAVY)
            self.y += 21
            if s["note"]:
                self.paragraph(s["note"], 7.6, MUTED)
                self.y += 5
            self.body = self.y          # nothing but the letterhead and the section heading above
            for b in s["blocks"]:
                getattr(self, b["type"])(b)
        names = [n for n in (self.doc.get("letterhead") or {}).get("signatories") or [] if printable(n)]
        if names:
            self.room(60)
            self.y += 46
            for i, name in enumerate(names):
                self.pdf.text(self.x + self.width * (i + 0.5) / len(names), self.y, name, 9, True, align="center")
        total = len(self.pdf.pages)
        for p in range(total):
            y = self.pdf.h - 18
            self.pdf.line(self.x, y - 10, self.x + self.width, y - 10, RULE, page=p)
            self.pdf.text(self.x, y, self.doc.get("footer", ""), 7, color=MUTED, page=p)
            self.pdf.text(self.x + self.width, y, f"Page {p + 1} of {total}", 7, color=MUTED, align="right", page=p)
        return self.pdf.output(f"{self.doc['title']} · {self.doc['context']}")


def pdf_bytes(doc):
    return _Writer(doc).write()
