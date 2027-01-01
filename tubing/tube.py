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

import math

import FreeCAD
import Part

from tubing import bend as bend_mod
from tubing import die as die_mod
from tubing import inspection
from tubing import mirror as mirror_mod
from tubing import path as path_mod
from tubing.workbench import icon_path


# What a mirrored tube takes over from the tube it mirrors.
SHARED = ("OuterDiameter", "WallThickness", "Die", "BendRadius", "Material",
          "InspectionHole", "InspectionHoleDistance", "InspectionHoleFrom")


class Tube:
    """Document object representing one bent tube.

    The wall is swept along the Path, an open sketch or wire. Bends are
    never entered by hand: they are derived from the Path each time the
    tube recomputes, so the cutsheet and bender sheet always describe
    the shape on screen.

    A tube with MirrorOf set has no Path or sizes of its own. It takes
    them from the other tube, reflected, and so follows its changes.
    """

    Type = "Tubing::Tube"

    def __init__(self, obj):
        obj.Proxy = self

        obj.addProperty("App::PropertyLinkGlobal", "Path", "Tube",
                        "Sketch or wire defining the tube centerline")
        obj.addProperty("App::PropertyLength", "OuterDiameter", "Tube",
                        "Tube outside diameter").OuterDiameter = "1.75 in"
        obj.addProperty("App::PropertyLength", "WallThickness", "Tube",
                        "Tube wall thickness").WallThickness = "0.120 in"
        obj.addProperty("App::PropertyLength", "BendRadius", "Tube",
                        "Centerline bend radius (CLR) used at sharp corners of the "
                        "Path; arcs in the Path keep their own radius"
                        ).BendRadius = "5.5 in"
        obj.addProperty("App::PropertyLinkGlobal", "Die", "Tube",
                        "Bender die. Sets BendRadius and, once calibrated, corrects "
                        "cut length, marks and bender angles")
        obj.addProperty("App::PropertyString", "Material", "Tube",
                        "Material spec (DOM 1020, 4130, etc.)").Material = "DOM 1020"

        self._add_inspection_hole(obj)

        obj.addProperty("App::PropertyLinkGlobal", "MirrorOf", "Mirror",
                        "Tube this one is a mirror image of")
        obj.addProperty("App::PropertyLinkGlobal", "MirrorPlaneObject", "Mirror",
                        "Datum plane used when MirrorPlane is Custom")
        obj.addProperty("App::PropertyEnumeration", "MirrorPlane", "Mirror",
                        "Plane to mirror across")
        obj.MirrorPlane = mirror_mod.PLANES

        obj.addProperty("App::PropertyLength", "DevelopedLength", "Output",
                        "Cut length including bend allowance")
        obj.addProperty("App::PropertyStringList", "BendTable", "Output",
                        "Bends in order from the start of the Path")
        for prop in ("DevelopedLength", "BendTable"):
            obj.setEditorMode(prop, 1)

        # Same data as BendTable, for code. Written by execute() only.
        obj.addProperty("App::PropertyPythonObject", "Bends", "Output",
                        "Derived: [{angle_deg, rotation_deg, clr_mm}, ...]")
        obj.addProperty("App::PropertyPythonObject", "Straights", "Output",
                        "Derived: straight lengths in mm, one more than Bends")
        obj.Bends = []
        obj.Straights = []
        self._update_editor_modes(obj)

    @staticmethod
    def _add_inspection_hole(obj):
        group = "Inspection Hole"
        obj.addProperty("App::PropertyLength", "InspectionHole", group,
                        "Diameter of a hole through one wall, for measuring the wall "
                        "thickness; 0 for none. Your rulebook says what size, which tubes "
                        "and how far from welds and bends").InspectionHole = 0.0
        obj.addProperty("App::PropertyLength", "InspectionHoleDistance", group,
                        "From the end of the Path to the hole, along the centerline of the "
                        "finished tube").InspectionHoleDistance = "6 in"
        obj.addProperty("App::PropertyEnumeration", "InspectionHoleFrom", group,
                        "Which end of the Path the distance is measured from")
        obj.InspectionHoleFrom = inspection.ENDS
        obj.addProperty("App::PropertyAngle", "InspectionHoleAngle", group,
                        "Angle around the tube. 0 is the outside of the first bend from "
                        "that end, or the top of a straight tube. Positive is "
                        "counter-clockwise when looking from the end of the tube back "
                        "toward its start")
        obj.addProperty("App::PropertyString", "InspectionHoleNote", group,
                        "Where the hole ended up")
        obj.setEditorMode("InspectionHoleNote", 1)

    def onDocumentRestored(self, obj):
        # Files saved before there were inspection holes.
        if not hasattr(obj, "InspectionHole"):
            self._add_inspection_hole(obj)
            self._update_editor_modes(obj)

    def onChanged(self, obj, prop):
        # Straights is added last; before that the object is half built.
        if (prop in ("Die", "MirrorOf") and hasattr(obj, "Straights")
                and hasattr(obj, "InspectionHole")):
            self._update_editor_modes(obj)

    def _update_editor_modes(self, obj):
        editable, read_only, hidden = 0, 1, 2
        mirrored = obj.MirrorOf is not None
        for prop in SHARED + ("InspectionHoleAngle",):
            obj.setEditorMode(prop, read_only if mirrored else editable)
        if obj.Die is not None:
            obj.setEditorMode("BendRadius", read_only)
        obj.setEditorMode("Path", hidden if mirrored else editable)
        for prop in ("MirrorOf", "MirrorPlane", "MirrorPlaneObject"):
            obj.setEditorMode(prop, editable if mirrored else hidden)

    def execute(self, obj):
        # Clear first: a tube that fails must not keep an old shape or
        # length that no longer matches its properties.
        obj.Shape = Part.Shape()
        obj.Placement = FreeCAD.Placement()  # a tube stays on its path
        obj.DevelopedLength = 0.0
        obj.BendTable = []
        obj.Bends = []
        obj.Straights = []
        obj.InspectionHoleNote = ""

        if obj.MirrorOf is not None:
            for prop in SHARED:
                setattr(obj, prop, getattr(obj.MirrorOf, prop))
        od = float(obj.OuterDiameter)
        wall = float(obj.WallThickness)
        die = obj.Die
        if die is not None:
            if abs(float(die.TubeOD) - od) > 0.05:
                raise ValueError(
                    f"{obj.Label}: {die.Label} bends {float(die.TubeOD):.2f} mm tube, "
                    f"but this tube is {od:.2f} mm")
            obj.BendRadius = die.CenterlineRadius
        clr = float(obj.BendRadius)
        if not 0.0 < wall < od / 2.0:
            raise ValueError(
                f"{obj.Label}: wall thickness must be more than 0 and less than half the OD")

        centerline = path_mod.relative_to(_path_shape(obj), obj)
        layout = path_mod.analyze(centerline.Edges, clr)
        for i, b in enumerate(layout.bends, 1):
            if b["clr_mm"] <= od / 2.0:
                raise ValueError(f"{obj.Label}: bend {i} radius must be more than half the OD")
            if abs(b["clr_mm"] - clr) > 0.05:
                if die is not None:
                    raise ValueError(
                        f"{obj.Label}: bend {i} in the Path has a {b['clr_mm']:.2f} mm "
                        f"radius, but {die.Label} bends {clr:.2f} mm")
                FreeCAD.Console.PrintWarning(
                    f"{obj.Label}: bend {i} follows the Path's {b['clr_mm']:.2f} mm "
                    f"radius, not BendRadius ({clr:.2f} mm).\n")

        cut = bend_mod.cut_length(layout.straights, layout.bends, die_mod.calibration(die))
        shape = _sweep(layout.wire, od / 2.0, od / 2.0 - wall)
        hole = inspection_hole(obj)
        if hole is not None:
            shape = _drill(obj, shape, hole)
        obj.Shape = shape
        obj.Straights = layout.straights
        obj.Bends = layout.bends
        obj.BendTable = [
            f"{row['index']}: {row['angle_deg']:.1f} deg, mark at "
            f"{row['distance_from_start_mm']:.1f} mm, roll {row['rotation_deg']:.1f} deg"
            for row in bender_rows(obj)
        ]
        obj.DevelopedLength = cut


