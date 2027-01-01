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

from tubing import mirror as mirror_mod
from tubing.workbench import icon_path


class Cage:
    """Group of tubes that share default sizes and a mirror plane.

    Member tubes are the group's own children (obj.Group). Defaults are
    used when a tube is created or mirrored; changing one later does not
    alter existing tubes.
    """

    Type = "Tubing::Cage"

    def __init__(self, obj):
        obj.Proxy = self

        obj.addProperty("App::PropertyLength", "DefaultOuterDiameter", "Cage",
                        "Default OD for new tubes added to this cage"
                        ).DefaultOuterDiameter = "1.75 in"
        obj.addProperty("App::PropertyLength", "DefaultWallThickness", "Cage",
                        "Default wall for new tubes").DefaultWallThickness = "0.120 in"
        obj.addProperty("App::PropertyLength", "DefaultBendRadius", "Cage",
                        "Default CLR for new tubes").DefaultBendRadius = "5.5 in"
        obj.addProperty("App::PropertyLinkGlobal", "DefaultDie", "Cage",
                        "Default bender die for new tubes; replaces DefaultBendRadius")
        obj.addProperty("App::PropertyEnumeration", "DefaultMirrorPlane", "Cage",
                        "Plane that Mirror Tube uses in this cage. "
                        "YZ swaps left and right when X runs across the car")
        obj.DefaultMirrorPlane = mirror_mod.PLANES
        obj.addProperty("App::PropertyLinkGlobal", "DefaultMirrorPlaneObject", "Cage",
                        "Datum plane used when DefaultMirrorPlane is Custom")

    def execute(self, obj):
        """Nothing to build; a cage is only a group with defaults."""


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
