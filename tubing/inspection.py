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

"""Inspection holes: small holes that let a scrutineer measure the wall.

A hole is placed by its distance along the centerline from one end, and by
its angle around the tube from that end's index line. This is the line the
notch templates use: it follows the outside of the first bend from that end,
and on the unbent tube it is one straight line from end to end.
"""

from __future__ import annotations

import math

import FreeCAD

from tubing import notch as notch_mod
from tubing import path as path_mod

ENDS = ["Start", "End"]


class HoleError(ValueError):
    """The hole does not fit on the tube."""


class Hole:
    """An inspection hole, in the coordinates of its tube's Layout.

    center      on the tube's centerline
    axis        direction of travel there, from start to end
    out         from the center toward the hole
    angle       in degrees from the index line to the hole, right-handed about
                the direction of travel
    shop_angle  the same from the start's index line, which is the one to draw
                on the unbent tube: bend 1 is made with it on the outside
    shop_line   where that line runs, in words
    along       mm along the finished centerline from the start
    bend        number of the bend the hole touches, or None
    clear       mm from the hole's center to the nearest bend; None when the
                tube is straight
    """

    def __init__(self, layout, diameter, distance, end, angle=0.0):
        lengths = [_length(el) for el in layout.elements]
        total = sum(lengths)
        if not diameter / 2.0 <= distance <= total - diameter / 2.0:
            raise HoleError(
                f"the inspection hole is off the tube, which is {total:.1f} mm long")
        self.diameter = diameter
        self.along = distance if end == "Start" else total - distance
        self._follow(layout, lengths, end)
        self.aim(FreeCAD.Rotation(self.axis, angle).multVec(self._line))

        if layout.bends:
            self.shop_line = "the outside of bend 1"
        else:
            upright = abs(self.axis.z) >= notch_mod.UPRIGHT
            self.shop_line = f"the {'+X side' if upright else 'top'} of the tube as drawn"

    def _follow(self, layout, lengths, end):
        """Carry the index lines along the tube to where the hole is."""
        shop_line = line = notch_mod.index_direction(layout, end.lower())
        if end == "End":
            for el in reversed(layout.elements):
                line = _carry(el, line, -1.0)
            shop_line = notch_mod.index_direction(layout, "start")

        self.bend = self.clear = None
        self._arc_before = 0.0
        number, start = 0, 0.0
        found = False
        for el, length in zip(layout.elements, lengths):
            part = min(max((self.along - start) / length, 0.0), 1.0)
            if hasattr(el, "angle"):
                number += 1
                self._arc_before += length * part
                clear = max(start - self.along, self.along - start - length, 0.0)
                if self.clear is None or clear < self.clear:
                    self.clear = clear
                    self.bend = number if clear < self.diameter / 2.0 else None
            if not found and self.along <= start + length + path_mod.LENGTH_TOL:
                found = True
                self.center = (el.point(part) if hasattr(el, "angle")
                               else el.start + el.direction * (length * part))
                self.axis = _carry(el, el.tangent_in, part)
                self._line = _carry(el, line, part)
                self._shop_line = _carry(el, shop_line, part)
            line = _carry(el, line, 1.0)
            shop_line = _carry(el, shop_line, 1.0)
            start += length

    def aim(self, out):
        """Turn the hole to face `out`, a direction square to the tube."""
        self.out = out
        self.angle = path_mod.angle_about(self._line, out, self.axis)
        self.shop_angle = path_mod.angle_about(self._shop_line, out, self.axis)

    def surface_point(self, od):
        """Middle of the hole on the outside of the tube."""
        return self.center + self.out * (od / 2.0)

    def mark(self, stretch=0.0):
        """Distance from the start to the hole on the tube before bending."""
        return self.along - self._arc_before * stretch

    def note(self):
        if self.bend is not None:
            return f"in bend {self.bend}; rules usually want it on a straight part"
        if self.clear is None:
            return ""
        return f"{self.clear:.1f} mm from the nearest bend"


def under_tube(hole, od, layout, other_od):
    """Whether another tube covers a hole in a tube of diameter `od`."""
    p = hole.surface_point(od)
    last = len(layout.elements) - 1
    for i, el in enumerate(layout.elements):
        # A tube's ends are flat; distance() alone would round them off.
        if (i == 0 and (p - el.start).dot(el.tangent_in) < 0
                or i == last and (p - el.end).dot(el.tangent_out) > 0):
            continue
        if el.distance(p) - other_od / 2.0 <= hole.diameter / 2.0:
            return True
    return False


# --- helpers -------------------------------------------------------------

def _length(el):
    return el.radius * el.angle if hasattr(el, "angle") else el.length


def _carry(el, direction, fraction):
    """What bending does to a direction on its way along part of an element."""
    if not hasattr(el, "angle"):
        return direction
    return FreeCAD.Rotation(el.normal, math.degrees(el.angle) * fraction).multVec(direction)
