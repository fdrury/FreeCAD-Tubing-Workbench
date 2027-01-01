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

"""Work out a tube's straights and bends from its centerline path.

A path is an open chain of straight lines and circular arcs. A sharp
corner between two lines becomes a bend of the tube's own CLR; an arc
that is already in the path (a filleted sketch) is a bend of the arc's
radius. Everything the shop needs is derived from the result, so it
cannot disagree with the 3D shape.
"""

from __future__ import annotations

import math

import Part

LENGTH_TOL = 1e-4  # mm
ANGLE_TOL = 1e-3  # radians, about 0.06 degrees


class PathError(ValueError):
    """The path cannot be made from one bent tube."""


class Layout:
    """Straights and bends of one tube, from its start to its end.

    straights   straight lengths in mm, always len(bends) + 1 entries
    bends       [{"angle_deg", "rotation_deg", "clr_mm"}, ...];
                rotation_deg is the roll of the bend plane relative to
                the previous bend, right-handed about the direction of
                travel from start to end (0 for the first bend)
    wire        the centerline, with sharp corners rounded
    elements    the lines and bends of the centerline, in order
    """

    def __init__(self, straights, bends, wire, elements):
        self.straights = straights
        self.bends = bends
        self.wire = wire
        self.elements = elements

    def points(self):
        """Ends and middles of every line and bend, in order."""
        out = [self.elements[0].start]
        for el in self.elements:
            middle = el.point(0.5) if isinstance(el, _Bend) else (el.start + el.end) * 0.5
            out += [middle, el.end]
        return out


class _Line:
    def __init__(self, start, end):
        self.start = start
        self.end = end
        self.direction = _unit(end - start)

    tangent_in = tangent_out = property(lambda self: self.direction)

    @property
    def length(self):
        # Signed, so a line trimmed past its own end comes out negative.
        return (self.end - self.start).dot(self.direction)

    def distance(self, p, before=0.0, after=0.0):
        """Distance from p, with the line extended by `before` and `after`."""
        along = (p - self.start).dot(self.direction)
        along = min(max(along, -before), self.length + after)
        return (p - self.start - self.direction * along).Length


class _Bend:
    def __init__(self, start, center, normal, angle):
        self.start = start
        self.center = center
        self.normal = normal
        self.angle = angle  # radians

    @property
    def radius(self):
        return (self.start - self.center).Length

    def point(self, fraction):
        x = self.start - self.center
        y = self.normal.cross(x)
        a = self.angle * fraction
        return self.center + x * math.cos(a) + y * math.sin(a)

    @property
    def end(self):
        return self.point(1.0)

    def distance(self, p):
        x = _unit(self.start - self.center)
        rel = p - self.center
        u, v = rel.dot(x), rel.dot(self.normal.cross(x))
        if math.atan2(v, u) % (2.0 * math.pi) <= self.angle:
            return math.hypot(math.hypot(u, v) - self.radius, rel.dot(self.normal))
        return min((p - self.start).Length, (p - self.end).Length)

    @property
    def tangent_in(self):
        return _unit(self.normal.cross(self.start - self.center))

    @property
    def tangent_out(self):
        return _unit(self.normal.cross(self.end - self.center))


def shape_of(obj):
    """Shape of a path object in global coordinates, or PathError."""
    shape = getattr(obj, "Shape", None)
    if shape is None or shape.isNull() or not shape.Edges:
        raise PathError(f"{obj.Label} has no lines to follow")
    if shape.Faces:
        raise PathError(f"{obj.Label} is a surface or solid, not a sketch or wire")
    return global_shape(obj)


def global_shape(obj):
    """A copy of an object's Shape in global coordinates."""
    shape = obj.Shape.copy()
    shape.Placement = container(obj) * shape.Placement
    return shape


def edges_of(obj):
    """Edges of a document object usable as a path, in global coordinates."""
    return shape_of(obj).Edges


def place(obj, shape):
    """Give `obj` a shape that is in global coordinates.

    While an object recomputes, FreeCAD moves its shape to the object's own
    Placement, so the two have to be set together.
    """
    shape = relative_to(shape, obj)
    obj.Placement = shape.Placement
    obj.Shape = shape


def relative_to(shape, obj):
    """Move a global shape into the Body or Part that holds `obj`."""
    shape.Placement = container(obj).inverse() * shape.Placement
    return shape


def container(obj):
    """Placement of whatever Body or Part `obj` sits in."""
    return obj.getGlobalPlacement() * obj.Placement.inverse()


def check(edges):
    """Raise PathError if `edges` cannot be a tube path at any bend radius."""
    _round_corners(_merge([_element(*step) for step in _chain(edges)]), 0.0)


def analyze(edges, clr):
    """Return the Layout of a tube following `edges`."""
    elements = _merge([_element(*step) for step in _chain(edges)])
    elements = _round_corners(elements, clr)

    straights = [0.0]
    bends = []
    previous = None
    for el in elements:
        if isinstance(el, _Line):
            straights[-1] = max(0.0, el.length)
            continue
        roll = 0.0
        if previous is not None:
            roll = angle_about(previous.normal, el.normal, el.tangent_in)
        bends.append({
            "angle_deg": math.degrees(el.angle),
            "rotation_deg": roll,
            "clr_mm": el.radius,
        })
        straights.append(0.0)
        previous = el
    return Layout(straights, bends, _wire(elements), elements)


