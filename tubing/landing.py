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

"""Landings: where a tube touches the chassis.

A Landing connects one tube end to a chassis surface (face or mesh
face) and may be one of three kinds:

    Plate   flat sheet welded to the chassis; tube lands on top.
            Required by most sanctioning bodies at floor anchor
            points (e.g. >= 0.080" x >= 4" x 4" for SCCA).
    Box     hollow standoff fabricated from sheet or square tube;
            the tube lands on top of the box, the box lands on the
            chassis. Used to raise a tube off the floor or clear
            interior trim.
    Block   solid standoff; same role as Box, machined or billet.

The Landing object owns:
    - the anchor tube (one end)
    - the chassis surface link (face on a body, or a face on a mesh)
    - per-kind geometry parameters
    - shared features carried over from gussets where it makes sense:
      lightening hole, dimple dies, corner cutouts (Plate only).
"""

import FreeCAD
import Part

from tubing.workbench import icon_path


CORNERS_NONE = "None"
CORNER_MODES = [CORNERS_NONE, "FreeCorners", "AllCorners"]
DIMPLE_ROUNDED = "Rounded"
DIMPLE_PROFILES = [DIMPLE_ROUNDED, "Flat45"]

KIND_PLATE = "Plate"
KIND_BOX = "Box"
KIND_BLOCK = "Block"
KINDS = [KIND_PLATE, KIND_BOX, KIND_BLOCK]


