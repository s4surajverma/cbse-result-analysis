"""
Minimal inline-SVG charts for locally rendered analysis pages.

No external chart library is needed; colours come from the application's
CSS variables so charts follow the light/dark theme.
"""
import math

from markupsafe import Markup, escape

PALETTE = ["var(--primary)", "var(--accent)", "var(--success)", "var(--warning)", "var(--danger)", "#9333ea"]


def _nice_range(vals, pad_min=None, pad_max=None):
    pts = [v for v in vals if v is not None]
    if not pts:
        return 0.0, 1.0
    lo, hi = min(pts), max(pts)
    if pad_min is not None:
        lo = min(lo, pad_min)
    if pad_max is not None:
        hi = max(hi, pad_max)
    if hi - lo < 1e-9:
        lo, hi = lo - 1, hi + 1
    span = hi - lo
    return lo - span * 0.12, hi + span * 0.12


def line_chart(labels, series, height=220, width=640, suffix="", y_floor=None, y_ceiling=None, aria=""):
    """series: [{'name': str, 'values': [float|None]}]."""
    if not labels or not series:
        return Markup("")
    allv = [v for s in series for v in s["values"]]
    lo, hi = _nice_range(allv)
    if y_floor is not None:
        lo = max(lo, y_floor)
    if y_ceiling is not None:
        hi = min(hi, y_ceiling)
    if hi - lo < 1e-9:
        hi = lo + 1
    left, right, top, bottom = 46, 16, 14, 30
    w, h = width - left - right, height - top - bottom
    n = len(labels)

    def x(i):
        return left + (w * i / (n - 1) if n > 1 else w / 2)

    def y(v):
        return top + h - (v - lo) / (hi - lo) * h

    parts = [f'<svg viewBox="0 0 {width} {height}" class="kvs-chart" role="img" aria-label="{escape(aria)}" '
             f'preserveAspectRatio="xMidYMid meet" style="width:100%;height:auto;max-height:{height + 40}px">']
    for k in range(5):
        v = lo + (hi - lo) * k / 4
        yy = y(v)
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{yy:.1f}" y2="{yy:.1f}" style="stroke:var(--border-color)" />')
        parts.append(f'<text x="{left - 6}" y="{yy + 4:.1f}" text-anchor="end" style="fill:var(--text-muted);font-size:11px">{v:.0f}{escape(suffix)}</text>')
    for i, lab in enumerate(labels):
        parts.append(f'<text x="{x(i):.1f}" y="{height - 8}" text-anchor="middle" style="fill:var(--text-muted);font-size:11px">{escape(lab)}</text>')
    for si, s in enumerate(series):
        color = s.get("color") or PALETTE[si % len(PALETTE)]
        pts = [(x(i), y(v), v) for i, v in enumerate(s["values"]) if v is not None]
        if len(pts) > 1:
            d = " ".join(f"{'M' if j == 0 else 'L'}{px:.1f},{py:.1f}" for j, (px, py, _) in enumerate(pts))
            parts.append(f'<path d="{d}" fill="none" style="stroke:{color};stroke-width:2.5" />')
        for px, py, v in pts:
            parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4" style="fill:{color}"><title>{escape(s["name"])}: {v:g}{escape(suffix)}</title></circle>')
    parts.append("</svg>")
    legend = "".join(
        f'<span class="me-3 small"><span style="display:inline-block;width:10px;height:10px;border-radius:2px;'
        f'background:{s.get("color") or PALETTE[i % len(PALETTE)]};margin-right:5px"></span>{escape(s["name"])}</span>'
        for i, s in enumerate(series))
    return Markup("".join(parts) + (f'<div class="mt-1">{legend}</div>' if len(series) > 1 else ""))


def hbar(value, max_value, label=None, color="var(--primary-light)"):
    pct = 0 if not max_value else max(0.0, min(100.0, value * 100.0 / max_value))
    title = f' title="{escape(label)}"' if label else ""
    return Markup(f'<div class="bar-h"{title}><span style="width:{pct:.1f}%;background:{color}"></span></div>')


