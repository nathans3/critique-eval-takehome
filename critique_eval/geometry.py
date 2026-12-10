"""Bounding-box helpers. Boxes are (x, y, w, h) in image pixels; any box may be None."""
from __future__ import annotations

from typing import Optional, Tuple

BBox = Tuple[int, int, int, int]


def area(b: Optional[BBox]) -> int:
    if b is None:
        return 0
    return max(0, b[2]) * max(0, b[3])


def _overlap_1d(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def intersection(a: Optional[BBox], b: Optional[BBox]) -> float:
    if a is None or b is None:
        return 0.0
    ix = _overlap_1d(a[0], a[0] + a[2], b[0], b[0] + b[2])
    iy = _overlap_1d(a[1], a[1] + a[3], b[1], b[1] + b[3])
    return ix * iy


def iou(a: Optional[BBox], b: Optional[BBox]) -> float:
    inter = intersection(a, b)
    union = area(a) + area(b) - inter
    return inter / union if union > 0 else 0.0


def coverage(of: Optional[BBox], by: Optional[BBox]) -> float:
    """Fraction of box `of` that lies inside box `by`."""
    a = area(of)
    return intersection(of, by) / a if a > 0 else 0.0


def is_neighbour(a: Optional[BBox], b: Optional[BBox], max_gap: float) -> bool:
    """True if the boxes sit edge to edge: they share a horizontal band and their
    vertical edges are within `max_gap` of each other (a small overlap counts:
    adjacent table rows often share a pixel), or the same sideways."""
    if a is None or b is None:
        return False
    x_overlap = _overlap_1d(a[0], a[0] + a[2], b[0], b[0] + b[2])
    y_overlap = _overlap_1d(a[1], a[1] + a[3], b[1], b[1] + b[3])
    dy = max(0, max(a[1], b[1]) - min(a[1] + a[3], b[1] + b[3]))
    dx = max(0, max(a[0], b[0]) - min(a[0] + a[2], b[0] + b[2]))
    stacked = x_overlap > 0 and dy <= max_gap and y_overlap <= max_gap
    side_by_side = y_overlap > 0 and dx <= max_gap and x_overlap <= max_gap
    return stacked or side_by_side
