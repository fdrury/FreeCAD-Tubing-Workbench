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

import csv
import math
import os
import tempfile
import unittest

import FreeCAD
import Part
from FreeCAD import Vector as V

from tubing import bend, cage, die, export, gusset, landing, path, tube

CLR = 139.7
ARC90 = math.pi / 2 * CLR


def poly(*points):
    return Part.makePolygon([V(*p) for p in points])


def filleted_l(a, b, r):
    """L path in XY: legs a and b to the sharp corner, corner radius r."""
    s = math.sqrt(0.5)
    c = V(a - r, r, 0)
    return Part.Wire([
        Part.makeLine(V(0, 0, 0), V(a - r, 0, 0)),
        Part.Arc(V(a - r, 0, 0), c + V(r * s, -r * s, 0), V(a, r, 0)).toShape(),
        Part.makeLine(V(a, r, 0), V(a, b, 0)),
    ])


def bend_test_piece(cut, mark, bender_angle, spring, stretch, offset, clr=CLR, od=44.45):
    """What a real bender would do: the finished angle and both outside legs."""
    angle = bender_angle / (1 + spring)
    half = math.tan(math.radians(angle) / 2)
    used = math.radians(angle) * clr * (1 - stretch)
    start = mark + offset
    return angle, start + (clr + od / 2) * half, cut - start - used + (clr + od / 2) * half


class BendMath(unittest.TestCase):
    def test_rejects_bad_angle(self):
        for angle in (-90, 0, 360):
            with self.assertRaises(ValueError):
                bend.developed_length(angle, CLR)

    def test_marks(self):
        bends = [{"angle_deg": 90, "clr_mm": CLR},
                 {"angle_deg": 90, "clr_mm": CLR, "rotation_deg": 45}]
        rows = bend.bender_template(bends, [100, 200, 300])
        self.assertAlmostEqual(rows[0]["distance_from_start_mm"], 100)
        self.assertAlmostEqual(rows[1]["distance_from_start_mm"], 300 + ARC90)
        self.assertAlmostEqual(rows[1]["distance_from_end_mm"], 300 + ARC90)
        self.assertEqual([r["rotation_deg"] for r in rows], [0.0, 45])

    def test_calibration_recovers_the_bender(self):
        for mark, dial, truth in ((400, 93, (0.03, 0.04, 6.0)),
                                  (380, 100, (0.05, 0.0, -25.0)),
                                  (300, 90, (0.0, -0.01, 0.0))):
            measured = bend_test_piece(900, mark, dial, *truth)
            cal = bend.calibrate(44.45, CLR, 900, mark, dial, *measured)
            for got, want in zip((cal.springback, cal.stretch, cal.mark_offset), truth):
                self.assertAlmostEqual(got, want, 9)

    def test_calibration_by_hand(self):
        """The worked example in docs/die-calibration.md."""
        cal = bend.calibrate(44.45, CLR, 900, 400, 93, 90, 568, 445)
        self.assertAlmostEqual(cal.springback * 100, 3.33, 2)
        self.assertAlmostEqual(cal.stretch * 100, 3.91, 2)
        self.assertAlmostEqual(cal.mark_offset, 6.1, 1)

    def test_calibrated_tube_comes_out_right(self):
        """Bend a tube from its sheet on the simulated bender and measure it."""
        truth = (0.03, 0.04, 6.0)
        cal = bend.calibrate(44.45, CLR, 900, 400, 93, *bend_test_piece(900, 400, 93, *truth))
        for angle in (30, 90, 120):
            bends = [{"angle_deg": angle, "clr_mm": CLR}]
            row = bend.bender_template(bends, [250, 350], cal)[0]
            got, leg_a, leg_b = bend_test_piece(
                bend.cut_length([250, 350], bends, cal), row["distance_from_start_mm"],
                row["bender_angle_deg"], *truth)
            corner = (CLR + 44.45 / 2) * math.tan(math.radians(angle) / 2)
            self.assertAlmostEqual(got, angle, 9)
            self.assertAlmostEqual(leg_a, 250 + corner, 9)
            self.assertAlmostEqual(leg_b, 350 + corner, 9)

    def test_calibration_rejects_slips(self):
        good = dict(od=44.45, clr=CLR, cut_length_mm=900, mark_mm=400, bender_angle=93,
                    finished_angle=90, leg_a_mm=568, leg_b_mm=445)
        for name, value, text in (("finished_angle", 45, "close to 90"),
                                  ("bender_angle", 45, "springback"),
                                  ("leg_a_mm", 468, "stretch"),
                                  ("cut_length_mm", 35.4, "stretch")):
            with self.assertRaisesRegex(ValueError, text):
                bend.calibrate(**{**good, name: value})