def scatter(points, x_label, y_label, height=300, width=640, aria=""):
    """points: [{'x': float, 'y': float, 'label': str, 'kv_id': int}] — e.g. KV PI vs share of 90%+ students."""
    pts = [p for p in points if p.get("x") is not None and p.get("y") is not None]
    if len(pts) < 2:
        return Markup("")

    def axis(vals, floor=None):
        lo, hi = min(vals), max(vals)
        step = _step(max(hi - lo, 1), 5)
        lo = math.floor(lo / step - 0.2) * step
        if floor is not None:
            lo = max(lo, floor) if lo > floor + step else floor
        return lo, math.ceil(hi / step + 0.1) * step, step

    xlo, xhi, xs = axis([p["x"] for p in pts])
    ylo, yhi, ys = axis([p["y"] for p in pts], floor=0)
    left, right, top, bottom = 48, 14, 12, 42
    w, h = width - left - right, height - top - bottom

    def X(v):
        return left + (v - xlo) / (xhi - xlo) * w

    def Y(v):
        return top + h - (v - ylo) / (yhi - ylo) * h

    parts = [f'<svg viewBox="0 0 {width} {height}" class="kvs-chart ro-scatter" role="img" aria-label="{escape(aria)}">']
    for k in range(round((yhi - ylo) / ys) + 1):
        yv = ylo + ys * k
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{Y(yv):.1f}" y2="{Y(yv):.1f}" class="grid"/>')
        parts.append(f'<text x="{left - 6}" y="{Y(yv) + 4:.1f}" text-anchor="end">{yv:g}</text>')
    for k in range(round((xhi - xlo) / xs) + 1):
        xv = xlo + xs * k
        parts.append(f'<text x="{X(xv):.1f}" y="{height - 24}" text-anchor="middle">{xv:g}</text>')
    parts.append(f'<text x="{left + w / 2:.1f}" y="{height - 6}" text-anchor="middle">{escape(x_label)}</text>')
    parts.append(f'<text x="12" y="{top + h / 2:.1f}" text-anchor="middle" transform="rotate(-90 12 {top + h / 2:.1f})">{escape(y_label)}</text>')
    for p in pts:
        tip = f'{p.get("label", "")}|{x_label} {p["x"]:g}|{y_label} {p["y"]:g}'
        link = f' class="kv-open" data-kv="{p["kv_id"]}"' if p.get("kv_id") else ""
        parts.append(f'<g{link} data-tip="{escape(tip)}"><circle cx="{X(p["x"]):.1f}" cy="{Y(p["y"]):.1f}" r="11" class="hit"/>'
                     f'<circle cx="{X(p["x"]):.1f}" cy="{Y(p["y"]):.1f}" r="5" class="dot"/></g>')
    parts.append("</svg>")
    return Markup("".join(parts))


def _step(span, ticks=5):
    """A clean axis step (1, 2, 5, 10 …) giving about `ticks` steps over span."""
    raw = max(span, 1e-9) / ticks
    mag = 10 ** math.floor(math.log10(raw))
    return next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw)


def deviation_columns(items, centre, aria="", height=250, width=1000):
    """
    One column per item, up or down from the centre line (the regional figure).
    items: [{'value', 'label', 'rank', 'kv_id'}] in display order. Columns are at least a
    few pixels apart, so any number of KVs stays readable; names are in the tooltip.
    """
    vals = [i["value"] - centre for i in items]
    if not vals:
        return Markup("")
    step = _step(max(vals + [0]) - min(vals + [0]), 5)
    hi = math.ceil(max(vals + [0]) / step - 1e-9) * step or step
    lo = math.floor(min(vals + [0]) / step + 1e-9) * step
    left, right, top, bottom = 44, 8, 10, 24
    w, h = width - left - right, height - top - bottom

    def y(v):
        return top + (hi - v) / (hi - lo) * h

    slot = w / len(items)
    bar = max(2.0, min(24.0, slot - max(2.0, slot * 0.28)))
    out = [f'<svg viewBox="0 0 {width} {height}" class="kvs-chart ro-dev" role="img" aria-label="{escape(aria)}">']
    n = round((hi - lo) / step)
    for k in range(n + 1):
        v = lo + step * k
        out.append(f'<line x1="{left}" x2="{width - right}" y1="{y(v):.1f}" y2="{y(v):.1f}" class="{"zero" if abs(v) < 1e-9 else "grid"}"/>')
        out.append(f'<text x="{left - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{"0" if abs(v) < 1e-9 else f"{v:+g}".replace("-", "−")}</text>')
    every = 1 if len(items) <= 30 else 5
    for i, (it, v) in enumerate(zip(items, vals)):
        x = left + slot * i + (slot - bar) / 2
        y0, y1 = sorted((y(0), y(v)))
        r = min(4.0, bar / 2, (y1 - y0))
        d = (f"M{x:.1f},{y1:.1f}V{y0 + r:.1f}q0,-{r:.1f} {r:.1f},-{r:.1f}h{bar - 2 * r:.1f}q{r:.1f},0 {r:.1f},{r:.1f}V{y1:.1f}z" if v >= 0 else
             f"M{x:.1f},{y0:.1f}V{y1 - r:.1f}q0,{r:.1f} {r:.1f},{r:.1f}h{bar - 2 * r:.1f}q{r:.1f},0 {r:.1f},-{r:.1f}V{y0:.1f}z")
        tip = f'{it["label"]}|PI {it["value"]:g} · {v:+.2f} against the region|Rank {it["rank"]}'
        out.append(f'<g class="kv-open" data-kv="{it["kv_id"]}" data-tip="{escape(tip)}"><rect x="{left + slot * i:.1f}" y="{top}" width="{slot:.1f}" height="{h}" class="hit"/>'
                   f'<path d="{d}" class="{"up" if v >= 0 else "down"}"/></g>')
        if (i + 1) % every == 0 or i == 0 or every == 1:
            out.append(f'<text x="{left + slot * (i + 0.5):.1f}" y="{height - 7}" text-anchor="middle">{it["rank"]}</text>')
    out.append("</svg>")
    return Markup("".join(out))
