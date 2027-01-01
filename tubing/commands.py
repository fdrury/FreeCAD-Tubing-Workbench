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
from tubing import dxf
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


def _export(objects, title, default, filters, writer, what="tubes"):
    try:
        export_mod.check(objects, what=what)
        filename = _ask_filename(title, default, filters)
        if not filename:
            return
        writer(filename, objects)
    except (export_mod.ExportError, OSError) as e:
        _tell(str(e))
        return
    FreeCAD.Console.PrintMessage(f"Wrote {filename}\n")


def _check_holes(tubes, known=()):
    """Point out inspection holes that cannot be used where they are."""
    problems = [p for p in export_mod.hole_problems(tubes) if p not in known]
    if problems:
        _tell("\n".join(problems))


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


class CreateGusset:
    def GetResources(self):
        return {"Pixmap": icon_path("gusset.svg"),
                "MenuText": "Create Gusset",
                "ToolTip": "Create a gusset plate between two selected tubes. Repeat to "
                           "fill the joint's other corners"}

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        doc.recompute()
        tubes = _selected("Tube")
        if len(tubes) != 2:
            _tell("Select the two tubes the gusset goes between.")
            return
        try:
            export_mod.check(tubes)
            # Keep the order of an existing gusset so corners count the same way.
            same = [o for o in doc.Objects if type(getattr(o, "Proxy", None)).__name__ == "Gusset"
                    and {o.TubeA, o.TubeB} == set(tubes)]
            if same:
                tubes = [same[0].TubeA, same[0].TubeB]
            total = len(gusset_mod.corners_between(*tubes))
        except ValueError as e:
            _tell(f"Cannot create a gusset: {e}")
            return
        used = {o.Corner for o in same}
        corner = next((i for i in range(1, total + 1) if i not in used), None)
        if corner is None:
            _tell("Every corner between these tubes already has a gusset.")
            return
        known = export_mod.hole_problems(tubes)
        with _transaction(doc, "Create Gusset"):
            g = gusset_mod.create(doc, *tubes, corner=corner)
        if not g.isValid():
            _tell(f"{g.Label} does not fit this joint. The report view says why; "
                  "try shorter legs.")
        _check_holes(tubes, known)

    def IsActive(self):
        return len(_selected("Tube")) == 2


class CreateLanding:
    def GetResources(self):
        return {"Pixmap": icon_path("landing.svg"),
                "MenuText": "Create Landing",
                "ToolTip": "Create a plate, box or block where the selected tubes meet the "
                           "selected chassis face or scanned mesh"}

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        doc.recompute()
        tubes = _selected("Tube")
        surfaces = [(s.Object, [n for n in s.SubElementNames if n.split(".")[-1][:4] == "Face"])
                    for s in FreeCADGui.Selection.getSelectionEx()
                    if s.Object not in tubes
                    and (hasattr(s.Object, "Shape") or hasattr(s.Object, "Mesh"))]
        if not tubes or len(surfaces) != 1:
            _tell("Select one or more tubes, and one chassis face or mesh.")
            return
        surface = surfaces[0]
        try:
            export_mod.check(tubes)
            ends = []
            for t in tubes:
                try:
                    ends.append(landing_mod.nearest_end(t, surface))
                except landing_mod.LandingError as e:
                    raise landing_mod.LandingError(f"{t.Label}: {e}") from e
        except ValueError as e:
            _tell(f"Cannot create a landing. {e}")
            return
        known = export_mod.hole_problems(tubes)
        with _transaction(doc, "Create Landing"):
            made = [landing_mod.create(doc, t, surface, tube_end=end)
                    for t, end in zip(tubes, ends)]
        bad = [o.Label for o in made if not o.isValid()]
        if bad:
            _tell(f"{', '.join(bad)} does not fit. The report view says why.")
        _check_holes(tubes, known)

    def IsActive(self):
        return _selected_tube() is not None


