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

"""Gusset plates: triangular stiffeners welded between two anchors.

Two anchor flavors are supported by a single Gusset object:

    AnchorKind = "TubeTube"     plate spans two tubes meeting at a node
    AnchorKind = "TubeSurface"  plate spans a tube and a face / mesh face

A gusset is parametric:
    - the plane it lives on is solved from the anchors
    - its outline is built from edges tangent (or coplanar) to each anchor
    - optional lightening hole, edge fillet, weld-relief notches
"""

import FreeCAD
import Part

from tubing.workbench import icon_path


ANCHOR_TUBE_TUBE = "TubeTube"
ANCHOR_TUBE_SURFACE = "TubeSurface"
ANCHOR_KINDS = [ANCHOR_TUBE_TUBE, ANCHOR_TUBE_SURFACE]

CORNERS_NONE = "None"
CORNERS_FREE = "FreeCorners"
CORNERS_ALL = "AllCorners"
CORNER_MODES = [CORNERS_NONE, CORNERS_FREE, CORNERS_ALL]

DIMPLE_ROUNDED = "Rounded"
DIMPLE_FLAT45 = "Flat45"
DIMPLE_PROFILES = [DIMPLE_ROUNDED, DIMPLE_FLAT45]


class Gusset:
    Type = "Tubing::Gusset"

    def __init__(self, obj):
        obj.Proxy = self

        obj.addProperty("App::PropertyEnumeration", "AnchorKind", "Gusset",
                        "TubeTube or TubeSurface")
        obj.AnchorKind = ANCHOR_KINDS
        obj.AnchorKind = ANCHOR_TUBE_TUBE

        obj.addProperty("App::PropertyLink", "TubeA", "Anchors",
                        "First tube (always required)")
        obj.addProperty("App::PropertyLink", "TubeB", "Anchors",
                        "Second tube; used when AnchorKind = TubeTube")
        obj.addProperty("App::PropertyLinkSub", "Surface", "Anchors",
                        "Face or mesh face; used when AnchorKind = TubeSurface")

        obj.addProperty("App::PropertyLength", "Thickness", "Plate",
                        "Plate thickness").Thickness = "0.090 in"
        obj.addProperty("App::PropertyLength", "LegA", "Plate",
                        "Weld leg length along TubeA").LegA = "2.0 in"
        obj.addProperty("App::PropertyLength", "LegB", "Plate",
                        "Weld leg length along TubeB / surface").LegB = "2.0 in"
        obj.addProperty("App::PropertyLength", "EdgeRadius", "Plate",
                        "Fillet radius on the free hypotenuse edge").EdgeRadius = "0.5 in"
        obj.addProperty("App::PropertyLength", "WeldRelief", "Plate",
                        "Pull-back at the tangent corner so the weld can wrap").WeldRelief = "0.060 in"

        obj.addProperty("App::PropertyBool", "LighteningHole", "Plate",
                        "Add a lightening hole in the plate").LighteningHole = False
        obj.addProperty("App::PropertyLength", "LighteningHoleDiameter", "Plate",
                        "Diameter of the lightening hole").LighteningHoleDiameter = "1.0 in"

        obj.addProperty("App::PropertyEnumeration", "CornerCutouts", "Plate",
                        "Inspection cutouts at corners")
        obj.CornerCutouts = CORNER_MODES
        obj.CornerCutouts = CORNERS_NONE  # off until geometry impl lands
        obj.addProperty("App::PropertyLength", "CornerCutoutRadius", "Plate",
                        "Radius of the corner inspection cutout").CornerCutoutRadius = "0.25 in"

        obj.addProperty("App::PropertyPythonObject", "DimpleDies", "Dimples",
                        "List of dimples: [{u, v, diameter_mm, flange_mm, profile}]")
        obj.DimpleDies = []
        obj.addProperty("App::PropertyEnumeration", "DimpleDefaultProfile", "Dimples",
                        "Default profile when adding new dimples")
        obj.DimpleDefaultProfile = DIMPLE_PROFILES
        obj.DimpleDefaultProfile = DIMPLE_ROUNDED

        obj.addProperty("App::PropertyString", "Material", "Plate",
                        "Plate material spec").Material = "1020 sheet"

        obj.addProperty("App::PropertyArea", "FlatArea", "Output",
                        "Surface area, one side")
        obj.setEditorMode("FlatArea", 1)
        self.onChanged(obj, "AnchorKind")

    # --- lifecycle --------------------------------------------------------

    def onChanged(self, obj, prop):
        # FlatArea is added last; before that the object is half built.
        if prop == "AnchorKind" and hasattr(obj, "FlatArea"):
            kind = obj.AnchorKind
            obj.setEditorMode("TubeB", 0 if kind == ANCHOR_TUBE_TUBE else 2)
            obj.setEditorMode("Surface", 0 if kind == ANCHOR_TUBE_SURFACE else 2)

    def execute(self, obj):
        # Clear first so a failed build cannot keep an outdated plate.
        obj.Shape = Part.Shape()
        obj.FlatArea = 0.0
        shape = self._build_shape(obj)
        if shape is not None:
            obj.Shape = shape
            obj.FlatArea = shape.Volume / float(obj.Thickness)

    # --- geometry ---------------------------------------------------------

    def _build_shape(self, obj):
        if obj.AnchorKind == ANCHOR_TUBE_TUBE:
            return self._build_tube_tube(obj)
        return self._build_tube_surface(obj)

    def _build_tube_tube(self, obj):
        if obj.TubeA is None or obj.TubeB is None:
            return None
        axis_a, p_a = _tube_axis(obj.TubeA)
        axis_b, p_b = _tube_axis(obj.TubeB)
        if axis_a is None or axis_b is None:
            return None

        node = _closest_point(p_a, axis_a, p_b, axis_b)
        if node is None:
            return None

        # Plate plane: contains the two tube axes (or is the best-fit
        # plane through them when they are skew).
        normal = axis_a.cross(axis_b)
        if normal.Length < 1e-6:
            # parallel tubes; pick any perpendicular for now.
            normal = _perp(axis_a)
        normal.normalize()

        leg_a = float(obj.LegA)
        leg_b = float(obj.LegB)
        relief = float(obj.WeldRelief)

        # Weld-line endpoints on the two tubes, offset from the node.
        p1 = node + axis_a.normalize() * leg_a
        p2 = node + axis_b.normalize() * leg_b
        p0 = node - (axis_a + axis_b).normalize() * relief

        outline = _triangle_with_fillet(
            [p0, p1, p2], float(obj.EdgeRadius)
        )
        if outline is None:
            return None
        face = Part.Face(outline)
        face = _apply_corner_cutouts(
            face, [p0, p1, p2],
            mode=obj.CornerCutouts,
            radius=float(obj.CornerCutoutRadius),
        )
        if obj.LighteningHole:
            face = _punch_lightening_hole(
                face, float(obj.LighteningHoleDiameter), [p0, p1, p2]
            )
        solid = face.extrude(normal * float(obj.Thickness))
        for d in obj.DimpleDies:
            solid = _apply_dimple(solid, face, normal,
                                  float(obj.Thickness), d)
        return solid

    def _build_tube_surface(self, obj):
        if obj.TubeA is None or obj.Surface is None:
            return None
        # Real impl:
        #   1. Resolve the referenced sub-element to a Part.Face (sheet)
        #      or to a triangle on a Mesh (chassis scan). For meshes,
        #      convert the picked triangle to a plane.
        #   2. Project the tube axis onto that plane.
        #   3. Build a triangle as in _build_tube_tube but with the
        #      "TubeB" leg replaced by an edge along the projected
        #      footprint on the surface.
        FreeCAD.Console.PrintMessage(
            "Gusset._build_tube_surface stub: tube->surface gussets TBD.\n"
        )
        return None


