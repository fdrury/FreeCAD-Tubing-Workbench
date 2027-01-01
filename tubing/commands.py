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

import os

import FreeCAD
import FreeCADGui

from tubing import tube as tube_mod
from tubing import cage as cage_mod
from tubing import bend as bend_mod
from tubing import gusset as gusset_mod
from tubing import landing as landing_mod


ICONS_DIR = os.path.join(os.path.dirname(__file__), "resources", "icons")


def _icon(name):
    return os.path.join(ICONS_DIR, name)


def _active_doc():
    doc = FreeCAD.ActiveDocument
    if doc is None:
        doc = FreeCAD.newDocument("Cage")
    return doc


def _selected_cage():
    sel = FreeCADGui.Selection.getSelection()
    for o in sel:
        if getattr(o, "Proxy", None).__class__.__name__ == "Cage":
            return o
    return None


def _selected_tube():
    sel = FreeCADGui.Selection.getSelection()
    for o in sel:
        if getattr(o, "Proxy", None).__class__.__name__ == "Tube":
            return o
    return None


class CreateCage:
    def GetResources(self):
        return {"Pixmap": _icon("cage.svg"),
                "MenuText": "Create Cage",
                "ToolTip": "Create a new Cage to group tubes and host symmetry"}

    def Activated(self):
        cage_mod.create(_active_doc())

    def IsActive(self):
        return True


class CreateTube:
    def GetResources(self):
        return {"Pixmap": _icon("tube.svg"),
                "MenuText": "Create Tube",
                "ToolTip": "Create a Tube from the selected sketch/wire"}

    def Activated(self):
        sel = FreeCADGui.Selection.getSelection()
        path = sel[0] if sel else None
        t = tube_mod.create(_active_doc(), path=path)
        cage = _selected_cage()
        if cage is not None:
            cage.Tubes = list(cage.Tubes) + [t]

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class AddBend:
    def GetResources(self):
        return {"Pixmap": _icon("bend.svg"),
                "MenuText": "Add Bend",
                "ToolTip": "Append a bend to the selected tube's bend list"}

    def Activated(self):
        t = _selected_tube()
        if t is None:
            FreeCAD.Console.PrintError("Select a Tube first.\n")
            return
        bends = list(t.Bends)
        bends.append({"station": 0.0, "angle_deg": 45.0, "rotation_deg": 0.0})
        t.Bends = bends
        t.Document.recompute()

    def IsActive(self):
        return _selected_tube() is not None


class SetSymmetry:
    def GetResources(self):
        return {"Pixmap": _icon("symmetry.svg"),
                "MenuText": "Configure Symmetry",
                "ToolTip": "Set the symmetry mode and plane on the selected Cage"}

    def Activated(self):
        cage = _selected_cage()
        if cage is None:
            FreeCAD.Console.PrintError("Select a Cage first.\n")
            return
        # Placeholder: real impl opens a small Qt dialog to pick mode,
        # plane, and optional custom datum. For now, cycle plane.
        order = cage_mod.PLANE_CHOICES
        i = order.index(cage.SymmetryPlane) if cage.SymmetryPlane in order else 0
        cage.SymmetryPlane = order[(i + 1) % len(order)]
        FreeCAD.Console.PrintMessage(
            f"Cage symmetry plane -> {cage.SymmetryPlane}\n"
        )
        cage.Document.recompute()

    def IsActive(self):
        return _selected_cage() is not None


class MirrorTube:
    def GetResources(self):
        return {"Pixmap": _icon("mirror.svg"),
                "MenuText": "Mirror Tube",
                "ToolTip": "Force a mirror of the selected tube using its Cage's plane"}

    def Activated(self):
        t = _selected_tube()
        if t is None:
            return
        FreeCAD.Console.PrintMessage(
            f"MirrorTube stub for {t.Label}\n"
        )

    def IsActive(self):
        return _selected_tube() is not None


class ExportCutsheet:
    def GetResources(self):
        return {"Pixmap": _icon("cutsheet.svg"),
                "MenuText": "Export Cutsheet",
                "ToolTip": "Write CSV of stock lengths, OD, wall, material"}

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        if doc is None:
            return
        rows = []
        for o in doc.Objects:
            if getattr(o, "Proxy", None).__class__.__name__ == "Tube":
                rows.append({
                    "label": o.Label,
                    "od_mm": float(o.OuterDiameter),
                    "wall_mm": float(o.WallThickness),
                    "clr_mm": float(o.BendRadius),
                    "cut_length_mm": float(o.DevelopedLength),
                    "bends": len(o.Bends),
                    "material": o.Material,
                })
        FreeCAD.Console.PrintMessage(f"Cutsheet rows: {rows}\n")
        # TODO: write CSV via QFileDialog.

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class ExportBenderTemplate:
    def GetResources(self):
        return {"Pixmap": _icon("bender.svg"),
                "MenuText": "Export Bender Template",
                "ToolTip": "Print per-bend distance/rotation/angle for the selected tube"}

    def Activated(self):
        t = _selected_tube()
        if t is None or not t.Bends:
            return
        # Real impl extracts straight segments from the path geometry.
        segs = [50.0] * (len(t.Bends) + 1)
        instr = bend_mod.bender_template(
            t.Bends, segs,
            clr=float(t.BendRadius),
            t=float(t.WallThickness),
            k=float(t.KFactor),
        )
        FreeCAD.Console.PrintMessage(f"Bender template: {instr}\n")
        # TODO: render to PDF via Qt printer.

    def IsActive(self):
        return _selected_tube() is not None


