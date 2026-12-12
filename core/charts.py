"""
Minimal inline-SVG charts for locally rendered analysis pages.

No external chart library is needed; colours come from the application's
CSS variables so charts follow the light/dark theme.
"""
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


def scatter(points, x_label, y_label, height=260, width=640, aria=""):
    """points: [{'x': float, 'y': float, 'label': str}] — e.g. KV PI vs share of 90%+ students."""
    pts = [p for p in points if p.get("x") is not None and p.get("y") is not None]
    if len(pts) < 2:
        return Markup("")
    xlo, xhi = _nice_range([p["x"] for p in pts])
    ylo, yhi = _nice_range([p["y"] for p in pts], pad_min=0)
    left, right, top, bottom = 46, 16, 14, 36
    w, h = width - left - right, height - top - bottom

    def X(v):
        return left + (v - xlo) / (xhi - xlo) * w

    def Y(v):
        return top + h - (v - ylo) / (yhi - ylo) * h

    parts = [f'<svg viewBox="0 0 {width} {height}" class="kvs-chart" role="img" aria-label="{escape(aria)}" style="width:100%;height:auto;max-height:{height + 30}px">']
    for k in range(5):
        yv = ylo + (yhi - ylo) * k / 4
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{Y(yv):.1f}" y2="{Y(yv):.1f}" style="stroke:var(--border-color)"/>')
        parts.append(f'<text x="{left - 6}" y="{Y(yv) + 4:.1f}" text-anchor="end" style="fill:var(--text-muted);font-size:11px">{yv:.0f}</text>')
        xv = xlo + (xhi - xlo) * k / 4
        parts.append(f'<text x="{X(xv):.1f}" y="{height - 18}" text-anchor="middle" style="fill:var(--text-muted);font-size:11px">{xv:.0f}</text>')
    parts.append(f'<text x="{left + w / 2:.1f}" y="{height - 3}" text-anchor="middle" style="fill:var(--text-secondary);font-size:11px">{escape(x_label)}</text>')
    parts.append(f'<text x="12" y="{top + h / 2:.1f}" text-anchor="middle" transform="rotate(-90 12 {top + h / 2:.1f})" style="fill:var(--text-secondary);font-size:11px">{escape(y_label)}</text>')
    for p in pts:
        parts.append(f'<circle cx="{X(p["x"]):.1f}" cy="{Y(p["y"]):.1f}" r="5" style="fill:var(--primary);fill-opacity:.75">'
                     f'<title>{escape(p.get("label", ""))}: {p["x"]:g}, {p["y"]:g}</title></circle>')
    parts.append("</svg>")
    return Markup("".join(parts))
