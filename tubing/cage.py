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

import FreeCAD

from tubing.workbench import icon_path


SYMMETRY_NONE = "None"
SYMMETRY_PLANE = "Plane"
SYMMETRY_MULTI = "MultiPlane"
SYMMETRY_MODES = [SYMMETRY_NONE, SYMMETRY_PLANE, SYMMETRY_MULTI]

PLANE_XY = "XY"
PLANE_YZ = "YZ"
PLANE_XZ = "XZ"
PLANE_CUSTOM = "Custom"
PLANE_CHOICES = [PLANE_YZ, PLANE_XZ, PLANE_XY, PLANE_CUSTOM]


class Cage:
    """Group of tubes that share default sizes.

    Member tubes are the group's own children (obj.Group).

    The symmetry properties describe how the cage will mirror its
    tubes. Mirroring is not implemented yet, so the mode defaults to
    None and any other mode prints a warning:

      None       no mirroring; tubes are independent
      Plane      mirror source tubes across one plane (typical cage)
      MultiPlane mirror across several planes (e.g. front/back + L/R)

    The symmetry plane can be a built-in datum (YZ/XZ/XY) or a
    user-supplied Part::DatumPlane via SymmetryPlaneLink.
    """

    Type = "Tubing::Cage"

    def __init__(self, obj):
        obj.Proxy = self

        obj.addProperty("App::PropertyLength", "DefaultOuterDiameter", "Cage",
                        "Default OD for new tubes added to this cage").DefaultOuterDiameter = "1.75 in"
        obj.addProperty("App::PropertyLength", "DefaultWallThickness", "Cage",
                        "Default wall for new tubes").DefaultWallThickness = "0.120 in"
        obj.addProperty("App::PropertyLength", "DefaultBendRadius", "Cage",
                        "Default CLR for new tubes").DefaultBendRadius = "5.5 in"
        obj.addProperty("App::PropertyLinkGlobal", "DefaultDie", "Cage",
                        "Default bender die for new tubes; replaces DefaultBendRadius")

        obj.addProperty("App::PropertyEnumeration", "SymmetryMode", "Symmetry",
                        "None / Plane / MultiPlane")
        obj.SymmetryMode = SYMMETRY_MODES
        obj.SymmetryMode = SYMMETRY_NONE

        obj.addProperty("App::PropertyEnumeration", "SymmetryPlane", "Symmetry",
                        "Mirror plane (Custom uses SymmetryPlaneLink)")
        obj.SymmetryPlane = PLANE_CHOICES
        obj.SymmetryPlane = PLANE_YZ  # left/right cage symmetry by default

        obj.addProperty("App::PropertyLink", "SymmetryPlaneLink", "Symmetry",
                        "Datum plane used when SymmetryPlane is Custom")
        obj.addProperty("App::PropertyLinkList", "ExtraSymmetryPlanes", "Symmetry",
                        "Additional planes for MultiPlane mode")

    def execute(self, obj):
        if obj.SymmetryMode != SYMMETRY_NONE:
            FreeCAD.Console.PrintWarning(
                f"{obj.Label}: symmetry is not implemented yet; no tubes were mirrored.\n")

    def resolve_symmetry_planes(self, obj):
        """Return list of FreeCAD.Placement reflections active on this cage."""
        if obj.SymmetryMode == SYMMETRY_NONE:
            return []
        planes = [self._plane_placement(obj.SymmetryPlane, obj.SymmetryPlaneLink)]
        if obj.SymmetryMode == SYMMETRY_MULTI:
            planes.extend(
                self._plane_placement(PLANE_CUSTOM, p)
                for p in obj.ExtraSymmetryPlanes
                if p is not None
            )
        return [p for p in planes if p is not None]

    @staticmethod
    def _plane_placement(name, link):
        if name == PLANE_CUSTOM:
            return link.Placement if link is not None else None
        if name == PLANE_YZ:
            return FreeCAD.Placement(FreeCAD.Vector(0, 0, 0),
                                     FreeCAD.Rotation(FreeCAD.Vector(0, 1, 0), 90))
        if name == PLANE_XZ:
            return FreeCAD.Placement(FreeCAD.Vector(0, 0, 0),
                                     FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 90))
        if name == PLANE_XY:
            return FreeCAD.Placement()
        return None


class ViewProviderCage:
    def __init__(self, vobj):
        vobj.Proxy = self

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        return icon_path("cage.svg")

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def create(doc, name="Cage"):
    obj = doc.addObject("App::DocumentObjectGroupPython", name)
    Cage(obj)
    if FreeCAD.GuiUp:
        ViewProviderCage(obj.ViewObject)
    doc.recompute()
    return obj
