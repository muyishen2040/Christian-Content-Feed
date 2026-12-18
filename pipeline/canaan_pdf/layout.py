"""Reading order for OCR text boxes on one page.

OCR engines return text boxes roughly top to bottom across the whole page. On a two-column page
that interleaves the columns line by line, which makes the text unreadable. `order_boxes` finds an
empty vertical gutter near the middle of the page and reads the left column, then the right one.
Lines that cross the gutter (a title spanning both columns) keep their place above or below.

Vertical (top-to-bottom, right-to-left) text is detected but not reordered: the flag sends the page
to a person, because the OCR models used here read horizontal lines and their output for vertical
pages is not reliable.
"""

from __future__ import annotations

from typing import Sequence

Box = Sequence[Sequence[float]]  # four (x, y) corner points
GUTTER_SEARCH = (0.35, 0.65)     # where on the page a column gutter may be, as a share of width
MIN_COLUMN_LINES = 3             # lines needed on each side before a gutter counts as columns
VERTICAL_SHARE = 0.5             # share of multi-character boxes that are tall and narrow


def _span(box: Box) -> tuple[float, float, float, float]:
    xs = [float(p[0]) for p in box]
    ys = [float(p[1]) for p in box]
    return min(xs), max(xs), min(ys), max(ys)


def looks_vertical(items: list[tuple[Box, str, float]]) -> bool:
    """True when most boxes with 2+ characters are clearly taller than they are wide."""
    tall = total = 0
    for box, text, _ in items:
        if len((text or "").strip()) < 2:
            continue
        x0, x1, y0, y1 = _span(box)
        total += 1
        if (y1 - y0) > 1.5 * max(1.0, x1 - x0):
            tall += 1
    return total >= 3 and tall / total >= VERTICAL_SHARE


def find_gutter(items: list[tuple[Box, str, float]]) -> float | None:
    """x position of an empty vertical strip near the page middle with enough lines on each side."""
    if not items:
        return None
    spans = [_span(b) for b, _, _ in items]
    width = max(s[1] for s in spans)
    lo, hi = int(width * GUTTER_SEARCH[0]), int(width * GUTTER_SEARCH[1])
    for cut in sorted(range(lo, hi + 1, 4), key=lambda c: abs(c - width / 2)):
        crossing = [s for s in spans if s[0] < cut < s[1]]
        left = [s for s in spans if s[1] <= cut]
        right = [s for s in spans if s[0] >= cut]
        if len(left) < MIN_COLUMN_LINES or len(right) < MIN_COLUMN_LINES:
            continue
        # Lines crossing the cut are allowed only above or below both columns (titles, footers).
        col_top = min(s[2] for s in left + right)
        col_bottom = max(s[3] for s in left + right)
        inside = [s for s in crossing if s[3] > col_top and s[2] < col_bottom]
        if not inside:
            return float(cut)
    return None


def order_boxes(items: list[tuple[Box, str, float]]) -> tuple[list[tuple[Box, str, float]], dict]:
    """Items in reading order, and {"columns": 1 or 2, "vertical_text": bool}."""
    if looks_vertical(items):
        return list(items), {"columns": 1, "vertical_text": True}

    def top(item):
        return _span(item[0])[2]

    cut = find_gutter(items)
    if cut is None:
        return sorted(items, key=lambda it: (round(top(it) / 8), _span(it[0])[0])), {"columns": 1, "vertical_text": False}
    left = [it for it in items if _span(it[0])[1] <= cut]
    right = [it for it in items if _span(it[0])[0] >= cut]
    crossing = [it for it in items if _span(it[0])[0] < cut < _span(it[0])[1]]
    col_top = min(top(it) for it in left + right)
    above = sorted((it for it in crossing if top(it) < col_top), key=top)
    below = sorted((it for it in crossing if top(it) >= col_top), key=top)
    ordered = above + sorted(left, key=top) + sorted(right, key=top) + below
    return ordered, {"columns": 2, "vertical_text": False}


def page_result(items: list[tuple[Box, str, float]]) -> dict:
    """The per-page record an OCR worker writes: text in reading order and the engine's confidence."""
    ordered, info = order_boxes(items)
    scores = [float(s) for _, _, s in ordered]
    return {"text": "\n".join(t for _, t, _ in ordered),
            "confidence": round(sum(scores) / len(scores), 4) if scores else None,
            **info}