class CreateGusset:
    def GetResources(self):
        return {"Pixmap": _icon("gusset.svg"),
                "MenuText": "Create Gusset",
                "ToolTip": "Create a gusset between two selected tubes, "
                           "or between a tube and a selected face/mesh face"}

    def Activated(self):
        sel = FreeCADGui.Selection.getSelection()
        tubes = [o for o in sel
                 if getattr(o, "Proxy", None).__class__.__name__ == "Tube"]
        if not tubes:
            FreeCAD.Console.PrintError("Select at least one Tube.\n")
            return
        if len(tubes) >= 2:
            gusset_mod.create(_active_doc(), tube_a=tubes[0], tube_b=tubes[1])
            return
        # one tube + something else -> tube-to-surface
        sub = FreeCADGui.Selection.getSelectionEx()
        surface = None
        for s in sub:
            if s.Object is tubes[0]:
                continue
            if s.SubElementNames:
                surface = (s.Object, s.SubElementNames[0])
            else:
                surface = (s.Object, "")
            break
        if surface is None:
            FreeCAD.Console.PrintError(
                "Select a second tube or a face/mesh face for the gusset.\n"
            )
            return
        gusset_mod.create(_active_doc(), tube_a=tubes[0], surface=surface)

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class AddDimpleDie:
    def GetResources(self):
        return {"Pixmap": _icon("dimple.svg"),
                "MenuText": "Add Dimple Die",
                "ToolTip": "Append a dimple to the selected gusset"}

    def Activated(self):
        sel = FreeCADGui.Selection.getSelection()
        gussets = [o for o in sel
                   if getattr(o, "Proxy", None).__class__.__name__ == "Gusset"]
        if not gussets:
            FreeCAD.Console.PrintError("Select a Gusset first.\n")
            return
        g = gussets[0]
        dimples = list(g.DimpleDies)
        dimples.append({
            "u": 0.0, "v": 0.0,
            "diameter_mm": 25.4,
            "flange_mm": 4.0,
            "profile": g.DimpleDefaultProfile,
        })
        g.DimpleDies = dimples
        g.Document.recompute()

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class CreateLanding:
    def GetResources(self):
        return {"Pixmap": _icon("landing.svg"),
                "MenuText": "Create Landing",
                "ToolTip": "Create a landing plate/box/block under the "
                           "selected tube on the selected chassis surface"}

    def Activated(self):
        sel = FreeCADGui.Selection.getSelectionEx()
        tube = None
        surface = None
        for s in sel:
            obj = s.Object
            if getattr(obj, "Proxy", None).__class__.__name__ == "Tube":
                tube = obj
            elif s.SubElementNames:
                surface = (obj, s.SubElementNames[0])
            elif surface is None:
                surface = (obj, "")
        if tube is None:
            FreeCAD.Console.PrintError(
                "Select a Tube and a chassis face/mesh face.\n"
            )
            return
        landing_mod.create(_active_doc(), tube=tube, surface=surface)

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class SetLandingKind:
    def GetResources(self):
        return {"Pixmap": _icon("landing.svg"),
                "MenuText": "Cycle Landing Kind",
                "ToolTip": "Cycle the selected Landing through Plate / Box / Block"}

    def Activated(self):
        sel = FreeCADGui.Selection.getSelection()
        landings = [o for o in sel
                    if getattr(o, "Proxy", None).__class__.__name__ == "Landing"]
        if not landings:
            return
        l = landings[0]
        order = landing_mod.KINDS
        i = order.index(l.Kind) if l.Kind in order else 0
        l.Kind = order[(i + 1) % len(order)]
        l.Document.recompute()

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class ExportNotchTemplate:
    def GetResources(self):
        return {"Pixmap": _icon("notch.svg"),
                "MenuText": "Export Notch Template",
                "ToolTip": "Export wrap-around fish-mouth template for selected joint"}

    def Activated(self):
        FreeCAD.Console.PrintMessage(
            "Select branch tube and main tube, then run; SVG export TBD.\n"
        )
        # TODO: detect selected joint, call bend.fishmouth_profile,
        # write SVG sized 1:1 for printing.

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


def register():
    FreeCADGui.addCommand("Tubing_CreateCage", CreateCage())
    FreeCADGui.addCommand("Tubing_CreateTube", CreateTube())
    FreeCADGui.addCommand("Tubing_AddBend", AddBend())
    FreeCADGui.addCommand("Tubing_SetSymmetry", SetSymmetry())
    FreeCADGui.addCommand("Tubing_MirrorTube", MirrorTube())
    FreeCADGui.addCommand("Tubing_CreateGusset", CreateGusset())
    FreeCADGui.addCommand("Tubing_AddDimpleDie", AddDimpleDie())
    FreeCADGui.addCommand("Tubing_CreateLanding", CreateLanding())
    FreeCADGui.addCommand("Tubing_SetLandingKind", SetLandingKind())
    FreeCADGui.addCommand("Tubing_ExportCutsheet", ExportCutsheet())
    FreeCADGui.addCommand("Tubing_ExportBenderTemplate", ExportBenderTemplate())
    FreeCADGui.addCommand("Tubing_ExportNotchTemplate", ExportNotchTemplate())


register()
