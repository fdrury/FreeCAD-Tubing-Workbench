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

"""Notches: where to cut a tube end so it fits against what it lands on.

The tube's path is expected to run to the centerline of the tube it meets,
or through the top of its landing. The notch is then always inside the cut
length, and a template can be lined up with the square-cut end of the tube.
"""

from __future__ import annotations

import copy
import math

import FreeCAD

SAMPLES = 180  # around the tube
WALL_SAMPLES = 5  # through the wall
TOUCH_TOL = 1e-6  # mm
REACH = 10.0  # tube diameters from the tip; no sensible notch is deeper
UPRIGHT = 0.9  # a tube is upright when its direction has more Z than this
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


class TubeSurface:
    """The outer surface of a tube that is being landed on."""

    def __init__(self, layout, od):
        self.radius = od / 2.0
        # A tube that stops at the joint still gets a full notch.
        extra = 6.0 * self.radius
        last = len(layout.elements) - 1
        self.parts = []
        for i, el in enumerate(layout.elements):
            if hasattr(el, "angle"):
                self.parts.append((el, ()))
            else:
                self.parts.append((el, (extra if i == 0 else 0.0,
                                        extra if i == last else 0.0)))

    def gap(self, p):
        """Distance from p to the surface, negative inside."""
        return min(el.distance(p, *extended) for el, extended in self.parts) - self.radius

    def near(self, tip, reach):
        """This surface without the parts further than `reach` from `tip`."""
        nearby = copy.copy(self)
        nearby.parts = [part for part in self.parts
                        if part[0].distance(tip, *part[1]) - self.radius <= reach]
        return nearby

    def takes(self, tip, end, od):
        """Whether a tube end at `tip` lands here."""
        return self.gap(tip) <= od / 2.0


class FlatSurface:
    """The top of a landing, which takes one particular end of the tube."""

    def __init__(self, point, normal, end):
        self.point = point
        self.normal = normal
        self.end = end

    def gap(self, p):
        return (p - self.point).dot(self.normal)

    def near(self, tip, reach):
        return self

    def takes(self, tip, end, od):
        return end == self.end


def notches(tube, surfaces):
    """Notches for each end of `tube` that lands on one of `surfaces`.

    `tube` is (layout, od, wall), in the same coordinates as the surfaces.
    """
    layout, od, wall = tube
    found = []
    for end in ("start", "end"):
        tip, axis, _, _ = _end(layout, end)
        mains = [s.near(tip, REACH * od) for s in surfaces if s.takes(tip, end, od)]
        if mains:
            found.append(_notch(layout, end, od, wall, mains))
    return found


def index_direction(layout, end):
    """From the centerline toward the index line, at one end of a tube."""
    _, axis, _, bend = _end(layout, end)
    if bend is not None:
        near = bend.start if end == "start" else bend.end
        return (near - bend.center) * (1.0 / bend.radius)
    # Top of the tube, or the +X side of an upright one. The direction does
    # not depend on `end`, so both ends share one line.
    up = FreeCAD.Vector(0, 0, 1) if abs(axis.z) < UPRIGHT else FreeCAD.Vector(1, 0, 0)
    side = up - axis * up.dot(axis)
    return side * (1.0 / side.Length)


# --- helpers -------------------------------------------------------------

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


def _notch(layout, end, od, wall, mains):
    tip, axis, reach, bend = _end(layout, end)
    if bend is None:
        reach /= 2.0  # the far end may be inside the same tube
    reach = min(reach, REACH * od)
    ref = index_direction(layout, end)
    right = axis.cross(ref)
    radii = [od / 2.0 - wall * i / (WALL_SAMPLES - 1) for i in range(WALL_SAMPLES)]
    limit = 20.0 * od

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
            "of the tube it meets, or on through its landing")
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
