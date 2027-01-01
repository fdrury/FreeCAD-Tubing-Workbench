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

"""Gussets: flat plates welded into the corner between two tubes.

The plate lies in the plane of the two centerlines and its legs run along
the tubes' outer surfaces, starting from the point where those surfaces
meet.
"""

from __future__ import annotations

import math

import FreeCAD
import Part

from tubing import path as path_mod
from tubing import tube as tube_mod
from tubing.plate import Plate, PlateError
from tubing.workbench import icon_path

MIN_ANGLE = 15.0  # degrees

CUTOUTS_NONE = "None"
CUTOUTS_FREE = "Free corners"
CUTOUTS_ALL = "All corners"
CUTOUTS = [CUTOUTS_NONE, CUTOUTS_FREE, CUTOUTS_ALL]


class GussetError(ValueError):
    """These tubes do not form a corner that can take a gusset."""


class Corner:
    """One inside corner between two straight pieces of tube.

    point       where the two outer surfaces meet
    a, b        directions along tube A and tube B, away from the joint
    angle       between a and b, in degrees
    room_a/b    how long a leg along each tube can be
    """

    def __init__(self, point, a, b, angle, room_a, room_b):
        self.point = point
        self.a = a
        self.b = b
        self.angle = angle
        self.room_a = room_a
        self.room_b = room_b

    def placement(self):
        """Plate coordinates: X along tube A, tube B on the +Y side."""
        normal = self.a.cross(self.b).normalize()
        return FreeCAD.Placement(self.point, FreeCAD.Rotation(
            self.a, normal.cross(self.a), normal, "ZXY"))


def corners(layout_a, radius_a, layout_b, radius_b, thickness=0.0):
    """Inside corners where two tubes meet, tightest first.

    `thickness` is that of the plate that is to fit between them.
    """
    line_a, line_b = _nearest_straights(layout_a, layout_b)
    a, b = line_a.direction, line_b.direction
    cross = a.cross(b)
    if cross.Length < math.sin(math.radians(MIN_ANGLE)):
        raise GussetError("the tubes are too close to parallel for a gusset")

    # Nearest points of the two centerlines, measured along each.
    gap = line_b.start - line_a.start
    along_a = gap.cross(b).dot(cross) / cross.dot(cross)
    along_b = gap.cross(a).dot(cross) / cross.dot(cross)
    node_a = line_a.start + a * along_a
    node_b = line_b.start + b * along_b
    offset = (node_a - node_b).Length / 2.0
    slack = radius_a + radius_b
    if (offset >= min(radius_a, radius_b)
            or not -slack <= along_a <= line_a.length + slack
            or not -slack <= along_b <= line_b.length + slack):
        raise GussetError("the tubes do not meet on a straight part of both")

    # When the centerlines miss each other the plate goes halfway between,
    # where each tube's section is a little narrower than its diameter.
    widest = max(0.0, offset - thickness / 2.0)
    half_a = math.sqrt(radius_a ** 2 - widest ** 2)
    half_b = math.sqrt(radius_b ** 2 - widest ** 2)
    node = (node_a + node_b) * 0.5
    found = []
    for sign_a, metal_a in ((1, line_a.length - along_a), (-1, along_a)):
        for sign_b, metal_b in ((1, line_b.length - along_b), (-1, along_b)):
            u, v = a * sign_a, b * sign_b
            angle = u.getAngle(v)
            sin, cos = math.sin(angle), math.cos(angle)
            room_a = metal_a - (half_b + half_a * cos) / sin
            room_b = metal_b - (half_a + half_b * cos) / sin
            if min(room_a, room_b) > 1.0:
                point = node + u * (half_b / sin) + v * (half_a / sin)
                found.append(Corner(point, u, v, math.degrees(angle), room_a, room_b))
    if not found:
        raise GussetError("there is no room for a gusset between these tubes")
    # Rounded so that equal angles keep a stable order.
    return sorted(found, key=lambda c: round(c.angle, 3))