class ExportCutsheet:
    def GetResources(self):
        return {"Pixmap": icon_path("cutsheet.svg"),
                "MenuText": "Export Cutsheet",
                "ToolTip": "Write a CSV of cut length, OD, wall, material and "
                           "inspection hole for every tube in the document"}

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        doc.recompute()
        _export([o for o in doc.Objects if export_mod.is_tube(o)],
                "Export Cutsheet", "cutsheet.csv", "CSV (*.csv)",
                self._write)

    @staticmethod
    def _write(filename, tubes):
        export_mod.write_cutsheet(filename, tubes)
        _check_holes(tubes)

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class ExportBenderTemplate:
    def GetResources(self):
        return {"Pixmap": icon_path("bender.svg"),
                "MenuText": "Export Bender Sheet",
                "ToolTip": "Write a printable sheet of bend marks, angles, rolls "
                           "and inspection holes for the selected tubes"}

    def Activated(self):
        FreeCAD.ActiveDocument.recompute()
        _export(_selected("Tube"),
                "Export Bender Sheet", "bender_sheet.html",
                "Printable page (*.html);;CSV (*.csv)",
                self._write)

    @staticmethod
    def _write(filename, tubes):
        export_mod.write_bender_sheet(filename, tubes)
        _check_holes(tubes)

    def IsActive(self):
        return _selected_tube() is not None


class ExportNotchTemplate:
    def GetResources(self):
        return {"Pixmap": icon_path("notch.svg"),
                "MenuText": "Export Notch Template",
                "ToolTip": "Write a true-size wrap-around template. Select the tube to "
                           "notch first, then the tubes or the landing it ends on"}

    def Activated(self):
        FreeCAD.ActiveDocument.recompute()
        tubes = _selected("Tube")
        landings = _selected("Landing")
        if not tubes or len(tubes) + len(landings) < 2:
            _tell("Select the tube to notch, then the tubes or the landing it ends on.")
            return
        try:
            export_mod.check(tubes + landings)
            # Usually the first one; forgive the other order when only it fits.
            for t in tubes:
                others = [o for o in tubes if o is not t] + [o for o in landings if o.Tube == t]
                found = notch_mod.notches(
                    (tube_mod.layout(t), float(t.OuterDiameter), float(t.WallThickness)),
                    [self._surface(o) for o in others])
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
        labels = ", ".join(o.Label for o in others)
        _export([t], f"Export Notch Template for {t.Label}", "notch.pdf", "PDF (*.pdf)",
                lambda filename, _: notch_pdf.write(filename, t.Label, found, labels))

    @staticmethod
    def _surface(obj):
        if export_mod.is_tube(obj):
            return notch_mod.TubeSurface(tube_mod.layout(obj), float(obj.OuterDiameter))
        seat = landing_mod.seat_of(obj)
        return notch_mod.FlatSurface(seat.top, seat.normal, obj.TubeEnd.lower())

    def IsActive(self):
        return len(_selected("Tube") + _selected("Landing")) >= 2


class ExportPlates:
    def GetResources(self):
        return {"Pixmap": icon_path("plates.svg"),
                "MenuText": "Export Plates",
                "ToolTip": "Write cutting patterns (DXF) for the selected gussets and landing "
                           "plates, or for all of them when none is selected"}

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        doc.recompute()
        kinds = {"Gusset": gusset_mod.flat_plate, "Landing": landing_mod.flat_plate}

        def flat(objects):
            return [o for o in objects
                    if type(getattr(o, "Proxy", None)).__name__ in kinds
                    and getattr(o, "Kind", "Plate") == "Plate"]

        parts = flat(FreeCADGui.Selection.getSelection()) or flat(doc.Objects)

        def write(filename, objects):
            dxf.write(filename, [
                (kinds[type(o.Proxy).__name__](o), o.Label, o.Material) for o in objects])

        _export(parts, "Export Plates", "plates.dxf", "DXF (*.dxf)", write,
                what="gussets or landing plates")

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
    "Tubing_CreateLanding": CreateLanding,
    "Tubing_ExportPlates": ExportPlates,
    "Tubing_ExportNotchTemplate": ExportNotchTemplate,
}


def register():
    for name in TOOLBAR:
        FreeCADGui.addCommand(name, COMMANDS[name]())


register()
