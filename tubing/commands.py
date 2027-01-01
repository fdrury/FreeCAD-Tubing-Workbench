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

from contextlib import contextmanager

import FreeCAD
import FreeCADGui
from PySide import QtGui

from tubing import tube as tube_mod
from tubing import cage as cage_mod
from tubing import die as die_mod
from tubing import export as export_mod
from tubing import gusset as gusset_mod
from tubing import landing as landing_mod
from tubing import mirror as mirror_mod
from tubing import notch as notch_mod
from tubing import notch_pdf
from tubing import path as path_mod
from tubing.workbench import TOOLBAR, icon_path


def _active_doc():
    doc = FreeCAD.ActiveDocument
    if doc is None:
        doc = FreeCAD.newDocument("Cage")
    return doc


def _selected(proxy_name):
    return [o for o in FreeCADGui.Selection.getSelection()
            if type(getattr(o, "Proxy", None)).__name__ == proxy_name]


def _cage_of(tube):
    return next((o for o in tube.InList
                 if type(getattr(o, "Proxy", None)).__name__ == "Cage"
                 and tube in o.Group), None)


def _selected_cage():
    return next(iter(_selected("Cage")), None)


def _selected_tube():
    return next(iter(_selected("Tube")), None)


@contextmanager
def _transaction(doc, name):
    """Make everything inside one step in Edit > Undo."""
    doc.openTransaction(name)
    try:
        yield
    except Exception:
        doc.abortTransaction()
        raise
    doc.commitTransaction()


def _tell(message):
    """Show a problem where the user will see it; the report view may be closed."""
    FreeCAD.Console.PrintError(message + "\n")
    QtGui.QMessageBox.warning(FreeCADGui.getMainWindow(), "Tubing", message)


def _ask_filename(title, default, filters):
    name, _ = QtGui.QFileDialog.getSaveFileName(
        FreeCADGui.getMainWindow(), title, default, filters)
    return name


def _export(tubes, title, default, filters, writer):
    try:
        export_mod.check(tubes)
        filename = _ask_filename(title, default, filters)
        if not filename:
            return
        writer(filename, tubes)
    except (export_mod.ExportError, OSError) as e:
        _tell(str(e))
        return
    FreeCAD.Console.PrintMessage(f"Wrote {filename}\n")


class CreateDie:
    def GetResources(self):
        return {"Pixmap": icon_path("die.svg"),
                "MenuText": "Create Die",
                "ToolTip": "Create a bender Die and use it for any selected Tubes and "
                           "Cages. Enter one test bend in its properties to calibrate it"}

    def Activated(self):
        doc = _active_doc()
        tubes = [t for t in _selected("Tube") if t.Document is doc]
        cages = [c for c in _selected("Cage") if c.Document is doc]
        with _transaction(doc, "Create Die"):
            die = die_mod.create(doc)
            for source, od, clr in (
                    [(t, "OuterDiameter", "BendRadius") for t in tubes]
                    + [(c, "DefaultOuterDiameter", "DefaultBendRadius") for c in cages])[:1]:
                die.TubeOD = getattr(source, od)
                die.CenterlineRadius = getattr(source, clr)
            for t in tubes:
                t.Die = die
            for c in cages:
                c.DefaultDie = die
            doc.recompute()
        bad = [t.Label for t in tubes if not t.isValid()]
        if bad:
            _tell(f"{', '.join(bad)} cannot use this die. The report view says why.")

    def IsActive(self):
        return True


class CreateCage:
    def GetResources(self):
        return {"Pixmap": icon_path("cage.svg"),
                "MenuText": "Create Cage",
                "ToolTip": "Create a Cage: a group of tubes with shared default sizes"}

    def Activated(self):
        doc = _active_doc()
        with _transaction(doc, "Create Cage"):
            cage_mod.create(doc)

    def IsActive(self):
        return True


class CreateTube:
    def GetResources(self):
        return {"Pixmap": icon_path("tube.svg"),
                "MenuText": "Create Tube",
                "ToolTip": "Create a Tube along each selected sketch or wire. "
                           "Select a Cage as well to use its sizes and add the Tube to it"}

    def Activated(self):
        cage = _selected_cage()
        paths = [o for o in FreeCADGui.Selection.getSelection() if o is not cage]
        if not paths:
            _tell("Select a sketch or wire for the tube to follow.")
            return
        try:
            for path in paths:
                path_mod.check(path_mod.edges_of(path))
        except path_mod.PathError as e:
            _tell(f"Cannot use {path.Label} as a tube path: {e}.")
            return
        doc = paths[0].Document
        if any(o.Document is not doc for o in paths + ([cage] if cage else [])):
            _tell("Select objects from one document only.")
            return

        with _transaction(doc, "Create Tube"):
            tubes = [tube_mod.create(doc, path=p, cage=cage) for p in paths]
        bad = [t.Label for t in tubes if not t.isValid()]
        if bad:
            _tell(f"{', '.join(bad)} does not fit its path. The report view says why; "
                  "try a smaller Bend Radius.")

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class MirrorTube:
    def GetResources(self):
        return {"Pixmap": icon_path("mirror.svg"),
                "MenuText": "Mirror Tube",
                "ToolTip": "Create linked mirror images of the selected tubes, or of every "
                           "tube in the selected Cage, across the Cage's mirror plane"}

    def Activated(self):
        tubes = _selected("Tube")
        for cage in _selected("Cage"):
            tubes += [o for o in cage.Group if export_mod.is_tube(o)
                      and o.MirrorOf is None and o not in tubes]
        doc = FreeCAD.ActiveDocument
        doc.recompute()
        try:
            export_mod.check(tubes, "mirror")
            jobs, skipped = self._plan(tubes)
        except ValueError as e:
            _tell(str(e))
            return
        if jobs:
            with _transaction(doc, "Mirror Tube"):
                for job in jobs:
                    tube_mod.create_mirror(*job)
        if skipped:
            _tell("Not mirrored: " + "; ".join(skipped) + ".")

    @staticmethod
    def _plan(tubes):
        jobs, skipped = [], []
        for t in tubes:
            cage = _cage_of(t)
            name, obj = mirror_mod.PLANES[0], None
            if cage is not None:
                name, obj = cage.DefaultMirrorPlane, cage.DefaultMirrorPlaneObject
            plane = mirror_mod.plane(name, obj)
            if any(export_mod.is_tube(o) and o.MirrorOf == t and o.MirrorPlane == name
                   and o.MirrorPlaneObject == obj for o in t.InList):
                skipped.append(f"{t.Label} already has a mirror image")
            elif mirror_mod.is_symmetric(tube_mod.layout(t), *plane):
                skipped.append(f"{t.Label} is already symmetric")
            else:
                jobs.append((t, name, obj, cage))
        return jobs, skipped

    def IsActive(self):
        return bool(_selected("Tube") or _selected("Cage"))


