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

"""Flat plates with rounded corners, corner cutouts and one optional hole."""

from __future__ import annotations

import math

import Part
from FreeCAD import Vector as V


class PlateError(ValueError):
    """The plate's sizes do not go together."""


class Plate:
    """A flat plate in its own XY plane, its lower face at z = 0.

    points      corners, counter-clockwise; the outline must be convex
    radii       rounding of each corner, 0 for sharp
    hole        (center, diameter, flare) or None. A flare is the height a
                dimple die pushes the hole's edge up above the plate, at 45
                degrees; the diameter is the finished opening
    cutouts     [(center, radius), ...], round bites out of the outline
    """

    def __init__(self, points, radii, thickness, hole=None, cutouts=()):
        if thickness <= 0:
            raise PlateError("the plate needs a thickness")
        self.thickness = thickness
        self.outline = _bitten(_rounded(points, radii), cutouts)
        self.hole = hole
        if hole is not None:
            self._check_hole(points, cutouts)

    def flat_face(self):
        """The plate's outline as a face, without any hole."""
        return Part.Face(self.outline)

    def area(self):
        """Area of one side, with a flared hole counted at its outer edge."""
        area = self.flat_face().Area
        if self.hole is not None:
            area -= math.pi * self._hole_reach() ** 2
        return area

    def solid(self):
        t = self.thickness
        shape = self.flat_face().extrude(V(0, 0, t))
        if self.hole is not None:
            center, diameter, flare = self.hole
            reach = self._hole_reach()
            shape = shape.cut(Part.makeCylinder(reach, 3 * t, center - V(0, 0, t)))
            if flare > 0:
                r = diameter / 2.0
                # The underside turns up a little further in than the top.
                lower = reach - t * math.tan(math.radians(22.5))
                section = Part.makePolygon([
                    V(reach, 0, 0), V(reach, 0, t), V(r, 0, t + reach - r),
                    V(r, 0, lower - r), V(lower, 0, 0), V(reach, 0, 0)])
                ring = Part.Face(section).revolve(V(), V(0, 0, 1), 360)
                ring.translate(center)
                shape = shape.fuse(ring).removeSplitter()
        if not shape.isValid() or len(shape.Solids) != 1:
            raise PlateError("these sizes do not make a valid plate")
        return shape.Solids[0]

    def _hole_reach(self):
        """Radius at which the flat plate starts."""
        _, diameter, flare = self.hole
        return diameter / 2.0 + flare

    def _check_hole(self, points, cutouts):
        center, diameter, flare = self.hole
        if 0 < flare < self.thickness:
            raise PlateError("the flare must be at least as high as the plate is thick")
        room = min(
            abs((q - p).cross(center - p).z) / (q - p).Length
            for p, q in zip(points, points[1:] + points[:1]))
        room = min([room] + [(c - center).Length - r for c, r in cutouts])
        # Leave at least one plate thickness of metal around the hole.
        limit = 2.0 * (room - self.thickness - flare)
        if diameter > limit:
            raise PlateError(
                f"the hole is too big; it can be at most {max(0.0, limit):.1f} mm here")


def _bitten(outline, cutouts):
    """The closed wire left after cutting circles out of `outline`."""
    face = Part.Face(outline)
    for center, radius in cutouts:
        face = face.cut(Part.Face(Part.Wire(Part.makeCircle(radius, center))))
        if len(face.Faces) != 1 or len(face.Faces[0].Wires) != 1:
            raise PlateError("the corner cutouts are too big for this plate")
        face = face.Faces[0]
    return face.OuterWire


def _rounded(points, radii):
    """Closed wire through `points` with its corners rounded."""
    n = len(points)
    starts, ends, arcs = [], [], []
    for i, (p, r) in enumerate(zip(points, radii)):
        before = points[i - 1] - p
        after = points[(i + 1) % n] - p
        if after.cross(before).z <= 1e-9:
            raise PlateError("these sizes do not make a sensible plate outline")
        before.normalize()
        after.normalize()
        if r <= 0:
            starts.append(p)
            ends.append(p)
            arcs.append(None)
            continue
        half = before.getAngle(after) / 2.0
        setback = r / math.tan(half)
        middle = (before + after).normalize()
        starts.append(p + before * setback)
        ends.append(p + after * setback)
        arcs.append(p + middle * (r / math.sin(half) - r))

    edges = []
    for i in range(n):
        if arcs[i] is not None:
            edges.append(Part.Arc(starts[i], arcs[i], ends[i]).toShape())
        j = (i + 1) % n
        gap = starts[j] - ends[i]
        if gap.dot(points[j] - points[i]) < -1e-9:
            raise PlateError("the corner radius is too big for this plate")
        if gap.Length > 1e-6:
            edges.append(Part.makeLine(ends[i], starts[j]))
    return Part.Wire(edges)