def angle_about(u, v, axis):
    """Degrees from u to v, right-handed about `axis`; more than -180, up to 180."""
    angle = math.degrees(math.atan2(axis.dot(u.cross(v)), u.dot(v)))
    return 180.0 if angle <= -180.0 + 1e-6 else angle


# --- helpers -------------------------------------------------------------

def _unit(v):
    return v * (1.0 / v.Length)


def _angle(u, v):
    return math.atan2(u.cross(v).Length, u.dot(v))


def _chain(edges):
    """Order edges end to end as [(edge, start, end), ...].

    Starts from the free end nearest the front of the edge list, so the
    tube runs in the direction the path was drawn.
    """
    todo = []
    for edge in edges:
        a = edge.valueAt(edge.FirstParameter)
        b = edge.valueAt(edge.LastParameter)
        if edge.Length > LENGTH_TOL:
            todo.append((edge, a, b))
    if not todo:
        raise PathError("the path has no length")

    def meets(p, q):
        return (p - q).Length <= LENGTH_TOL

    def count(p):
        return sum(meets(p, a) + meets(p, b) for _, a, b in todo)

    ends = [p for _, a, b in todo for p in (a, b)]
    if any(count(p) > 2 for p in ends):
        raise PathError("the path branches; use one sketch or wire per tube")
    free = [p for p in ends if count(p) == 1]
    if not free:
        raise PathError("the path is a closed loop; a tube needs two ends")
    if len(free) > 2:
        raise PathError("the path is in separate pieces")

    here = free[0]
    ordered = []
    while todo:
        step = next((s for s in todo if meets(s[1], here) or meets(s[2], here)), None)
        if step is None:
            raise PathError("the path is in separate pieces")
        todo.remove(step)
        edge, a, b = step
        if not meets(a, here):
            a, b = b, a
        ordered.append((edge, a, b))
        here = b
    return ordered


def _element(edge, start, end):
    curve = edge.Curve
    if isinstance(curve, (Part.Line, Part.LineSegment)):
        return _Line(start, end)
    if isinstance(curve, Part.Circle):
        mid = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2.0)
        x = start - curve.Center
        normal = _unit(x.cross(mid - curve.Center))
        return _Bend(start, curve.Center, normal,
                     abs(edge.LastParameter - edge.FirstParameter))
    raise PathError("the path may only contain straight lines and circular arcs")


def _merge(elements):
    """Join lines or arcs that merely continue the previous one."""
    out = [elements[0]]
    for el in elements[1:]:
        last = out[-1]
        smooth = _angle(last.tangent_out, el.tangent_in) <= ANGLE_TOL
        if smooth and isinstance(last, _Line) and isinstance(el, _Line):
            out[-1] = _Line(last.start, el.end)
        elif (smooth and isinstance(last, _Bend) and isinstance(el, _Bend)
                and (last.center - el.center).Length <= LENGTH_TOL
                and last.normal.dot(el.normal) > 0):
            out[-1] = _Bend(last.start, last.center, last.normal,
                            last.angle + el.angle)
        else:
            out.append(el)
    return out


def _round_corners(elements, clr):
    out = [elements[0]]
    for el in elements[1:]:
        last = out[-1]
        corner = _angle(last.tangent_out, el.tangent_in)
        if corner > ANGLE_TOL:
            if not (isinstance(last, _Line) and isinstance(el, _Line)):
                raise PathError("an arc in the path is not tangent to its neighbour")
            if corner > math.pi - ANGLE_TOL:
                raise PathError("the path doubles back on itself")
            out.append(_corner_bend(last, el, corner, clr))
        out.append(el)

    number = 0
    for el in out:
        if isinstance(el, _Line):
            number += 1
            if el.length < -LENGTH_TOL:
                raise PathError(
                    f"straight {number} is {-el.length:.1f} mm too short for the "
                    f"bends next to it; use a smaller bend radius or a longer leg")
    # A leg used up entirely by its bends leaves no line to draw.
    return [el for el in out
            if isinstance(el, _Bend) or el.length > LENGTH_TOL]


def _corner_bend(before, after, angle, clr):
    """Trim two lines back from their corner and return the bend between."""
    normal = _unit(before.direction.cross(after.direction))
    setback = clr * math.tan(angle / 2.0)
    before.end = before.end - before.direction * setback
    after.start = after.start + after.direction * setback
    center = before.end + normal.cross(before.direction) * clr
    return _Bend(before.end, center, normal, angle)


def _wire(elements):
    edges = []
    for el in elements:
        if isinstance(el, _Line):
            edges.append(Part.makeLine(el.start, el.end))
        else:
            edges.append(Part.Arc(el.start, el.point(0.5), el.end).toShape())
    return Part.Wire(edges)
