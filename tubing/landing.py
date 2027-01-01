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

"""Landings: what a tube end stands on where it meets the chassis.

    Plate   flat sheet welded to the chassis
    Box     hollow standoff made from sheet or square tube
    Block   solid standoff

The chassis can be a face of a CAD model or a scanned mesh.
"""

from __future__ import annotations

import math

import FreeCAD
import Part

from tubing import path as path_mod
from tubing import tube as tube_mod
from tubing.plate import Plate, PlateError
from tubing.workbench import icon_path

KIND_PLATE = "Plate"
KIND_BOX = "Box"
KIND_BLOCK = "Block"
KINDS = [KIND_PLATE, KIND_BOX, KIND_BLOCK]
ENDS = ["Start", "End"]

MIN_SLOPE = 0.17  # about 10 degrees between tube and surface


class LandingError(ValueError):
    """The tube cannot land here."""


def surface_at(surface, point, direction, radius):
    """Where a line meets a chassis surface: (point, normal), global.

    `surface` is an (object, sub-element names) pair. Of several crossings
    the one nearest to `point` counts. On a mesh, the normal is averaged
    over `radius` to even out the roughness of a scan.
    """
    obj, subs = surface
    if hasattr(obj, "Mesh"):
        found = _mesh_hit(obj, point, direction, radius)
    else:
        found = _face_hit(obj, subs, point, direction)
    if found is None:
        raise LandingError("the tube's centerline does not reach this surface")
    return found


def _face_hit(obj, subs, point, direction):
    shape = path_mod.global_shape(obj)
    # "Pad.Face3" and "Face3" both name a face of this object's own shape.
    faces = [shape.getElement(s.rsplit(".", 1)[-1]) for s in subs if s] or shape.Faces
    faces = [f for f in faces if isinstance(f, Part.Face)]
    if not faces:
        raise LandingError("pick a face for the tube to land on")
    size = shape.BoundBox.DiagonalLength + (shape.BoundBox.Center - point).Length + 1.0
    line = Part.makeLine(point - direction * size, point + direction * size)
    hits = [(v.Point, f) for f in faces for v in f.section(line).Vertexes]
    if not hits:
        return None
    hit, face = min(hits, key=lambda h: (h[0] - point).Length)
    return hit, face.normalAt(*face.Surface.parameter(hit))


def _mesh_hit(obj, point, direction, radius):
    import numpy as np

    points, facets = obj.Mesh.Topology
    if not facets:
        raise LandingError("the mesh is empty")
    # Mesh.Topology includes the object's own Placement already.
    move = path_mod.container(obj)
    corners = np.array([tuple(move.multVec(p)) for p in points])[np.array(facets)]
    a, ab, ac = corners[:, 0], corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    start, along = np.array(tuple(point)), np.array(tuple(direction))

    # Moller-Trumbore, for every facet at once.
    p = np.cross(along, ac)
    det = (ab * p).sum(axis=1)
    usable = np.abs(det) > 1e-12
    inverse = np.where(usable, 1.0 / np.where(usable, det, 1.0), 0.0)
    offset = start - a
    u = (offset * p).sum(axis=1) * inverse
    q = np.cross(offset, ab)
    v = (q @ along) * inverse
    inside = usable & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9)
    if not inside.any():
        return None
    distance = (ac * q).sum(axis=1) * inverse
    distance = np.where(inside, distance, np.inf)
    nearest = int(np.argmin(np.abs(distance)))
    hit = start + along * distance[nearest]

    # Facet cross products are already weighted by area.
    normals = np.cross(ab, ac)
    near = np.linalg.norm(corners.mean(axis=1) - hit, axis=1) <= radius
    near[nearest] = True
    same_side = normals @ normals[nearest] > 0
    normal = normals[near & same_side].sum(axis=0)
    return (FreeCAD.Vector(*hit),
            FreeCAD.Vector(*(normal / np.linalg.norm(normal))))