def plate(corner, leg_a, leg_b, tip, relief, radius, thickness, hole=0.0, flare=0.0,
          cutouts=CUTOUTS_NONE, cutout_radius=0.0):
    """The Plate for a Corner, in the coordinates of Corner.placement().

    Cutouts are round bites where a leg's weld ends, so that the end of the
    weld can be seen. At the inside corner one takes the place of the relief.
    """
    if cutouts == CUTOUTS_NONE or cutout_radius <= 0:
        cutouts, cutout_radius = CUTOUTS_NONE, 0.0
    inside = relief
    if cutouts == CUTOUTS_ALL:
        inside, relief = max(relief, cutout_radius), 0.0
    for name, leg, room in (("A", leg_a, corner.room_a), ("B", leg_b, corner.room_b)):
        if leg > room + 1e-6:
            raise PlateError(
                f"leg {name} is too long; there is {room:.1f} mm of straight tube")
        if leg <= inside + cutout_radius:
            raise PlateError(
                f"leg {name} must be longer than the corner relief and cutouts together")
    if 0 < tip <= cutout_radius:
        raise PlateError("the corner cutouts must be smaller than the tip width")
    V = FreeCAD.Vector
    phi = math.radians(corner.angle)
    along_b = V(math.cos(phi), math.sin(phi), 0)
    off_b = V(math.sin(phi), -math.cos(phi), 0)
    tip_a = V(leg_a, tip, 0)
    tip_b = along_b * leg_b + off_b * tip
    points = [V(relief, 0, 0)]
    radii = [0.0]
    if tip > 0:
        points += [V(leg_a, 0, 0), tip_a, tip_b, along_b * leg_b]
        radii += [0.0, radius, radius, 0.0]
    else:
        points += [tip_a, tip_b]
        radii += [radius, radius]
    if relief > 0:
        points.append(along_b * relief)
        radii.append(0.0)

    spot = None
    if hole > 0:
        # Center of the largest circle touching both legs and the free edge.
        edge = (tip_b - tip_a).normalize()
        out = V(edge.y, -edge.x, 0)
        middle = V(math.cos(phi / 2), math.sin(phi / 2), 0)
        reach = tip_a.dot(out) / (math.sin(phi / 2) + middle.dot(out))
        spot = (middle * reach, hole, flare)
    bites = []
    if cutouts != CUTOUTS_NONE:
        bites = [(V(leg_a, 0, 0), cutout_radius), (along_b * leg_b, cutout_radius)]
    if cutouts == CUTOUTS_ALL:
        bites.append((V(), inside))
    return Plate(points, radii, thickness, spot, bites)


def _nearest_straights(layout_a, layout_b):
    def straights(layout):
        return [(el, Part.makeLine(el.start, el.end)) for el in layout.elements
                if not hasattr(el, "angle")]

    pairs = [(line_a.distToShape(line_b)[0], a, b)
             for a, line_a in straights(layout_a) for b, line_b in straights(layout_b)]
    if not pairs:
        raise GussetError("both tubes need a straight part where they meet")
    _, a, b = min(pairs, key=lambda p: round(p[0], 6))
    return a, b