def layout(obj):
    """Layout of a Tube in global coordinates."""
    return path_mod.analyze(_path_shape(obj).Edges, float(obj.BendRadius))


def inspection_hole(obj):
    """The inspection Hole of a Tube in global coordinates, or None."""
    diameter = float(obj.InspectionHole)
    if diameter <= 0:
        return None
    hole = inspection.Hole(layout(obj), diameter, float(obj.InspectionHoleDistance),
                           obj.InspectionHoleFrom, float(obj.InspectionHoleAngle))
    if obj.MirrorOf is not None:
        # The index line need not be a mirror image: on a straight tube it is
        # always on top. So reflect the hole itself.
        _, normal = mirror_mod.plane(obj.MirrorPlane, obj.MirrorPlaneObject)
        out = inspection_hole(obj.MirrorOf).out
        hole.aim(out - normal * (2.0 * out.dot(normal)))
    return hole


def _path_shape(obj):
    """The path a Tube follows, in global coordinates."""
    if obj.MirrorOf is not None:
        base, normal = mirror_mod.plane(obj.MirrorPlane, obj.MirrorPlaneObject)
        return _path_shape(obj.MirrorOf).mirror(base, normal)
    if obj.Path is None:
        raise path_mod.PathError(f"{obj.Label}: no Path set")
    return path_mod.shape_of(obj.Path)