class Paths(unittest.TestCase):
    def layout(self, shape, clr=CLR):
        return path.analyze(shape.Edges, clr)

    def test_sharp_and_filleted_agree(self):
        for shape in (poly((0, 0, 0), (500, 0, 0), (500, 400, 0)),
                      filleted_l(500, 400, CLR)):
            lay = self.layout(shape)
            self.assertAlmostEqual(lay.straights[0], 360.3, 4)
            self.assertAlmostEqual(lay.straights[1], 260.3, 4)
            self.assertAlmostEqual(lay.bends[0]["angle_deg"], 90, 6)
            self.assertAlmostEqual(lay.wire.Length, 360.3 + ARC90 + 260.3, 4)

    def test_arc_keeps_its_own_radius(self):
        self.assertAlmostEqual(
            self.layout(filleted_l(500, 400, 100)).bends[0]["clr_mm"], 100, 6)

    def test_roll(self):
        # Travel +X, turn to +Y, then turn to `last`. The first bend's normal
        # is +Z; the roll is measured right-handed about +Y.
        for last, roll in (((0, 0, 500), 90), ((0, 0, -500), -90),
                           ((500, 0, 0), 180), ((-500, 0, 0), 0)):
            pts = [V(0, 0, 0), V(500, 0, 0), V(500, 600, 0)]
            bends = self.layout(Part.makePolygon(pts + [pts[-1] + V(*last)])).bends
            self.assertEqual(bends[0]["rotation_deg"], 0.0)
            self.assertAlmostEqual(bends[1]["rotation_deg"], roll, 6, msg=str(last))

    def test_instructions_rebuild_the_path(self):
        """Bend a virtual tube from the instructions; it must reach the path's end."""
        pts = [V(0, 0, 0), V(0, 0, 900), V(300, 200, 1300), V(1200, 100, 1250),
               V(1500, 700, 300)]
        lay = self.layout(Part.makePolygon(pts))
        d = V(0, 0, 1)
        n = d.cross(pts[2] - pts[1]).normalize()
        p = V(0, 0, 0)
        for i, b in enumerate(lay.bends):
            p = p + d * lay.straights[i]
            n = FreeCAD.Rotation(d, b["rotation_deg"]).multVec(n)
            turn = FreeCAD.Rotation(n, b["angle_deg"])
            center = p + n.cross(d) * b["clr_mm"]
            p = center + turn.multVec(p - center)
            d = turn.multVec(d)
        p = p + d * lay.straights[-1]
        self.assertLess((p - pts[-1]).Length, 1e-6)

    def test_shuffled_and_reversed_edges(self):
        a, b, c, d = V(0, 0, 0), V(500, 0, 0), V(500, 400, 0), V(900, 400, 0)
        lay = path.analyze(
            [Part.makeLine(c, b), Part.makeLine(a, b), Part.makeLine(d, c)], CLR)
        self.assertEqual(len(lay.bends), 2)
        self.assertAlmostEqual(sum(lay.straights), 1300 - 4 * CLR, 4)

    def test_split_line_and_split_arc_merge(self):
        lay = self.layout(poly((0, 0, 0), (100, 0, 0), (300, 0, 0)))
        self.assertEqual((lay.straights, lay.bends), ([300.0], []))

        def on_circle(deg):
            return V(100 * math.cos(math.radians(deg)), 100 * math.sin(math.radians(deg)), 0)

        lay = path.analyze([
            Part.Arc(on_circle(0), on_circle(20), on_circle(45)).toShape(),
            Part.Arc(on_circle(45), on_circle(60), on_circle(90)).toShape()], CLR)
        self.assertEqual(len(lay.bends), 1)
        self.assertAlmostEqual(lay.bends[0]["angle_deg"], 90, 6)
        self.assertEqual(lay.straights, [0.0, 0.0])

    def test_rejections(self):
        spline = Part.BSplineCurve()
        spline.interpolate([V(0, 0, 0), V(100, 50, 0), V(200, 0, 0)])
        cases = {
            "too short": poly((0, 0, 0), (100, 0, 0), (100, 500, 0)),
            "closed": poly((0, 0, 0), (900, 0, 0), (900, 900, 0), (0, 0, 0)),
            "doubles back": poly((0, 0, 0), (500, 0, 0), (100, 0, 0)),
            "straight lines and circular arcs": spline.toShape(),
            "branches": Part.Compound([poly((0, 0, 0), (500, 0, 0), (900, 0, 0)),
                                       poly((500, 0, 0), (500, 500, 0))]),
            "separate pieces": Part.Compound([poly((0, 0, 0), (500, 0, 0)),
                                              poly((0, 100, 0), (500, 100, 0))]),
            "not tangent": Part.Wire([
                Part.makeLine(V(-300, 0, 0), V(100, 0, 0)),
                Part.Arc(V(100, 0, 0), V(200, 100, 0), V(300, 0, 0)).toShape()]),
        }
        for text, shape in cases.items():
            with self.assertRaisesRegex(path.PathError, text):
                self.layout(shape)
            if text != "too short":
                with self.assertRaisesRegex(path.PathError, text):
                    path.check(shape.Edges)