class Gusset:
    """A plate in one of the corners between TubeA and TubeB."""

    Type = "Tubing::Gusset"

    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyLinkGlobal", "TubeA", "Gusset", "First tube")
        obj.addProperty("App::PropertyLinkGlobal", "TubeB", "Gusset", "Second tube")
        obj.addProperty("App::PropertyIntegerConstraint", "Corner", "Gusset",
                        "Which corner of the joint to fill, counting from the tightest")
        obj.Corner = (1, 1, 4, 1)
        for name, default, tip in (
                ("LegA", "3.0 in", "Length of the plate along TubeA, from the inside corner"),
                ("LegB", "3.0 in", "Length of the plate along TubeB, from the inside corner"),
                ("Thickness", "0.090 in", "Plate thickness"),
                ("TipWidth", "0.5 in",
                 "Width of the square-cut tips at the ends of the legs; 0 for sharp points"),
                ("CornerRelief", "0.25 in",
                 "How much of the inside corner to cut off, to clear the tubes' own weld"),
                ("CornerRadius", "0.25 in", "Rounding at both ends of the free edge"),
                ("HoleDiameter", "0 in", "Finished hole in the middle of the plate; 0 for none"),
                ("FlareHeight", "0 in",
                 "How far a dimple die raises the edge of the hole; 0 for a plain hole")):
            obj.addProperty("App::PropertyLength", name, "Plate", tip)
            setattr(obj, name, default)
        self._add_cutouts(obj)
        obj.addProperty("App::PropertyString", "Material", "Plate",
                        "Plate material spec").Material = "1020 sheet"
        obj.addProperty("App::PropertyAngle", "JointAngle", "Output",
                        "Angle between the two tubes at this corner")
        obj.addProperty("App::PropertyArea", "PlateArea", "Output",
                        "Area of one side of the plate")
        for name in ("JointAngle", "PlateArea"):
            obj.setEditorMode(name, 1)

    @staticmethod
    def _add_cutouts(obj):
        obj.addProperty("App::PropertyEnumeration", "CornerCutouts", "Plate",
                        "Round inspection cutouts that show where the welds end. Free "
                        "corners: the far end of each leg. All corners: the inside corner "
                        "too. They shorten the welds")
        obj.CornerCutouts = CUTOUTS
        obj.addProperty("App::PropertyLength", "CornerCutoutRadius", "Plate",
                        "Radius of the corner cutouts").CornerCutoutRadius = "0.25 in"

    def onDocumentRestored(self, obj):
        # Files saved before there were cutouts.
        if not hasattr(obj, "CornerCutouts"):
            self._add_cutouts(obj)

    def execute(self, obj):
        # Clear first so a failed build cannot keep an outdated plate.
        obj.Shape = Part.Shape()
        obj.JointAngle = 0.0
        obj.PlateArea = 0.0
        corner = _corner_of(obj)
        flat = _plate_of(obj, corner)
        shape = flat.solid()
        # Center the plate on the tubes.
        middle = FreeCAD.Placement(
            FreeCAD.Vector(0, 0, -flat.thickness / 2.0), FreeCAD.Rotation())
        shape.Placement = corner.placement() * middle
        path_mod.place(obj, shape)
        obj.JointAngle = corner.angle
        obj.PlateArea = flat.area()


def flat_plate(obj):
    """The Plate of a Gusset object, for cutting patterns."""
    return _plate_of(obj, _corner_of(obj))


def corners_between(tube_a, tube_b, thickness=0.0):
    """Corners between two Tube objects, in global coordinates."""
    return corners(tube_mod.layout(tube_a), float(tube_a.OuterDiameter) / 2.0,
                   tube_mod.layout(tube_b), float(tube_b.OuterDiameter) / 2.0, thickness)


def _corner_of(obj):
    if obj.TubeA is None or obj.TubeB is None:
        raise GussetError(f"{obj.Label}: needs two tubes")
    found = corners_between(obj.TubeA, obj.TubeB, float(obj.Thickness))
    if obj.Corner > len(found):
        raise GussetError(f"{obj.Label}: this joint has only {len(found)} corner(s)")
    return found[obj.Corner - 1]


def _plate_of(obj, corner):
    return plate(
        corner, float(obj.LegA), float(obj.LegB), float(obj.TipWidth),
        float(obj.CornerRelief), float(obj.CornerRadius), float(obj.Thickness),
        float(obj.HoleDiameter), float(obj.FlareHeight),
        obj.CornerCutouts, float(obj.CornerCutoutRadius))


class ViewProviderGusset:
    def __init__(self, vobj):
        vobj.Proxy = self

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        return icon_path("gusset.svg")

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def create(doc, tube_a, tube_b, corner=1, name="Gusset"):
    obj = doc.addObject("Part::FeaturePython", name)
    Gusset(obj)
    if FreeCAD.GuiUp:
        ViewProviderGusset(obj.ViewObject)
    obj.TubeA = tube_a
    obj.TubeB = tube_b
    obj.Corner = corner
    doc.recompute()
    return obj