# --- helpers -------------------------------------------------------------

def _tube_axis(tube_obj):
    """Best-effort axis + a point on it for a Tube object.

    Uses the first edge of the underlying path; good enough for straight
    legs that meet at a node, which is the common case for gussets.
    """
    if tube_obj is None or not hasattr(tube_obj, "Path") or tube_obj.Path is None:
        return None, None
    shape = getattr(tube_obj.Path, "Shape", None)
    if shape is None or not shape.Edges:
        return None, None
    edge = shape.Edges[0]
    p0 = edge.Vertexes[0].Point
    p1 = edge.Vertexes[-1].Point
    axis = p1.sub(p0)
    if axis.Length < 1e-9:
        return None, None
    return axis, p0


def _closest_point(p_a, d_a, p_b, d_b):
    """Closest point between two infinite lines, returned as the
    midpoint of the common perpendicular (or the exact intersection if
    they meet)."""
    w0 = p_a.sub(p_b)
    a = d_a.dot(d_a)
    b = d_a.dot(d_b)
    c = d_b.dot(d_b)
    d = d_a.dot(w0)
    e = d_b.dot(w0)
    denom = a * c - b * b
    if abs(denom) < 1e-9:
        return p_a
    sc = (b * e - c * d) / denom
    tc = (a * e - b * d) / denom
    closest_a = p_a + d_a * sc
    closest_b = p_b + d_b * tc
    return (closest_a + closest_b) * 0.5