class Landing:
    Type = "Tubing::Landing"

    def __init__(self, obj):
        obj.Proxy = self

        obj.addProperty("App::PropertyEnumeration", "Kind", "Landing",
                        "Plate / Box / Block")
        obj.Kind = KINDS
        obj.Kind = KIND_PLATE

        obj.addProperty("App::PropertyLink", "Tube", "Anchors",
                        "Tube whose end lands here")
        obj.addProperty("App::PropertyEnumeration", "TubeEnd", "Anchors",
                        "Which end of the tube lands on this landing")
        obj.TubeEnd = ["Start", "End"]
        obj.TubeEnd = "Start"
        obj.addProperty("App::PropertyLinkSub", "ChassisSurface", "Anchors",
                        "Chassis face or mesh face the landing welds to")

        # Plate geometry
        obj.addProperty("App::PropertyLength", "PlateThickness", "Plate",
                        "Plate thickness").PlateThickness = "0.100 in"
        obj.addProperty("App::PropertyLength", "PlateLength", "Plate",
                        "Plate length along tube projection").PlateLength = "4.0 in"
        obj.addProperty("App::PropertyLength", "PlateWidth", "Plate",
                        "Plate width perpendicular to tube projection").PlateWidth = "4.0 in"
        obj.addProperty("App::PropertyLength", "PlateEdgeRadius", "Plate",
                        "Corner radius on the plate outline").PlateEdgeRadius = "0.25 in"

        # Box / Block geometry
        obj.addProperty("App::PropertyLength", "StandoffHeight", "Standoff",
                        "Height from chassis to tube landing").StandoffHeight = "1.0 in"
        obj.addProperty("App::PropertyLength", "StandoffLength", "Standoff",
                        "Footprint length on chassis").StandoffLength = "3.0 in"
        obj.addProperty("App::PropertyLength", "StandoffWidth", "Standoff",
                        "Footprint width on chassis").StandoffWidth = "3.0 in"
        obj.addProperty("App::PropertyLength", "StandoffWall", "Standoff",
                        "Wall thickness (Box kind only)").StandoffWall = "0.083 in"
        obj.addProperty("App::PropertyBool", "StandoffCappedTop", "Standoff",
                        "Box has a top cap the tube welds to").StandoffCappedTop = True
        obj.addProperty("App::PropertyBool", "StandoffCappedBottom", "Standoff",
                        "Box has a bottom cap").StandoffCappedBottom = True

        # Shared add-ons
        obj.addProperty("App::PropertyEnumeration", "CornerCutouts", "Features",
                        "Inspection cutouts at plate corners (Plate kind only)")
        obj.CornerCutouts = CORNER_MODES
        obj.CornerCutouts = CORNERS_NONE
        obj.addProperty("App::PropertyLength", "CornerCutoutRadius", "Features",
                        "Radius of the corner inspection cutout").CornerCutoutRadius = "0.25 in"

        obj.addProperty("App::PropertyPythonObject", "DimpleDies", "Features",
                        "List of dimples: [{u, v, diameter_mm, flange_mm, profile}]")
        obj.DimpleDies = []
        obj.addProperty("App::PropertyEnumeration", "DimpleDefaultProfile", "Features",
                        "Default dimple profile")
        obj.DimpleDefaultProfile = DIMPLE_PROFILES
        obj.DimpleDefaultProfile = DIMPLE_ROUNDED

        obj.addProperty("App::PropertyBool", "LighteningHoles", "Features",
                        "Punch lightening hole(s) in plate / box top").LighteningHoles = False

        obj.addProperty("App::PropertyString", "Material", "Landing",
                        "Material spec").Material = "1020"

        # Convenience output
        obj.addProperty("App::PropertyArea", "Footprint", "Output",
                        "Footprint area on chassis (one side)")
        obj.setEditorMode("Footprint", 1)

        self._update_editor_modes(obj)

    # --- lifecycle -------------------------------------------------------

    def onChanged(self, obj, prop):
        # Footprint is added last; before that the object is half built.
        if prop == "Kind" and hasattr(obj, "Footprint"):
            self._update_editor_modes(obj)

    def execute(self, obj):
        obj.Shape = Part.Shape()
        if obj.Kind == KIND_PLATE:
            shape = self._build_plate(obj)
        elif obj.Kind == KIND_BOX:
            shape = self._build_box(obj)
        else:
            shape = self._build_block(obj)
        if shape is not None:
            obj.Shape = shape

    def _update_editor_modes(self, obj):
        plate_only = obj.Kind == KIND_PLATE
        box_only = obj.Kind == KIND_BOX
        standoff = obj.Kind in (KIND_BOX, KIND_BLOCK)
        for prop in ("PlateThickness", "PlateLength", "PlateWidth",
                     "PlateEdgeRadius", "CornerCutouts",
                     "CornerCutoutRadius"):
            obj.setEditorMode(prop, 0 if plate_only else 2)
        for prop in ("StandoffHeight", "StandoffLength", "StandoffWidth"):
            obj.setEditorMode(prop, 0 if standoff else 2)
        for prop in ("StandoffWall", "StandoffCappedTop",
                     "StandoffCappedBottom"):
            obj.setEditorMode(prop, 0 if box_only else 2)

    # --- geometry --------------------------------------------------------

    def _build_plate(self, obj):
        # Real impl will:
        #   1. Resolve ChassisSurface to a plane (face or mesh-triangle).
        #   2. Project the tube axis onto that plane and use it as the
        #      plate's long-axis orientation.
        #   3. Build a rounded-corner rectangle of PlateLength x
        #      PlateWidth, centered on the projected tube footprint,
        #      then extrude PlateThickness along the surface normal.
        #   4. Apply corner cutouts, dimples, lightening holes via the
        #      shared helpers in gusset.py.
        raise RuntimeError(
            "Landing plate geometry not yet implemented "
            f"(tube={obj.Tube}, surface={obj.ChassisSurface}, "
            f"L={float(obj.PlateLength)}, W={float(obj.PlateWidth)}, "
            f"t={float(obj.PlateThickness)})"
        )

    def _build_box(self, obj):
        raise RuntimeError(
            "Landing box geometry not yet implemented "
            f"(h={float(obj.StandoffHeight)}, wall={float(obj.StandoffWall)}, "
            f"capped={obj.StandoffCappedTop}/{obj.StandoffCappedBottom})"
        )

    def _build_block(self, obj):
        raise RuntimeError(
            "Landing block geometry not yet implemented "
            f"(h={float(obj.StandoffHeight)}, L={float(obj.StandoffLength)}, "
            f"W={float(obj.StandoffWidth)})"
        )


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


def create(doc, kind=KIND_PLATE, tube=None, tube_end="Start",
           surface=None, name="Landing"):
    obj = doc.addObject("Part::FeaturePython", name)
    Landing(obj)
    if FreeCAD.GuiUp:
        ViewProviderLanding(obj.ViewObject)
    obj.Kind = kind
    if tube is not None:
        obj.Tube = tube
    obj.TubeEnd = tube_end
    if surface is not None:
        obj.ChassisSurface = surface
    doc.recompute()
    return obj