class Seat:
    """Where and how one tube end meets its landing, in global coordinates.

    center      on the chassis, below where the centerline meets the top
    normal      away from the chassis
    forward     along the landing's length
    overlap     how far the centerline runs on past the top of the landing
    slope       sine of the angle between tube and surface
    """

    def __init__(self, layout, end, surface, height, radius, rotation=0.0):
        tip, axis = tube_end(layout, end)
        hit, normal = surface_at(surface, tip, axis, radius)
        if normal.dot(axis) > 0:
            normal = normal * -1.0
        self.slope = -normal.dot(axis)
        if self.slope < MIN_SLOPE:
            raise LandingError("the tube runs almost along this surface")
        above = height - (tip - hit).dot(normal)
        self.overlap = above / self.slope
        self.center = tip - axis * self.overlap - normal * height
        self.normal = normal
        self.height = height

        lean = axis - normal * axis.dot(normal)
        if lean.Length < 0.01:  # upright tube: line the landing up with X, or Y
            guide = FreeCAD.Vector(1, 0, 0)
            if abs(normal.x) > 0.9:
                guide = FreeCAD.Vector(0, 1, 0)
            lean = guide - normal * guide.dot(normal)
        turn = FreeCAD.Rotation(normal, rotation)
        self.forward = turn.multVec(lean.normalize())

    @property
    def top(self):
        return self.center + self.normal * self.height

    def placement(self):
        return FreeCAD.Placement(self.center, FreeCAD.Rotation(
            self.forward, self.normal.cross(self.forward), self.normal, "ZXY"))


def tube_end(layout, end):
    """(tip, outward axis) of one end of a tube."""
    if end == "Start":
        first = layout.elements[0]
        return first.start, first.tangent_in * -1.0
    last = layout.elements[-1]
    return last.end, last.tangent_out


def nearest_end(tube, surface):
    """The end of a Tube object that is closest to a surface along its axis."""
    layout = tube_mod.layout(tube)
    found = []
    for end in ENDS:
        tip, axis = tube_end(layout, end)
        try:
            hit, _ = surface_at(surface, tip, axis, 1.0)
        except LandingError:
            continue
        found.append(((hit - tip).Length, end))
    if not found:
        raise LandingError("neither end of the tube points at this surface")
    return min(found)[1]


def rectangle(length, width, radius, thickness):
    """A Plate centered on the origin."""
    x, y = length / 2.0, width / 2.0
    if min(x, y) <= 0:
        raise PlateError("the landing needs a length and a width")
    V = FreeCAD.Vector
    return Plate([V(-x, -y, 0), V(x, -y, 0), V(x, y, 0), V(-x, y, 0)],
                 [radius] * 4, thickness)


