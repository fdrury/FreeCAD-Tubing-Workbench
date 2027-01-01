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

"""Drives the real toolbar commands. Run through run_gui.py."""

import os
import tempfile
import unittest

import FreeCAD
import FreeCADGui
import Part
from FreeCAD import Vector as V


class Commands(unittest.TestCase):
    def setUp(self):
        FreeCADGui.activateWorkbench("TubingWorkbench")
        from tubing import commands
        self.commands = commands
        self.messages = []
        self.filename = ""
        self.saved = commands._tell, commands._ask_filename
        # Real dialogs would wait for a click.
        commands._tell = self.messages.append
        commands._ask_filename = lambda *args: self.filename
        self.doc = FreeCAD.newDocument("TubingGui")
        self.doc.UndoMode = 1

    def tearDown(self):
        self.commands._tell, self.commands._ask_filename = self.saved
        FreeCAD.closeDocument(self.doc.Name)

    def run_with(self, command, *selection):
        FreeCADGui.Selection.clearSelection()
        for obj in selection:
            FreeCADGui.Selection.addSelection(obj)
        FreeCADGui.runCommand(command)

    def sketch(self):
        s = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        s.addGeometry(Part.LineSegment(V(0, 0, 0), V(500, 0, 0)))
        s.addGeometry(Part.LineSegment(V(500, 0, 0), V(500, 400, 0)))
        self.doc.recompute()
        return s

    def names(self, prefix):
        return [o.Name for o in self.doc.Objects if o.Name.startswith(prefix)]

    def test_every_command_is_registered(self):
        from tubing.workbench import TOOLBAR
        registered = {c for c in FreeCADGui.listCommands() if c.startswith("Tubing_")}
        self.assertEqual(registered, set(TOOLBAR))
        self.assertEqual(set(self.commands.COMMANDS), set(TOOLBAR))

    def test_icons_exist(self):
        for name in self.commands.TOOLBAR:
            icon = self.commands.COMMANDS[name]().GetResources()["Pixmap"]
            self.assertTrue(os.path.isfile(icon), icon)

    def test_cage_and_sketch_in_either_order(self):
        self.run_with("Tubing_CreateCage")
        cage, s = self.doc.Cage, self.sketch()
        self.run_with("Tubing_CreateTube", cage, s)
        self.run_with("Tubing_CreateTube", s, cage)
        self.assertEqual(len(cage.Group), 2)
        for t in cage.Group:
            self.assertEqual(t.Path.Name, s.Name)
            self.assertTrue(t.isValid())
        self.assertEqual(self.messages, [])

    def test_bad_selections_create_nothing(self):
        box = self.doc.addObject("Part::Box", "Box")
        self.doc.recompute()
        self.run_with("Tubing_CreateCage")
        for selection in ([], [self.doc.Cage], [box], [self.sketch(), box]):
            self.messages.clear()
            self.run_with("Tubing_CreateTube", *selection)
            self.assertEqual(len(self.messages), 1)
            self.assertEqual(self.names("Tube"), [])

    def test_each_command_is_one_undo_step(self):
        s = self.sketch()
        self.doc.clearUndos()
        self.run_with("Tubing_CreateCage")
        self.run_with("Tubing_CreateTube", s, self.doc.Cage)
        self.assertEqual(self.doc.UndoNames, ["Create Tube", "Create Cage"])
        self.doc.undo()
        self.assertEqual((self.names("Tube"), self.names("Cage")), ([], ["Cage"]))
        self.doc.redo()
        self.assertEqual([o.Name for o in self.doc.Cage.Group], ["Tube"])
        self.doc.undo()
        self.doc.undo()
        self.assertEqual((self.names("Cage"), self.names("Sketch")), ([], ["Sketch"]))

    def test_die_applies_to_selection(self):
        self.run_with("Tubing_CreateCage")
        cage = self.doc.Cage
        cage.DefaultOuterDiameter, cage.DefaultBendRadius = 38.1, 110
        self.run_with("Tubing_CreateTube", self.sketch(), cage)
        self.run_with("Tubing_CreateDie", cage, self.doc.Tube)
        self.assertEqual((float(self.doc.Die.TubeOD), float(self.doc.Die.CenterlineRadius)),
                         (38.1, 110.0))
        self.assertEqual((self.doc.Tube.Die.Name, cage.DefaultDie.Name), ("Die", "Die"))
        self.assertTrue(self.doc.Tube.isValid())
        self.assertEqual(self.messages, [])
        self.assertEqual(self.doc.UndoNames[0], "Create Die")

    def wire(self, *points):
        w = self.doc.addObject("Part::Feature", "Wire")
        w.Shape = Part.makePolygon([V(*p) for p in points])
        return w

    def test_mirror_cage(self):
        self.run_with("Tubing_CreateCage")
        cage = self.doc.Cage
        hoop = self.wire((-600, 0, 0), (-600, 0, 900), (600, 0, 900), (600, 0, 0))
        leg = self.wire((600, 0, 600), (600, 900, 600), (600, 1200, 0))
        self.run_with("Tubing_CreateTube", cage, hoop, leg)
        self.run_with("Tubing_MirrorTube", cage)
        self.assertEqual(len(cage.Group), 3)
        self.assertEqual(self.messages, ["Not mirrored: Tube is already symmetric."])
        self.assertEqual(self.doc.UndoNames[0], "Mirror Tube")
        self.messages.clear()
        self.run_with("Tubing_MirrorTube", cage)
        self.assertEqual(len(cage.Group), 3)
        self.assertIn("already has a mirror image", self.messages[0])

    def test_gussets_fill_each_corner(self):
        self.run_with("Tubing_CreateTube", self.wire((0, -500, 0), (0, 500, 0)),
                      self.wire((0, 0, 0), (400, 0, 0)))
        main, branch = self.doc.Tube, self.doc.Tube001
        self.run_with("Tubing_CreateGusset", main, branch)
        self.run_with("Tubing_CreateGusset", branch, main)
        self.assertEqual(self.messages, [])
        a, b = self.doc.Gusset, self.doc.Gusset001
        self.assertTrue(a.isValid() and b.isValid())
        self.assertLess(a.Shape.CenterOfMass.y * b.Shape.CenterOfMass.y, 0)
        self.run_with("Tubing_CreateGusset", main, branch)
        self.assertIn("Every corner", self.messages[0])
        self.assertEqual(self.names("Gusset"), ["Gusset", "Gusset001"])

    def test_covered_inspection_hole_is_pointed_out(self):
        self.run_with("Tubing_CreateTube", self.wire((0, -500, 0), (0, 500, 0)),
                      self.wire((0, 0, 0), (0, 0, 400)))
        main, branch = self.doc.Tube, self.doc.Tube001
        main.InspectionHole, main.InspectionHoleDistance = 5, 560  # on top, by the branch
        self.run_with("Tubing_CreateGusset", main, branch)
        self.run_with("Tubing_CreateGusset", main, branch)
        self.assertEqual(len(self.messages), 1)
        self.assertIn("covered by Gusset", self.messages[0])
        with tempfile.TemporaryDirectory() as folder:
            for command, name in (("Tubing_ExportCutsheet", "c.csv"),
                                  ("Tubing_ExportBenderTemplate", "b.html")):
                self.messages.clear()
                self.filename = os.path.join(folder, name)
                self.run_with(command, main)
                self.assertEqual(len(self.messages), 1)
                with open(self.filename, encoding="utf-8") as f:
                    self.assertIn("covered by Gusset", f.read())
            self.messages.clear()
            main.InspectionHoleAngle = 90
            self.run_with("Tubing_ExportBenderTemplate", main)
            self.assertEqual(self.messages, [])

    def test_landing_notch_and_plates(self):
        box = self.doc.addObject("Part::Box", "Floor")
        box.Length = box.Width = 1000
        box.Placement.Base = V(-500, -500, -10)
        self.run_with("Tubing_CreateTube", self.wire((0, 0, 600), (40, 0, -20)))
        t = self.doc.Tube
        top = next(f"Face{i}" for i, f in enumerate(box.Shape.Faces, 1)
                   if abs(f.CenterOfMass.z) < 1e-6)
        sel = FreeCADGui.Selection
        sel.clearSelection()
        sel.addSelection(t)
        sel.addSelection(box, top)
        FreeCADGui.runCommand("Tubing_CreateLanding")
        self.assertEqual(self.messages, [])
        made = self.doc.Landing
        self.assertTrue(made.isValid())
        self.assertEqual(made.TubeEnd, "End")
        self.assertAlmostEqual(made.Shape.BoundBox.ZMin, 0, 6)
        with tempfile.TemporaryDirectory() as folder:
            for command, name, chosen in (
                    ("Tubing_ExportNotchTemplate", "n.pdf", [t, made]),
                    ("Tubing_ExportPlates", "p.dxf", [])):
                self.filename = os.path.join(folder, name)
                self.run_with(command, *chosen)
                self.assertEqual(self.messages, [])
                self.assertGreater(os.path.getsize(self.filename), 0)
        made.Kind = "Block"
        self.run_with("Tubing_ExportPlates")
        self.assertEqual(self.messages, ["There are no gussets or landing plates to export."])
        self.messages.clear()
        self.run_with("Tubing_CreateLanding", t)
        self.assertEqual(len(self.messages), 1)

    def test_notch_template(self):
        self.run_with("Tubing_CreateTube", self.wire((0, -500, 0), (0, 500, 0)),
                      self.wire((0, 0, 0), (400, 300, 0)))
        main, branch = self.doc.Tube, self.doc.Tube001
        for first, second in ((main, branch), (branch, main)):
            with tempfile.TemporaryDirectory() as folder:
                self.filename = os.path.join(folder, "n.pdf")
                self.run_with("Tubing_ExportNotchTemplate", first, second)
                self.assertEqual(self.messages, [])
                with open(self.filename, "rb") as f:
                    self.assertEqual(f.read(4), b"%PDF")
        self.filename = os.path.join(tempfile.gettempdir(), "no", "such", "folder.pdf")
        self.run_with("Tubing_ExportNotchTemplate", branch, main)
        self.assertEqual(len(self.messages), 1)

    def test_exports(self):
        self.run_with("Tubing_ExportCutsheet")
        self.assertEqual(len(self.messages), 1)
        self.messages.clear()
        self.run_with("Tubing_CreateTube", self.sketch())
        with tempfile.TemporaryDirectory() as folder:
            for command, name in (("Tubing_ExportCutsheet", "c.csv"),
                                  ("Tubing_ExportBenderTemplate", "b.html")):
                self.filename = os.path.join(folder, name)
                self.run_with(command, self.doc.Tube)
                self.assertGreater(os.path.getsize(self.filename), 0)
            self.assertEqual(self.messages, [])
            self.filename = folder  # a folder cannot be written as a file
            self.run_with("Tubing_ExportCutsheet")
            self.assertEqual(len(self.messages), 1)