class Objects(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("TubingTest")

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def path(self, *points, shape=None):
        w = self.doc.addObject("Part::Feature", "Wire")
        w.Shape = shape or poly(*points)
        return w

    def l_tube(self, **kw):
        return tube.create(self.doc, path=self.path((0, 0, 0), (500, 0, 0), (500, 400, 0)), **kw)

    def assert_failed(self, t):
        self.doc.recompute()
        self.assertFalse(t.isValid())
        self.assertTrue(t.Shape.isNull())
        self.assertEqual(float(t.DevelopedLength), 0.0)
        self.assertEqual((t.Bends, t.BendTable), ([], []))

    def test_shape_and_length(self):
        t = self.l_tube()
        length = 360.3 + ARC90 + 260.3
        ro, ri = 22.225, 22.225 - 3.048
        self.assertTrue(t.isValid() and t.Shape.isValid())
        self.assertEqual(len(t.Shape.Solids), 1)
        self.assertAlmostEqual(float(t.DevelopedLength), length, 3)
        self.assertAlmostEqual(t.Shape.Volume / (math.pi * (ro**2 - ri**2) * length), 1, 6)
        self.assertFalse(t.Shape.isInside(V(100, 0, 0), 1e-6, True))
        self.assertTrue(t.Shape.isInside(V(100, ri + 1, 0), 1e-6, True))

    def test_out_of_plane_tube(self):
        t = tube.create(self.doc, path=self.path(
            (0, 0, 0), (0, 0, 900), (300, 200, 1300), (1200, 100, 1250), (1500, 700, 300)))
        self.assertTrue(t.isValid() and t.Shape.isValid())
        self.assertEqual(len(t.BendTable), 3)

    def test_failures_clear_outputs(self):
        for prop, bad in (("BendRadius", 450), ("BendRadius", 10),
                          ("WallThickness", 30), ("WallThickness", 0)):
            t = self.l_tube()
            good = float(getattr(t, prop))
            setattr(t, prop, bad)
            self.assert_failed(t)
            setattr(t, prop, good)
            self.doc.recompute()
            self.assertTrue(t.isValid(), prop)

    def test_deleted_path(self):
        t = self.l_tube()
        self.doc.removeObject(t.Path.Name)
        self.assert_failed(t)

    def test_path_and_tube_inside_moved_containers(self):
        """The tube must sit on its path wherever either one is nested."""
        body = self.doc.addObject("App::Part", "PathPart")
        body.Placement = FreeCAD.Placement(V(0, 0, 500), FreeCAD.Rotation(V(0, 0, 1), 90))
        w = self.path((0, 0, 0), (300, 0, 0))
        body.addObject(w)
        t = tube.create(self.doc, path=w)
        self.assertLess((t.Shape.BoundBox.Center - V(0, 150, 500)).Length, 1e-6)
        holder = self.doc.addObject("App::Part", "TubePart")
        holder.Placement.Base = V(1000, 0, 0)
        holder.addObject(t)
        t.touch()
        self.doc.recompute()
        self.assertLess((t.Shape.BoundBox.Center - V(-1000, 150, 500)).Length, 1e-6)

    def test_box_is_not_a_path(self):
        self.assert_failed(tube.create(self.doc, path=self.path(shape=Part.makeBox(9, 9, 9))))

    def test_cage_sizes_and_membership(self):
        c = cage.create(self.doc)
        c.DefaultOuterDiameter, c.DefaultWallThickness, c.DefaultBendRadius = 38.1, 2.4, 110
        t = self.l_tube(cage=c)
        self.assertEqual(c.Group, [t])
        self.assertEqual([float(x) for x in (t.OuterDiameter, t.WallThickness, t.BendRadius)],
                         [38.1, 2.4, 110.0])

    def die(self):
        d = die.create(self.doc)
        for name, value in (("TestCutLength", 900), ("TestMark", 400), ("TestBenderAngle", 93),
                            ("TestFinishedAngle", 90), ("TestLegA", 568), ("TestLegB", 445)):
            self.assertFalse(d.Calibrated)
            setattr(d, name, value)
            self.doc.recompute()
        self.assertTrue(d.isValid() and d.Calibrated)
        return d

    def test_die_corrects_the_tube_but_not_its_shape(self):
        t = self.l_tube()
        volume, length = t.Shape.Volume, float(t.DevelopedLength)
        t.Die = d = self.die()
        self.doc.recompute()
        self.assertAlmostEqual(t.Shape.Volume, volume, 3)
        self.assertAlmostEqual(float(t.DevelopedLength), length - 8.59, 2)
        row = export.bender_sheet_rows([t])[0]
        self.assertEqual((row["mark_from_start_mm"], row["bender_angle_deg"],
                          row["finished_angle_deg"], row["calibrated_die"]),
                         ("354.2", "93.0", "90.0", "Die"))
        d.CenterlineRadius = 145
        self.doc.recompute()
        self.assertAlmostEqual(t.Bends[0]["clr_mm"], 145, 6)

    def test_bad_die_blocks_export(self):
        t = self.l_tube()
        t.Die = d = self.die()
        self.doc.recompute()
        d.TestLegA = 300
        self.doc.recompute()
        self.assertFalse(d.isValid() or d.Calibrated)
        with self.assertRaisesRegex(export.ExportError, "because of Die"):
            export.cutsheet_rows([t])
        d.TestLegA = 568
        self.doc.recompute()
        self.assertEqual(len(export.cutsheet_rows([t])), 1)

    def test_die_must_match_the_tube(self):
        t = self.l_tube()
        t.Die = self.die()
        t.OuterDiameter = 38.1
        self.assert_failed(t)
        t = tube.create(self.doc, path=self.path(shape=filleted_l(500, 400, 100)))
        self.assertTrue(t.isValid())
        t.Die = self.die()
        self.assert_failed(t)

    def test_mark_off_the_tube_blocks_export(self):
        t = tube.create(self.doc, path=self.path((0, 0, 0), (142, 0, 0), (142, 400, 0)))
        export.bender_sheet_rows([t])
        t.Die = self.die()
        self.doc.recompute()
        with self.assertRaisesRegex(export.ExportError, "falls off"):
            export.bender_sheet_rows([t])

    def test_save_and_reopen(self):
        def outputs(t):
            return float(t.DevelopedLength), list(t.BendTable), t.Bends, t.Straights

        c = cage.create(self.doc)
        c.DefaultDie = self.die()
        before = outputs(self.l_tube(cage=c))
        with tempfile.TemporaryDirectory() as folder:
            name = os.path.join(folder, "t.FCStd")
            self.doc.saveAs(name)
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.openDocument(name)
            t = self.doc.Tube
            self.assertEqual(before, outputs(t))
            self.assertTrue(t.Die.Calibrated)
            t.Die.CenterlineRadius = 138
            self.doc.recompute()
            self.assertAlmostEqual(t.Bends[0]["clr_mm"], 138, 6)

    def test_unfinished_objects_fail_visibly(self):
        a, b = self.l_tube(), self.l_tube()
        for obj in (gusset.create(self.doc, a, b), landing.create(self.doc, tube=a)):
            self.assertFalse(obj.isValid(), obj.Name)
            self.assertTrue(obj.Shape.isNull())

    def test_exports(self):
        t = self.l_tube()
        t.Label = "Main <hoop> \u00e9"
        straight = tube.create(self.doc, path=self.path((0, 0, 0), (250, 0, 0)))
        with tempfile.TemporaryDirectory() as folder:
            cut, sheet, page = (os.path.join(folder, n) for n in ("c.csv", "b.csv", "b.html"))
            export.write_cutsheet(cut, [t, straight])
            with open(cut, newline="", encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([r["cut_length_mm"] for r in rows], ["840.0", "250.0"])
            self.assertEqual(rows[0]["cut_length_in"], "33.072")
            self.assertEqual(rows[0]["label"], t.Label)

            export.write_bender_sheet(sheet, [straight, t])
            with open(sheet, newline="", encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["mark_from_start_mm"], "360.3")
            self.assertEqual(rows[0]["mark_from_end_mm"], "479.7")

            export.write_bender_sheet(page, [straight, t])
            with open(page, encoding="utf-8") as f:
                text = f.read()
            self.assertIn("Main &lt;hoop&gt; \u00e9", text)
            self.assertIn("360.3 mm", text)
            self.assertIn("NOT CALIBRATED", text)

        with self.assertRaisesRegex(export.ExportError, "no bends"):
            export.bender_sheet_rows([straight])
        t.BendRadius = 450
        self.doc.recompute()
        with self.assertRaisesRegex(export.ExportError, "Main"):
            export.cutsheet_rows([straight, t])