class Landing:
    """What one end of a tube stands on."""

    Type = "Tubing::Landing"

    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyEnumeration", "Kind", "Landing",
                        "Plate: flat sheet. Box: hollow standoff. Block: solid standoff")
        obj.Kind = KINDS
        obj.addProperty("App::PropertyLinkGlobal", "Tube", "Landing",
                        "Tube whose end lands here")
        obj.addProperty("App::PropertyEnumeration", "TubeEnd", "Landing",
                        "Which end of the tube lands here")
        obj.TubeEnd = ENDS
        obj.addProperty("App::PropertyLinkSubGlobal", "Surface", "Landing",
                        "Chassis face, or a mesh, that the landing is welded to")
        for name, default, tip in (
                ("Length", "4.0 in", "Length on the chassis, in the direction the tube leans"),
                ("Width", "4.0 in", "Width on the chassis"),
                ("CornerRadius", "0.25 in", "Rounding of the corners"),
                ("PlateThickness", "0.120 in", "Thickness of a Plate"),
                ("StandoffHeight", "1.0 in", "Height of a Box or Block"),
                ("StandoffWall", "0.120 in", "Wall thickness of a Box")):
            obj.addProperty("App::PropertyLength", name, "Size", tip)
            setattr(obj, name, default)
        obj.addProperty("App::PropertyAngle", "Rotation", "Size",
                        "Turns the landing on the chassis")
        obj.addProperty("App::PropertyBool", "CappedTop", "Size",
                        "Close the top of a Box, where the tube is welded").CappedTop = True
        obj.addProperty("App::PropertyBool", "CappedBottom", "Size",
                        "Close the bottom of a Box").CappedBottom = False
        obj.addProperty("App::PropertyString", "Material", "Landing",
                        "Material spec").Material = "1020"
        obj.addProperty("App::PropertyDistance", "TubeOverlap", "Output",
                        "How far the tube's path runs past the top of the landing. "
                        "Negative if it stops short")
        obj.addProperty("App::PropertyArea", "Footprint", "Output",
                        "Area covered on the chassis")
        for name in ("TubeOverlap", "Footprint"):
            obj.setEditorMode(name, 1)
        self._update_editor_modes(obj)

    def onChanged(self, obj, prop):
        # Footprint is added last; before that the object is half built.
        if prop == "Kind" and hasattr(obj, "Footprint"):
            self._update_editor_modes(obj)

    def _update_editor_modes(self, obj):
        shown, hidden = 0, 2
        for name, kinds in (("PlateThickness", [KIND_PLATE]),
                            ("StandoffHeight", [KIND_BOX, KIND_BLOCK]),
                            ("StandoffWall", [KIND_BOX]),
                            ("CappedTop", [KIND_BOX]),
                            ("CappedBottom", [KIND_BOX])):
            obj.setEditorMode(name, shown if obj.Kind in kinds else hidden)

    def execute(self, obj):
        # Clear first so a failed build cannot keep an outdated landing.
        obj.Shape = Part.Shape()
        obj.TubeOverlap = 0.0
        obj.Footprint = 0.0
        seat = seat_of(obj)
        self._check_size(obj, seat)
        outline = _outline(obj)
        shape = outline.solid()
        if obj.Kind == KIND_BOX:
            shape = self._hollow(obj, shape)
        shape.Placement = seat.placement()
        path_mod.place(obj, shape)
        obj.TubeOverlap = seat.overlap
        obj.Footprint = outline.area()

    @staticmethod
    def _check_size(obj, seat):
        """The tube's footprint is an ellipse, stretched the way it leans."""
        radius = float(obj.Tube.OuterDiameter) / 2.0
        turn = math.radians(float(obj.Rotation))
        cos, sin = math.cos(turn), math.sin(turn)
        for name, x, y in (("Length", cos, sin), ("Width", sin, cos)):
            need = 2.0 * math.hypot(radius / seat.slope * x, radius * y)
            if float(getattr(obj, name)) < need - 1e-6:
                raise LandingError(
                    f"{obj.Label}: the tube overhangs the landing; {name} must be at "
                    f"least {need:.1f} mm")

    @staticmethod
    def _hollow(obj, shape):
        wall = float(obj.StandoffWall)
        height = float(obj.StandoffHeight)
        bottom = wall if obj.CappedBottom else 0.0
        inner_height = height - bottom - (wall if obj.CappedTop else 0.0)
        length, width = (float(getattr(obj, n)) - 2.0 * wall for n in ("Length", "Width"))
        if wall <= 0 or min(length, width, inner_height) <= 0:
            raise PlateError("the box needs a wall, and room inside it")
        inner = rectangle(length, width, max(0.0, float(obj.CornerRadius) - wall),
                          inner_height).solid()
        inner.translate(FreeCAD.Vector(0, 0, bottom))
        return shape.cut(inner)


def seat_of(obj):
    """The Seat of a Landing object."""
    if obj.Tube is None or not obj.Surface:
        raise LandingError(f"{obj.Label}: needs a tube and a chassis surface")
    radius = math.hypot(float(obj.Length), float(obj.Width)) / 2.0
    return Seat(tube_mod.layout(obj.Tube), obj.TubeEnd, obj.Surface, _height(obj),
                radius, float(obj.Rotation))


def flat_plate(obj):
    """The Plate of a Landing object, or None when it is a standoff."""
    return _outline(obj) if obj.Kind == KIND_PLATE else None


def _height(obj):
    return float(obj.PlateThickness if obj.Kind == KIND_PLATE else obj.StandoffHeight)


def _outline(obj):
    return rectangle(float(obj.Length), float(obj.Width), float(obj.CornerRadius),
                     _height(obj))


class ViewProviderLanding:
    def __init__(self, vobj):
        vobj.Proxy = self

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        return icon_path("landing.svg")

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def create(doc, tube, surface, tube_end="Start", name="Landing"):
    """Add a Landing; `surface` is (object, sub-element names)."""
    obj = doc.addObject("Part::FeaturePython", name)
    Landing(obj)
    if FreeCAD.GuiUp:
        ViewProviderLanding(obj.ViewObject)
    obj.Tube = tube
    obj.TubeEnd = tube_end
    obj.Surface = surface
    doc.recompute()
    return obj
