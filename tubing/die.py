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

"""Bender dies, calibrated from one measured test bend.

The die's stamped centerline radius is used as given. It is not worked
out from the test bend, because that would more than double any tape
error. See docs/die-calibration.md for how to make the test bend.
"""

import FreeCAD

from tubing import bend as bend_mod
from tubing.workbench import icon_path

MEASUREMENTS = [
    ("App::PropertyLength", "TestCutLength",
     "1. Length of the straight test piece before bending"),
    ("App::PropertyLength", "TestMark",
     "2. Distance from end A to the mark you lined up on the bender"),
    ("App::PropertyAngle", "TestBenderAngle", "3. Angle you bent to, as read on the bender"),
    ("App::PropertyAngle", "TestFinishedAngle",
     "4. Angle the tube was really bent through, after release (a square corner is 90)"),
    ("App::PropertyLength", "TestLegA",
     "5. From end A along the outside of the bend to a straightedge held "
     "against the outside of the other leg"),
    ("App::PropertyLength", "TestLegB", "6. The same from end B"),
]


class Die:
    """One bender die for one tube OD."""

    Type = "Tubing::Die"

    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyLength", "TubeOD", "Die",
                        "Tube outside diameter this die bends").TubeOD = "1.75 in"
        obj.addProperty("App::PropertyLength", "CenterlineRadius", "Die",
                        "Centerline radius (CLR) stamped on the die or given by its maker"
                        ).CenterlineRadius = "5.5 in"
        for kind, name, tip in MEASUREMENTS:
            obj.addProperty(kind, name, "Test Bend", tip)
        for kind, name, tip in (
                ("App::PropertyBool", "Calibrated", "True once all six measurements are entered"),
                ("App::PropertyFloat", "SpringbackPercent",
                 "Extra bender angle needed, as a percentage of the finished angle"),
                ("App::PropertyFloat", "StretchPercent",
                 "Length the tube gains in a bend, as a percentage of the bend's arc"),
                ("App::PropertyDistance", "MarkOffset",
                 "How far past the mark the bend really starts")):
            obj.addProperty(kind, name, "Calibration", tip)
            obj.setEditorMode(name, 1)

    def execute(self, obj):
        obj.Calibrated = False
        obj.SpringbackPercent = obj.StretchPercent = 0.0
        obj.MarkOffset = 0.0
        if float(obj.TubeOD) <= 0 or float(obj.CenterlineRadius) <= float(obj.TubeOD) / 2.0:
            raise ValueError(f"{obj.Label}: centerline radius must be more than half the tube OD")

        values = [float(getattr(obj, name)) for _, name, _ in MEASUREMENTS]
        if not all(values):
            if any(values):
                missing = [m[1] for m, v in zip(MEASUREMENTS, values) if not v]
                FreeCAD.Console.PrintWarning(
                    f"{obj.Label}: not calibrated yet, still needs {', '.join(missing)}.\n")
            return
        cal = bend_mod.calibrate(float(obj.TubeOD), float(obj.CenterlineRadius), *values)
        obj.SpringbackPercent = cal.springback * 100.0
        obj.StretchPercent = cal.stretch * 100.0
        obj.MarkOffset = cal.mark_offset
        obj.Calibrated = True


def calibration(die):
    """Calibration of a Die object; no corrections for None or an uncalibrated one."""
    if die is None or not die.Calibrated:
        return bend_mod.Calibration()
    return bend_mod.Calibration(
        springback=die.SpringbackPercent / 100.0,
        stretch=die.StretchPercent / 100.0,
        mark_offset=float(die.MarkOffset))


class ViewProviderDie:
    def __init__(self, vobj):
        vobj.Proxy = self

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        return icon_path("die.svg")

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def create(doc, name="Die"):
    obj = doc.addObject("App::FeaturePython", name)
    Die(obj)
    if FreeCAD.GuiUp:
        ViewProviderDie(obj.ViewObject)
    doc.recompute()
    return obj
