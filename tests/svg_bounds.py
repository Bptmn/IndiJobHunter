"""The bounds of an SVG's drawing, to check a logo stays inside its viewBox (a logo drawn past it
is cut in the interface). Paths only, which is what the logos use; curves are sampled."""

import re
from itertools import pairwise

_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|-?(?:\d+\.?\d*|\.\d+)(?:e-?\d+)?")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def _bezier(points: list[tuple[float, float]], t: float) -> tuple[float, float]:
    while len(points) > 1:
        points = [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for a, b in pairwise(points)]
    return points[0]


def path_points(d: str) -> list[tuple[float, float]]:
    """Points along a path, curves sampled; arcs only by their end points."""
    tokens = _TOKEN.findall(d)
    points: list[tuple[float, float]] = []
    x = y = start_x = start_y = 0.0
    command = ""
    i = 0
    while i < len(tokens):
        if tokens[i].isalpha():
            command = tokens[i]
            i += 1
            if command in "Zz":
                x, y = start_x, start_y
                continue
        upper, relative = command.upper(), command.islower()
        values = [float(v) for v in tokens[i : i + _ARGS[upper]]]
        i += _ARGS[upper]
        if upper == "H":
            values = [values[0], 0.0 if relative else y]
        elif upper == "V":
            values = [0.0 if relative else x, values[0]]
        elif upper == "A":
            values = values[5:]
        offset = (x, y) if relative else (0.0, 0.0)
        pairs = [
            (values[k] + offset[0], values[k + 1] + offset[1]) for k in range(0, len(values), 2)
        ]
        if upper in "CSQT" and len(pairs) > 1:
            curve = [(x, y), *pairs]
            points.extend(_bezier(curve, n / 20) for n in range(21))
        else:
            points.extend(pairs)
        x, y = pairs[-1]
        if upper == "M":
            start_x, start_y = x, y
            command = "l" if relative else "L"  # pairs after a move are lines
    return points


def drawing_inside_view_box(svg: str) -> bool:
    """Whether every path of `svg` stays inside its viewBox, half a percent of slack aside."""
    box = re.search(r'viewBox="([^"]+)"', svg)
    if box is None:
        return True
    left, top, width, height = (float(v) for v in box.group(1).replace(",", " ").split())
    slack = 0.005 * max(width, height)
    points = [p for d in re.findall(r'\sd="([^"]+)"', svg) for p in path_points(d)]
    return all(
        left - slack <= px <= left + width + slack and top - slack <= py <= top + height + slack
        for px, py in points
    )
