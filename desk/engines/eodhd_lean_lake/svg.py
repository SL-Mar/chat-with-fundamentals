"""Small inline SVG line charts for the report: no JavaScript, no external files."""
from __future__ import annotations

import datetime as dt
import math
from html import escape

COLORS = ["#4ea1ff", "#f2994a", "#6fcf97", "#bb6bd9", "#eb5757"]
W, H, PAD_L, PAD_R, PAD_T, PAD_B = 920, 300, 64, 16, 16, 28


def _ticks(lo: float, hi: float, n: int = 5) -> list[float]:
    if hi <= lo:
        return [lo]
    step = 10 ** math.floor(math.log10((hi - lo) / n))
    for m in (1, 2, 2.5, 5, 10):
        if (hi - lo) / (step * m) <= n:
            step *= m
            break
    first = math.ceil(lo / step) * step
    return [first + i * step for i in range(int((hi - first) / step) + 1)]


def line_chart(series: list[tuple[str, list[tuple[dt.date, float]]]], fmt=lambda v: f"{v:,.0f}",
               markers: list[tuple[dt.date, str]] | None = None, floor_zero: bool = False) -> str:
    """Lines sharing one date axis. markers: vertical dashed lines with a short label (e.g. delistings)."""
    points = [p for _, s in series for p in s]
    if not points:
        return "<p class='muted'>No data.</p>"
    d0, d1 = min(p[0] for p in points), max(p[0] for p in points)
    lo, hi = min(p[1] for p in points), max(p[1] for p in points)
    if floor_zero:
        hi = max(hi, 0.0)
    if hi == lo:
        hi, lo = hi + 1, lo - 1
    span = max((d1 - d0).days, 1)
    x = lambda d: PAD_L + (W - PAD_L - PAD_R) * (d - d0).days / span
    y = lambda v: PAD_T + (H - PAD_T - PAD_B) * (hi - v) / (hi - lo)
    out = [f"<svg viewBox='0 0 {W} {H}' role='img' class='chart'>"]
    for t in _ticks(lo, hi):
        out.append(f"<line x1='{PAD_L}' x2='{W - PAD_R}' y1='{y(t):.1f}' y2='{y(t):.1f}' class='grid'/>"
                   f"<text x='{PAD_L - 6}' y='{y(t) + 4:.1f}' class='axis' text-anchor='end'>{escape(fmt(t))}</text>")
    for year in range(d0.year + 1, d1.year + 1):
        d = dt.date(year, 1, 1)
        if (d1 - d0).days > 3 * 365 and year % 2:
            continue
        out.append(f"<text x='{x(d):.1f}' y='{H - 8}' class='axis' text-anchor='middle'>{year}</text>")
    for i, (when, label) in enumerate(sorted(m for m in markers or [] if d0 <= m[0] <= d1)):
        row = PAD_T + 12 + (i % 4) * 13  # stagger labels so neighbouring events stay readable
        out.append(f"<line x1='{x(when):.1f}' x2='{x(when):.1f}' y1='{PAD_T}' y2='{H - PAD_B}' class='marker'/>"
                   f"<text x='{x(when) + 3:.1f}' y='{row}' class='marker-label'>{escape(label)}</text>")
    for i, (_, s) in enumerate(series):
        path = " ".join(f"{x(d):.1f},{y(v):.1f}" for d, v in s)
        out.append(f"<polyline points='{path}' fill='none' stroke='{COLORS[i % len(COLORS)]}' stroke-width='1.6'/>")
    out.append("</svg>")
    if len(series) > 1:
        out.append("<div class='legend'>" + "".join(
            f"<span><i style='background:{COLORS[i % len(COLORS)]}'></i>{escape(name)}</span>" for i, (name, _) in enumerate(series)) + "</div>")
    return "".join(out)
