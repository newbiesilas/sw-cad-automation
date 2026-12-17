"""Annular sector coordinates in the sketch plane (mm)."""
import math


def sector_arcs(params):
    """Return outer and inner arcs as (radius, start, signed sweep), radians."""
    cx, _ = params.get("center", [0, 0])
    ro, ri = float(params["outer_r"]), float(params["inner_r"])
    if not 0 < ri < ro:
        raise ValueError("环形扇区要求外半径 > 内半径 > 0")
    if params.get("tip_x") is not None:
        dx = float(params["tip_x"]) - cx
        if abs(dx) >= ri:
            raise ValueError("端面必须与内外圆分别有两个交点")
        return [(r, math.acos(dx/r), -2 * math.acos(dx/r)) for r in (ro, ri)]
    start, end = map(math.radians, (params["start_deg"], params["end_deg"]))
    if not 0 < abs(end - start) < math.tau:
        raise ValueError("扇区角度必须在 0 至 360 度之间")
    return [(r, start, end - start) for r in (ro, ri)]


def sector_extents(params):
    cx, cy = params.get("center", [0, 0])
    for r, start, sweep in sector_arcs(params):
        angles = [start, start + sweep]
        for i in range(4):
            a = i * math.pi / 2
            if ((a - start) * (1 if sweep > 0 else -1)) % math.tau <= abs(sweep):
                angles.append(a)
        for a in angles:
            yield round(cx + r * math.cos(a), 10), round(cy + r * math.sin(a), 10)
