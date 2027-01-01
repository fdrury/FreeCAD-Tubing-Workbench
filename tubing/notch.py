# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (C) 2026 Fred Drury <drury@ieee.org>
#
# This file is part of the FreeCAD Tubing Workbench.
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Lesser General Public License as
# published by the Free Software Foundation, either version 2.1 of the
# License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# Lesser General Public License for more details.
#
# You should have received a copy of the GNU Lesser General Public
# License along with this program. If not, see
# <https://www.gnu.org/licenses/>.

"""Fish-mouth notches: where to cut a tube so it fits against others.

The tube's path is expected to run to the centerline of the tube it
meets. The notch is then always inside the cut length, and a template can
be lined up with the square-cut end of the tube.
"""

from __future__ import annotations

import math

import FreeCAD

SAMPLES = 180  # around the tube
WALL_SAMPLES = 5  # through the wall
TOUCH_TOL = 1e-6  # mm
GRAZE_TOL = 0.02  # mm; equal tubes only just touch at the sides


class NotchError(ValueError):
    """These tubes do not make a joint that can be notched."""


class Notch:
    """Flat pattern for one end of a tube.

    Both curves are [(x, y), ...] in mm. x runs around the outside of the
    tube from the index line, to the right when looking at the tube with
    this end up. y is measured from the square-cut end and is never
    positive; the metal between the curve and the end is cut away.

    end         "start" or "end"
    cut         cut here, square to the surface, and the tube drops on
    outside     where the outer surface meets the other tube. Above `cut`,
                because the inner edge of the wall touches first
    on_bend     the index line is the outside of the nearest bend;
                otherwise it is one straight line along the whole tube,
                shared by both ends
    """

    def __init__(self, end, od, cut, outside, on_bend):
        self.end = end
        self.od = od
        self.cut = cut
        self.outside = outside
        self.on_bend = on_bend


def notches(tube, others):
    """Notches for each end of `tube` that lands on one of `others`.

    Tubes are (layout, od, wall) tuples in the same coordinates.
    """
    layout, od, wall = tube
    found = []
    for end in ("start", "end"):
        tip, axis, _, _ = _end(layout, end)
        mains = [_Main(o[0], o[1] / 2.0, od) for o in others]
        mains = [m for m in mains if m.gap(tip) <= od / 2.0]
        if mains:
            found.append(_notch(layout, end, od, wall, mains))
    return found


# --- helpers -------------------------------------------------------------

class _Main:
    """The outer surface of a tube that is being landed on."""

    def __init__(self, layout, radius, od):
        # A tube that stops at the joint still gets a full notch.
        self.extra = 2.0 * (radius + od)
        self.elements = layout.elements
        self.radius = radius

    def gap(self, p):
        """Distance from p to the surface, negative inside."""
        last = len(self.elements) - 1
        best = math.inf
        for i, el in enumerate(self.elements):
            if hasattr(el, "angle"):
                d = el.distance(p)
            else:
                d = el.distance(p, self.extra if i == 0 else 0.0,
                                self.extra if i == last else 0.0)
            best = min(best, d)
        return best - self.radius


def _end(layout, end):
    """Tip, outward axis, straight length and nearest bend of one tube end."""
    els = layout.elements if end == "start" else layout.elements[::-1]
    first = els[0]
    bend = els[1] if len(els) > 1 else None
    if hasattr(first, "angle"):
        if end == "start":
            return first.start, first.tangent_in * -1.0, 0.0, first
        return first.end, first.tangent_out, 0.0, first
    if end == "start":
        return first.start, first.direction * -1.0, first.length, bend
    return first.end, first.direction, first.length, bend


def _index_direction(layout, end, axis):
    bend = _end(layout, end)[3]
    if bend is not None:
        near = bend.start if end == "start" else bend.end
        return (near - bend.center) * (1.0 / bend.radius)
    # Top of the tube, or the +X side of an upright one. The direction does
    # not depend on `end`, so both ends share one line.
    up = FreeCAD.Vector(0, 0, 1) if abs(axis.z) < 0.9 else FreeCAD.Vector(1, 0, 0)
    side = up - axis * up.dot(axis)
    return side * (1.0 / side.Length)


def _notch(layout, end, od, wall, mains):
    tip, axis, reach, bend = _end(layout, end)
    if bend is None:
        reach /= 2.0  # the far end may be inside the same tube
    ref = _index_direction(layout, end, axis)
    right = axis.cross(ref)
    radii = [od / 2.0 - wall * i / (WALL_SAMPLES - 1) for i in range(WALL_SAMPLES)]
    limit = 10.0 * (od + max(m.radius for m in mains))

    cut, outside = [], []
    for i in range(SAMPLES + 1):
        phi = 2.0 * math.pi * i / SAMPLES
        spoke = ref * math.cos(phi) + right * math.sin(phi)
        hits = [_first_hit(tip + spoke * r, axis, -reach, limit, mains) for r in radii]
        x = od / 2.0 * phi
        outside.append((x, hits[0]))
        cut.append((x, min(hits)))

    longest = max(y for _, y in outside)
    if longest > 0.01:
        raise NotchError(
            f"its {end} is {longest:.1f} mm too short. Run its path to the centerline "
            "of the tube it meets")
    return Notch(end, od, cut, outside, bend is not None)


def _first_hit(origin, axis, start, limit, mains):
    """Distance along `axis` from `origin` to the nearest surface.

    Steps by the gap to the surface, which can never jump past it.
    """
    s = start
    closest = (math.inf, s)
    for _ in range(20000):
        p = origin + axis * s
        gap = min(m.gap(p) for m in mains)
        if gap <= TOUCH_TOL:
            if s == start:
                raise NotchError("a bend is too close to the joint; the notch needs "
                                 "a straight end")
            return s
        closest = min(closest, (gap, s))
        s += gap
        if s > limit:
            break
    if closest[0] <= GRAZE_TOL:
        return closest[1]
    raise NotchError("part of it misses the tube it lands on. It must not be wider than "
                     "that tube, and their centerlines must meet")