def _perp(v):
    """Any unit vector perpendicular to v."""
    if abs(v.x) < 0.9:
        return v.cross(FreeCAD.Vector(1, 0, 0)).normalize()
    return v.cross(FreeCAD.Vector(0, 1, 0)).normalize()


def _triangle_with_fillet(points, radius):
    """Build a triangular wire from three points; fillet the corner
    opposite the weld-relief notch.

    Real impl will fillet the corner farthest from the node so the
    free edge gets the radius. When radius <= 0 we return the plain
    triangle, which is geometrically valid (just sharper).
    """
    if len(points) != 3:
        return None
    edges = [
        Part.makeLine(points[i], points[(i + 1) % 3]) for i in range(3)
    ]
    if radius > 0:
        raise RuntimeError(
            f"Free-edge fillet not yet implemented (radius={radius})"
        )
    return Part.Wire(edges)


def _punch_lightening_hole(face, diameter, points):
    """Cut a circular hole near the centroid of the triangle.

    Real impl will compute the inscribed-circle center, ensure
    clearance to all three edges, and subtract a circular face.
    """
    if diameter <= 0:
        return face
    raise RuntimeError(
        f"Lightening hole geometry not yet implemented "
        f"(diameter={diameter}, corners={points})"
    )


def _apply_corner_cutouts(face, points, mode, radius):
    """Subtract circular pockets at the requested corners.

    A corner cutout is a half-moon notch on the corner vertex, big
    enough to expose the weld termination for visual inspection.
    "FreeCorners" cuts the two non-node corners; "AllCorners" also
    cuts the node corner (in addition to the WeldRelief pull-back).

    Real impl will, per chosen corner, build a circle of `radius`
    centered on the corner and subtract its overlap with the face.
    """
    if mode == CORNERS_NONE or radius <= 0:
        return face
    raise RuntimeError(
        f"Corner cutouts mode={mode!r} not yet implemented "
        f"(radius={radius}, corners={points})"
    )


def _apply_dimple(solid, face, normal, thickness, dimple):
    """Apply one dimple-die feature.

    A dimple is a hole through the plate surrounded by a raised
    flange formed by a punch+die. We model the finished geometry:

        Rounded   flange follows a quarter-torus from the hole edge,
                  topped by a flat or rounded crown
        Flat45    flange is a conical frustum at 45 degrees from the
                  plate, of height = flange height

    `dimple` is a dict: {u, v, diameter_mm, flange_mm, profile}
    where (u, v) is the 2D placement within the gusset plane,
    measured from the centroid of the triangle.
    """
    raise RuntimeError(
        f"Dimple die geometry not yet implemented "
        f"(dimple={dimple}, plate_thickness={thickness}, "
        f"face={face}, normal={normal}, solid={solid})"
    )


# --- view provider + factory --------------------------------------------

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


def create(doc, tube_a=None, tube_b=None, surface=None, name="Gusset"):
    obj = doc.addObject("Part::FeaturePython", name)
    Gusset(obj)
    if FreeCAD.GuiUp:
        ViewProviderGusset(obj.ViewObject)
    if tube_a is not None:
        obj.TubeA = tube_a
    if surface is not None:
        obj.AnchorKind = ANCHOR_TUBE_SURFACE
        obj.Surface = surface
    elif tube_b is not None:
        obj.AnchorKind = ANCHOR_TUBE_TUBE
        obj.TubeB = tube_b
    doc.recompute()
    return obj