class ExportCutsheet:
    def GetResources(self):
        return {"Pixmap": icon_path("cutsheet.svg"),
                "MenuText": "Export Cutsheet",
                "ToolTip": "Write a CSV of cut length, OD, wall and material "
                           "for every tube in the document"}

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        doc.recompute()
        _export([o for o in doc.Objects if export_mod.is_tube(o)],
                "Export Cutsheet", "cutsheet.csv", "CSV (*.csv)",
                export_mod.write_cutsheet)

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class ExportBenderTemplate:
    def GetResources(self):
        return {"Pixmap": icon_path("bender.svg"),
                "MenuText": "Export Bender Sheet",
                "ToolTip": "Write a printable sheet of bend marks, angles and "
                           "rolls for the selected tubes"}

    def Activated(self):
        FreeCAD.ActiveDocument.recompute()
        _export(_selected("Tube"),
                "Export Bender Sheet", "bender_sheet.html",
                "Printable page (*.html);;CSV (*.csv)",
                export_mod.write_bender_sheet)

    def IsActive(self):
        return _selected_tube() is not None


class ExportNotchTemplate:
    def GetResources(self):
        return {"Pixmap": icon_path("notch.svg"),
                "MenuText": "Export Notch Template",
                "ToolTip": "Write a true-size wrap-around template. Select the tube to "
                           "notch first, then the tubes it lands on"}

    def Activated(self):
        FreeCAD.ActiveDocument.recompute()
        tubes = _selected("Tube")
        if len(tubes) < 2:
            _tell("Select the tube to notch, then the tube or tubes it lands on.")
            return
        try:
            export_mod.check(tubes)
            shapes = [(tube_mod.layout(t), float(t.OuterDiameter), float(t.WallThickness))
                      for t in tubes]
            # Usually the first one; forgive the other order when only it fits.
            for i, t in enumerate(tubes):
                found = notch_mod.notches(shapes[i], shapes[:i] + shapes[i + 1:])
                if found:
                    break
            else:
                _tell("None of these tubes ends on another one. Run the path of the tube "
                      "to notch to the centerline of the tube it meets.")
                return
        except notch_mod.NotchError as e:
            _tell(f"Cannot notch {t.Label}: {e}.")
            return
        except export_mod.ExportError as e:
            _tell(str(e))
            return
        others = ", ".join(o.Label for o in tubes if o is not t)
        _export([t], f"Export Notch Template for {t.Label}", "notch.pdf", "PDF (*.pdf)",
                lambda filename, _: notch_pdf.write(filename, t.Label, found, others))

    def IsActive(self):
        return len(_selected("Tube")) >= 2


# --- unfinished -----------------------------------------------------------
# Not registered; see UNFINISHED in workbench.py. Before one is enabled its
# edits also need to go through _transaction().

class CreateGusset:
    def GetResources(self):
        return {"Pixmap": icon_path("gusset.svg"),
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
        return {"Pixmap": icon_path("dimple.svg"),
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
        return {"Pixmap": icon_path("landing.svg"),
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
        return {"Pixmap": icon_path("landing.svg"),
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


COMMANDS = {
    "Tubing_CreateDie": CreateDie,
    "Tubing_CreateCage": CreateCage,
    "Tubing_CreateTube": CreateTube,
    "Tubing_ExportCutsheet": ExportCutsheet,
    "Tubing_ExportBenderTemplate": ExportBenderTemplate,
    "Tubing_MirrorTube": MirrorTube,
    "Tubing_CreateGusset": CreateGusset,
    "Tubing_AddDimpleDie": AddDimpleDie,
    "Tubing_CreateLanding": CreateLanding,
    "Tubing_SetLandingKind": SetLandingKind,
    "Tubing_ExportNotchTemplate": ExportNotchTemplate,
}


def register():
    for name in TOOLBAR:
        FreeCADGui.addCommand(name, COMMANDS[name]())


register()