def bender_rows(obj):
    """Per-bend instructions for a computed Tube; see bend.bender_template."""
    return bend_mod.bender_template(
        obj.Bends, obj.Straights, die_mod.calibration(obj.Die))


def _sweep(wire, r_out, r_in):
    first = wire.Edges[0]
    start = first.valueAt(first.FirstParameter)
    direction = first.tangentAt(first.FirstParameter)
    disc, bore = (
        Part.Face(Part.Wire(Part.makeCircle(r, start, direction))) for r in (r_out, r_in))
    pipe = wire.makePipe(disc.cut(bore).Faces[0])
    # Pappus: a tube's volume is its wall section times centerline length.
    expected = math.pi * (r_out ** 2 - r_in ** 2) * wire.Length
    if not pipe.isValid() or abs(pipe.Volume - expected) > 1e-3 * expected:
        raise RuntimeError("could not build a valid tube along this path")
    return pipe


def _drill(obj, shape, hole):
    """Cut an inspection hole, and report on it in the Tube's properties."""
    od = float(obj.OuterDiameter)
    if hole.diameter >= od - 2.0 * float(obj.WallThickness):
        raise inspection.HoleError("the inspection hole must be smaller than the tube's bore")
    local = path_mod.container(obj).inverse()
    # Starting from the centerline leaves the far wall alone.
    drill = Part.makeCylinder(hole.diameter / 2.0, od / 2.0 + hole.diameter,
                              local.multVec(hole.center), local.Rotation.multVec(hole.out))
    shape = shape.cut(drill)
    if not shape.isValid() or len(shape.Solids) != 1:
        raise RuntimeError("could not cut the inspection hole")
    if obj.MirrorOf is not None:
        obj.InspectionHoleAngle = hole.angle
    obj.InspectionHoleNote = hole.note()
    if hole.bend is not None:
        FreeCAD.Console.PrintWarning(f"{obj.Label}: the inspection hole is {hole.note()}.\n")
    return shape.Solids[0]


class ViewProviderTube:
    def __init__(self, vobj):
        vobj.Proxy = self

    def getIcon(self):
        return icon_path("tube.svg")

    def attach(self, vobj):
        self.Object = vobj.Object

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def create(doc, path=None, name="Tube", cage=None):
    """Add a Tube following `path`, sized from `cage` when one is given."""
    obj = doc.addObject("Part::FeaturePython", name)
    Tube(obj)
    if FreeCAD.GuiUp:
        ViewProviderTube(obj.ViewObject)
    if cage is not None:
        obj.OuterDiameter = cage.DefaultOuterDiameter
        obj.WallThickness = cage.DefaultWallThickness
        obj.BendRadius = cage.DefaultBendRadius
        obj.Die = cage.DefaultDie
        cage.addObject(obj)
    obj.Path = path
    doc.recompute()
    return obj


def create_mirror(source, plane, plane_object=None, cage=None):
    """Add a Tube that stays the mirror image of `source`."""
    doc = source.Document
    obj = doc.addObject("Part::FeaturePython", "Tube")
    Tube(obj)
    if FreeCAD.GuiUp:
        ViewProviderTube(obj.ViewObject)
    obj.Label = f"{source.Label} mirrored"
    obj.MirrorPlane = plane
    obj.MirrorPlaneObject = plane_object
    obj.MirrorOf = source
    if cage is not None:
        cage.addObject(obj)
    doc.recompute()
    return obj
