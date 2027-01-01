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

from tubing import (
    bend, cage, die, dxf, export, gusset, inspection, landing, mirror, notch, path, plate,
    tube)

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


class Notches(unittest.TestCase):
    OD, WALL = 38.1, 3.048

    def layout(self, *points):
        return path.analyze(poly(*points).Edges, CLR)

    def outer(self, layout, od):
        edge = layout.wire.Edges[0]
        disc = Part.Face(Part.Wire(Part.makeCircle(
            od / 2, edge.valueAt(edge.FirstParameter), edge.tangentAt(edge.FirstParameter))))
        return layout.wire.makePipe(disc)

    def check(self, branch, mains, found):
        """Wrap the pattern round the branch and test it against solid mains."""
        solids = [self.outer(m, 44.45) for m in mains]
        els = branch.elements
        if found.end == "start":
            tip, up, bend_el = els[0].start, els[0].direction * -1, els[1:2]
        else:
            tip, up, bend_el = els[-1].end, els[-1].direction, els[-2:-1]
        self.assertEqual(found.on_bend, bool(bend_el))
        if bend_el:
            b = bend_el[0]
            index = ((b.start if found.end == "start" else b.end) - b.center).normalize()
        else:
            index = (V(0, 0, 1) - up * up.z).normalize()

        def inside(x, r, y):
            # Seen from outside with `up` upward, rightward is up x outward.
            turn = FreeCAD.Rotation(up, math.degrees(x / (self.OD / 2)))
            p = tip + turn.multVec(index) * r + up * y
            return any(s.isInside(p, 1e-7, True) for s in solids)

        radii = [self.OD / 2 - self.WALL * i / 4 for i in range(5)]
        for (x, y_cut), (_, y_out) in list(zip(found.cut, found.outside))[::9]:
            self.assertFalse(any(inside(x, r, y_cut - 0.01) for r in radii), x)
            self.assertTrue(any(inside(x, r, y_cut + 0.01) for r in radii), x)
            self.assertFalse(inside(x, radii[0], y_out - 0.01), x)
            self.assertTrue(inside(x, radii[0], y_out + 0.01), x)
            self.assertLessEqual(y_cut, y_out)

    def notch(self, branch, *mains):
        found = notch.notches((branch, self.OD, self.WALL),
                              [notch.TubeSurface(m, 44.45) for m in mains])
        for f in found:
            self.check(branch, mains, f)
        return [f.end for f in found]

    def test_angled_joint(self):
        main = self.layout((0, -500, 0), (0, 500, 0))
        self.assertEqual(self.notch(self.layout((0, 0, 0), (400, 300, 0)), main), ["start"])
        self.assertEqual(self.notch(self.layout((400, 300, 0), (0, 0, 0)), main), ["end"])

    def test_bent_branch_and_off_center_joint(self):
        main = self.layout((0, -500, 0), (0, 500, 0))
        branch = self.layout((700, 500, 400), (400, 100, 0), (0, 0, 2))
        self.assertEqual(self.notch(branch, main), ["end"])

    def test_landing_on_a_bend_and_on_two_tubes(self):
        hoop = self.layout((0, -500, 0), (0, 0, 0), (0, 0, 500))
        middle = hoop.elements[1].point(0.5)
        self.assertEqual(self.notch(self.layout(tuple(middle), (400, -60, 50)), hoop), ["start"])
        a = self.layout((0, -500, 0), (0, 500, 0))
        b = self.layout((0, -300, -400), (0, 300, 400))
        self.assertEqual(self.notch(self.layout((0, 0, 0), (400, 200, 200)), a, b), ["start"])

    def test_diagonal_with_both_ends_on_one_hoop(self):
        hoop = self.layout((-600, 0, 0), (-600, 0, 1150), (600, 0, 1150), (600, 0, 0))
        self.assertEqual(self.notch(self.layout((-600, 0, 300), (0, 0, 1150)), hoop),
                         ["start", "end"])

    def test_both_ends(self):
        a = self.layout((0, -500, 0), (0, 500, 0))
        b = self.layout((600, -500, 0), (600, 500, 0))
        self.assertEqual(self.notch(self.layout((0, 0, 0), (600, 100, 0)), a, b),
                         ["start", "end"])

    def test_flat_landing(self):
        # A tube leaning 30 degrees from upright, run through a floor at z = 5.
        lean = math.radians(30)
        tip = V(0, 0, -20)
        branch = self.layout(tuple(tip), tuple(tip + V(math.sin(lean), 0, math.cos(lean)) * 400))
        found, = notch.notches((branch, self.OD, self.WALL),
                               [notch.FlatSurface(V(0, 0, 5), V(0, 0, 1), "start")])
        up = branch.elements[0].direction * -1
        index = (V(0, 0, 1) - up * up.z).normalize()
        for x, y in found.outside:
            turn = FreeCAD.Rotation(up, math.degrees(x / (self.OD / 2)))
            p = tip + turn.multVec(index) * (self.OD / 2) + up * y
            self.assertAlmostEqual(p.z, 5, 4)
        with self.assertRaisesRegex(notch.NotchError, "through its landing"):
            notch.notches((branch, self.OD, self.WALL),
                          [notch.FlatSurface(V(0, 0, -20), V(0, 0, 1), "start")])

    def test_rejections(self):
        main = self.layout((0, -500, 0), (0, 500, 0))
        for text, points, od in (
                ("too short", ((15, 0, 0), (400, 0, 0)), 38.1),
                ("misses", ((0, 0, 0), (400, 0, 0)), 60.0),
                ("misses", ((0, 0, 15), (400, 0, 15)), 38.1),
                ("too close", ((0, 0, 0), (145, 0, 0), (145, 400, 0)), 38.1)):
            with self.assertRaisesRegex(notch.NotchError, text):
                notch.notches((self.layout(*points), od, 3), [notch.TubeSurface(main, 44.45)])
        self.assertEqual(self.notch(self.layout((100, 0, 0), (400, 0, 0)), main), [])


class Plates(unittest.TestCase):
    SQUARE = [V(0, 0, 0), V(100, 0, 0), V(100, 100, 0), V(0, 100, 0)]

    def test_rounding_and_area(self):
        p = plate.Plate(self.SQUARE, [10, 0, 10, 0], 3)
        self.assertAlmostEqual(p.area(), 1e4 - 2 * (100 - math.pi * 25), 6)
        self.assertAlmostEqual(p.solid().Volume, 3 * p.area(), 6)

    def test_flared_hole(self):
        p = plate.Plate(self.SQUARE, [0] * 4, 2, (V(50, 50, 0), 30, 5))
        solid = p.solid()
        self.assertAlmostEqual(solid.BoundBox.ZMin, 0, 6)
        self.assertAlmostEqual(solid.BoundBox.ZMax, 7, 6)
        self.assertFalse(solid.isInside(V(50 + 14.9, 50, 5), 1e-6, True))
        self.assertTrue(solid.isInside(V(50 + 15.1, 50, 5), 1e-6, True))
        # The flare is as thick as the plate, measured square to itself.
        across = Part.makeLine(V(50 + 14.5, 50, 1), V(50 + 20.5, 50, 7))
        self.assertAlmostEqual(across.common(solid).Length, 2, 6)

    def test_rejections(self):
        for text, radii, hole in (("corner radius", [60] * 4, None),
                                  ("at most 96.0", [0] * 4, (V(50, 50, 0), 97, 0)),
                                  ("flare", [0] * 4, (V(50, 50, 0), 20, 1))):
            with self.assertRaisesRegex(plate.PlateError, text):
                plate.Plate(self.SQUARE, radii, 2, hole)
        with self.assertRaises(plate.PlateError):
            plate.Plate(self.SQUARE[::-1], [0] * 4, 2)
        for bites in ([(V(50, 50, 0), 10)], [(V(50, 0, 0), 100)], [(V(50, 50, 0), 200)]):
            with self.assertRaisesRegex(plate.PlateError, "cutouts are too big"):
                plate.Plate(self.SQUARE, [0] * 4, 2, cutouts=bites)

    def test_cutouts(self):
        bites = [(V(0, 0, 0), 20), (V(100, 0, 0), 10)]
        p = plate.Plate(self.SQUARE, [0] * 4, 3, (V(50, 50, 0), 20, 0), bites)
        quarters = math.pi * (20 ** 2 + 10 ** 2) / 4
        self.assertAlmostEqual(p.area(), 1e4 - quarters - math.pi * 100, 6)
        self.assertAlmostEqual(p.solid().Volume, 3 * p.area(), 6)
        # The hole keeps clear of a cutout as it does of an edge.
        with self.assertRaisesRegex(plate.PlateError, "at most 35.4"):
            plate.Plate(self.SQUARE, [0] * 4, 3, (V(50, 50, 0), 60, 0), [(V(), 50)])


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

    def test_dragged_tube_returns_to_its_path(self):
        t = self.l_tube()
        center = t.Shape.BoundBox.Center
        t.Placement.Base = V(0, 0, 300)
        self.doc.recompute()
        self.assertLess((t.Shape.BoundBox.Center - center).Length, 1e-6)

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

    def gusset(self, a, b, **props):
        """A gusset between two paths, checked against the real tubes."""
        tubes = [tube.create(self.doc, path=self.path(*p)) for p in (a, b)]
        g = gusset.create(self.doc, *tubes)
        for name, value in props.items():
            setattr(g, name, value)
        self.doc.recompute()
        self.assertTrue(g.isValid() and g.Shape.isValid())
        for t, leg in zip(tubes, (g.LegA, g.LegB)):
            self.assertLess(g.Shape.common(t.Shape).Volume, 1e-3)
            self.assertLess(g.Shape.distToShape(t.Shape)[0], 1e-4)
            # One edge face as long as the leg lies against the tube.
            size = float(g.Thickness) * (float(leg) - float(g.CornerRelief))
            legs = [f for f in g.Shape.Faces if abs(f.Area - size) < 1e-3]
            self.assertLess(min(f.distToShape(t.Shape)[0] for f in legs), 1e-4)
        return g, tubes

    def test_gusset_sits_on_the_tubes(self):
        g, _ = self.gusset(((0, 0, 0), (500, 0, 0)), ((0, 0, 0), (0, 400, 0)))
        box = g.Shape.BoundBox
        r = 22.225
        for got, want in ((box.XMin, r), (box.YMin, r), (box.XMax, r + 76.2),
                          (box.YMax, r + 76.2), (box.ZMin, -1.143), (box.ZMax, 1.143)):
            self.assertAlmostEqual(got, want, 4)
        self.assertAlmostEqual(float(g.JointAngle), 90, 6)

    def test_gusset_does_not_care_how_paths_are_drawn(self):
        a, b = ((0, 0, 0), (500, 0, 0)), ((0, 0, 0), (200, 400, 100))
        centers = [self.gusset(p, q)[0].Shape.CenterOfMass
                   for p in (a, a[::-1]) for q in (b, b[::-1])]
        for c in centers[1:]:
            self.assertLess((c - centers[0]).Length, 1e-6)

    def test_gusset_corners_of_a_branch(self):
        main, branch = ((0, -500, 0), (0, 500, 0)), ((0, 0, 0), (400, 300, 0))
        g, _ = self.gusset(main, branch)
        self.assertAlmostEqual(float(g.JointAngle), 53.130, 3)
        g, tubes = self.gusset(main, branch, Corner=2)
        self.assertAlmostEqual(float(g.JointAngle), 126.870, 3)
        self.assertEqual(len(gusset.corners_between(*tubes)), 2)
        g.Corner = 3
        self.doc.recompute()
        self.assertFalse(g.isValid())
        self.assertTrue(g.Shape.isNull())

    def test_gusset_on_bent_and_offset_tubes(self):
        hoop = ((-600, 0, 0), (-600, 0, 1150), (600, 0, 1150), (600, 0, 0))
        g, _ = self.gusset(hoop, ((-600, 0, 700), (-600, 800, 300), (-600, 1200, 0)))
        self.assertLess(g.Shape.CenterOfMass.x, -599)
        self.gusset(hoop, ((0, 0, 1150), (-600, 0, 400)), HoleDiameter=20, FlareHeight=4)
        self.gusset(((0, 0, 0), (500, 0, 0)), ((0, 0, 6), (0, 400, 6)),
                    TipWidth=0, CornerRadius=0)

    def test_gusset_cutouts(self):
        paths = ((0, 0, 0), (500, 0, 0)), ((0, 0, 0), (200, 400, 0))
        # Square tips, so that each free corner loses an exact quarter circle.
        g, tubes = self.gusset(*paths, CornerRelief=8, CornerRadius=0)
        phi = math.radians(float(g.JointAngle))
        plain = float(g.PlateArea)
        chamfer = 8 ** 2 * math.sin(phi) / 2
        for mode, inside in (("Free corners", 8), ("All corners", 12)):
            g.CornerCutouts, g.CornerCutoutRadius = mode, 12
            self.doc.recompute()
            self.assertTrue(g.isValid())
            want = plain - 2 * math.pi * 12 ** 2 / 4
            if mode == "All corners":
                want += chamfer - 12 ** 2 * phi / 2
            self.assertAlmostEqual(float(g.PlateArea), want, 4)
            for t in tubes:
                self.assertLess(g.Shape.common(t.Shape).Volume, 1e-3)
                self.assertLess(g.Shape.distToShape(t.Shape)[0], 1e-4)
                # What is left of the leg to weld.
                size = float(g.Thickness) * (76.2 - 12 - inside)
                self.assertTrue([f for f in g.Shape.Faces if abs(f.Area - size) < 1e-3
                                 and f.distToShape(t.Shape)[0] < 1e-4])
        # A bigger relief is not made smaller by the cutout that replaces it.
        g.CornerRelief = 20
        self.doc.recompute()
        self.assertAlmostEqual(
            float(g.PlateArea),
            plain + chamfer - 2 * math.pi * 12 ** 2 / 4 - 20 ** 2 * phi / 2, 4)
        for radius in (12.7, 40):
            g.CornerCutoutRadius = radius
            self.doc.recompute()
            self.assertFalse(g.isValid())
            self.assertTrue(g.Shape.isNull())
        g.CornerCutoutRadius, g.TipWidth, g.CornerRadius = 12, 0, 0
        self.doc.recompute()
        self.assertTrue(g.isValid())

    def test_gusset_rejections(self):
        def tubes(a, b):
            return [tube.layout(tube.create(self.doc, path=self.path(*p))) for p in (a, b)]

        x = ((0, 0, 0), (500, 0, 0))
        for text, other in (("parallel", ((0, 0, 0), (500, 50, 0))),
                            ("do not meet", ((0, 0, 60), (0, 400, 60))),
                            ("do not meet", ((0, 200, 0), (0, 400, 0)))):
            with self.assertRaisesRegex(gusset.GussetError, text):
                a, b = tubes(x, other)
                gusset.corners(a, 22, b, 22)
        a, b = tubes(x, ((0, 0, 0), (0, 400, 0)))
        corner, = gusset.corners(a, 22, b, 22)
        with self.assertRaisesRegex(plate.PlateError, "there is 478.0 mm"):
            gusset.plate(corner, 480, 50, 10, 5, 5, 2)

    def floor(self, z=0.0):
        """A chassis tub whose top face is at height z."""
        box = self.doc.addObject("Part::Box", "Floor")
        box.Length, box.Width, box.Height = 2000, 2000, 10
        box.Placement.Base = V(-1000, -1000, z - 10)
        self.doc.recompute()
        face = next(f"Face{i}" for i, f in enumerate(box.Shape.Faces, 1)
                    if abs(f.CenterOfMass.z - z) < 1e-6)
        return box, [face]

    def leaning_tube(self, through=30):
        """Leans 30 degrees toward +X and runs `through` mm past z = 0."""
        d = V(0.5, 0, math.cos(math.radians(30)))
        return tube.create(self.doc, path=self.path(
            tuple(d * (-through / d.z)), tuple(d * 600)))

    def test_landing_kinds(self):
        box, face = self.floor()
        t = self.leaning_tube()
        made = landing.create(self.doc, t, (box, face), landing.nearest_end(t, (box, face)))
        self.assertEqual(made.TubeEnd, "Start")
        solid = {"Plate": 101.6 * 101.6, "Block": 101.6 * 101.6}
        heights = {"Plate": 3.048, "Box": 25.4, "Block": 25.4}
        made.CornerRadius = 0
        for kind, height in heights.items():
            made.Kind = kind
            self.doc.recompute()
            self.assertTrue(made.isValid() and made.Shape.isValid(), kind)
            b = made.Shape.BoundBox
            self.assertAlmostEqual(b.ZMin, 0, 6)
            self.assertAlmostEqual(b.ZMax, height, 6)
            # Centered where the centerline meets the top of the landing.
            self.assertAlmostEqual(b.Center.x, height * math.tan(math.radians(30)), 6)
            self.assertAlmostEqual(
                float(made.TubeOverlap), (30 + height) / math.cos(math.radians(30)), 6)
            if kind in solid:
                self.assertAlmostEqual(made.Shape.Volume, solid[kind] * height, 3)
        made.Kind = "Box"
        inner = (101.6 - 6.096) ** 2
        for top, bottom in ((True, True), (True, False), (False, False)):
            made.CappedTop, made.CappedBottom = top, bottom
            self.doc.recompute()
            self.assertAlmostEqual(
                made.Shape.Volume,
                101.6 ** 2 * 25.4 - inner * (25.4 - 3.048 * (top + bottom)), 3)

    def test_landing_in_moved_containers(self):
        box, face = self.floor()
        part = self.doc.addObject("App::Part", "Chassis")
        part.Placement.Base = V(0, 0, -40)
        part.addObject(box)
        holder = self.doc.addObject("App::Part", "Holder")
        holder.Placement.Base = V(500, 0, 0)
        t = self.leaning_tube()
        made = landing.create(self.doc, t, (box, face))
        self.assertAlmostEqual(made.Shape.BoundBox.ZMin, -40, 6)
        x = made.Shape.BoundBox.Center.x
        holder.addObject(made)
        made.touch()
        self.doc.recompute()
        self.assertAlmostEqual(made.Shape.BoundBox.Center.x, x - 500, 6)

    def test_landing_on_a_rough_mesh(self):
        """A scanned floor: 1 mm of noise, sloping 10 degrees, moved and nested."""
        import random
        import Mesh
        rng = random.Random(1)
        n, step = 60, 8.0
        pts = [[V((i - n / 2) * step, (j - n / 2) * step, rng.uniform(-0.5, 0.5))
                for j in range(n)] for i in range(n)]
        facets = []
        for i in range(n - 1):
            for j in range(n - 1):
                a, b, c, d = pts[i][j], pts[i + 1][j], pts[i + 1][j + 1], pts[i][j + 1]
                facets += [a, b, c, a, c, d]
        scan = self.doc.addObject("Mesh::Feature", "Scan")
        scan.Mesh = Mesh.Mesh(facets)
        scan.Placement = FreeCAD.Placement(V(0, 0, 7), FreeCAD.Rotation(V(0, 1, 0), 10))
        part = self.doc.addObject("App::Part", "Chassis")
        part.Placement.Base = V(0, 0, 100)
        part.addObject(scan)
        t = tube.create(self.doc, path=self.path((0, 0, 90), (0, 0, 700)))
        made = landing.create(self.doc, t, (scan, []), landing.nearest_end(t, (scan, [])))
        self.assertTrue(made.isValid())
        seat = landing.seat_of(made)
        true = V(math.sin(math.radians(10)), 0, math.cos(math.radians(10)))
        self.assertLess(math.degrees(seat.normal.getAngle(true)), 1.0)
        self.assertAlmostEqual(seat.center.z, 107, 0)

    def test_landing_rejections(self):
        box, face = self.floor()
        made = landing.create(self.doc, self.leaning_tube(), (box, face))
        made.Length = 50
        self.doc.recompute()
        self.assertFalse(made.isValid())
        self.assertTrue(made.Shape.isNull())
        made.Rotation = 90
        self.doc.recompute()
        self.assertTrue(made.isValid())
        layout = tube.layout(self.leaning_tube())
        for text, end, surface in (
                ("does not reach", V(5000, 0, 100), (box, face)),
                ("almost along", V(900, 0, 20), (box, face)),
                ("pick a face", V(0, 0, 100), (box, ["Edge1"]))):
            layout = path.analyze(poly(tuple(end), (0, 0, 0) if "along" in text
                                       else tuple(end + V(0, 0, 100))).Edges, CLR)
            with self.assertRaisesRegex(landing.LandingError, text):
                landing.Seat(layout, "End", surface, 3, 50)

    def test_dxf_reads_back(self):
        import Import
        a, b = (tube.create(self.doc, path=self.path(*p)) for p in (
            ((0, 0, 0), (500, 0, 0)), ((0, 0, 0), (200, 400, 0))))
        g = gusset.create(self.doc, a, b)
        g.HoleDiameter = 15
        g.CornerCutouts = "All corners"
        box, face = self.floor(-50)
        made = landing.create(self.doc, tube.create(
            self.doc, path=self.path((0, 0, -50), (0, 0, 300))), (box, face))
        self.doc.recompute()
        plates = [(gusset.flat_plate(g), "Gusset \u00e9", "1020"),
                  (landing.flat_plate(made), "Floor", "1020")]
        with tempfile.TemporaryDirectory() as folder:
            name = os.path.join(folder, "p.dxf")
            dxf.write(name, plates)
            with open(name, encoding="ascii") as f:
                lines = f.read().split("\n")
            back = FreeCAD.newDocument("DxfBack")
            try:
                Import.readDXF(name, back.Name)
                back.recompute()
                edges = [e for o in back.Objects if hasattr(o, "Shape") and not o.Shape.isNull()
                         for e in o.Shape.Edges]
            finally:
                FreeCAD.closeDocument(back.Name)
        self.assertEqual(lines.count("CIRCLE"), 1)
        want = sum(p.outline.Length for p, _, _ in plates) + math.pi * 15
        self.assertAlmostEqual(sum(e.Length for e in edges), want, 2)
        made.Kind = "Box"
        self.assertIsNone(landing.flat_plate(made))

    def test_dxf_marks_flared_holes_without_a_circle(self):
        p = plate.Plate(Plates.SQUARE, [0] * 4, 2, (V(50, 50, 0), 30, 5))
        with tempfile.TemporaryDirectory() as folder:
            name = os.path.join(folder, "p.dxf")
            dxf.write(name, [(p, "Plate", "steel")])
            with open(name, encoding="ascii") as f:
                lines = f.read().split("\n")
        self.assertNotIn("CIRCLE", lines)
        self.assertEqual(lines.count(dxf.FLARED), 2)

    def test_mirror_follows_its_source(self):
        t = tube.create(self.doc, path=self.path(
            (100, 0, 0), (100, 0, 900), (400, 200, 1300), (1300, 100, 1250)))
        t.Die = self.die()
        m = tube.create_mirror(t, "YZ")

        def compare():
            self.assertTrue(m.isValid())
            a, b = t.Shape.CenterOfMass, m.Shape.CenterOfMass
            self.assertLess((V(-a.x, a.y, a.z) - b).Length, 1e-6)
            self.assertAlmostEqual(float(t.DevelopedLength), float(m.DevelopedLength), 6)
            for x, y in zip(t.Bends, m.Bends):
                self.assertAlmostEqual(x["angle_deg"], y["angle_deg"], 6)
                self.assertAlmostEqual(x["rotation_deg"], -y["rotation_deg"], 6)
            self.assertNotAlmostEqual(t.Bends[1]["rotation_deg"], 0, 0)

        compare()
        t.Path.Shape = poly((150, 0, 0), (150, 0, 900), (500, 200, 1300), (1300, 50, 1250))
        t.WallThickness = 2
        self.doc.recompute()
        compare()
        self.assertEqual(float(m.WallThickness), 2.0)
        t.WallThickness = 50
        self.doc.recompute()
        with self.assertRaisesRegex(export.ExportError, "because of"):
            export.cutsheet_rows([m])

    def test_mirror_custom_plane_and_container(self):
        t = self.l_tube()
        datum = self.doc.addObject("Part::Plane", "Datum")
        datum.Placement = FreeCAD.Placement(V(0, -100, 0), FreeCAD.Rotation(V(1, 0, 0), 90))
        part = self.doc.addObject("App::Part", "Part")
        part.Placement.Base = V(0, 0, 50)
        m = tube.create_mirror(t, "Custom", datum)
        part.addObject(m)
        m.touch()
        self.doc.recompute()
        a, b = t.Shape.CenterOfMass, m.Shape.CenterOfMass
        self.assertLess((V(a.x, -200 - a.y, a.z - 50) - b).Length, 1e-6)
        m.MirrorPlaneObject = None
        self.assert_failed(m)

    def drilled(self, t, where, toward, size=5.0):
        """Check that `t` has one hole, at `where` on its centerline, facing `toward`."""
        toward = V(toward).normalize()
        middle = (float(t.OuterDiameter) - float(t.WallThickness)) / 2
        self.assertTrue(t.isValid() and t.Shape.isValid())
        self.assertFalse(t.Shape.isInside(where + toward * middle, 1e-6, True))
        self.assertTrue(t.Shape.isInside(where - toward * middle, 1e-6, True))
        solid = math.pi * float(t.WallThickness) * (
            float(t.OuterDiameter) - float(t.WallThickness)) * tube.layout(t).wire.Length
        # One wall's worth of metal is gone, not two.
        self.assertAlmostEqual((solid - t.Shape.Volume)
                               / (math.pi * size ** 2 / 4 * float(t.WallThickness)), 1, delta=0.01)

    def drill(self, t, distance, end="Start", angle=0.0, size=5.0):
        t.InspectionHole, t.InspectionHoleDistance = size, distance
        t.InspectionHoleFrom, t.InspectionHoleAngle = end, angle
        self.doc.recompute()
        return t

    def test_inspection_hole_on_either_leg(self):
        # The tube turns left, so the outside of its bend is -Y, and then +X.
        t = self.l_tube()
        for args, where, toward in (
                ((100,), V(100, 0, 0), V(0, -1, 0)),
                ((100, "Start", 90), V(100, 0, 0), V(0, 0, -1)),
                ((100, "Start", 210), V(100, 0, 0), V(0, math.sqrt(3) / 2, 0.5)),
                ((100, "End"), V(500, 300, 0), V(1, 0, 0)),
                ((100, "End", 90), V(500, 300, 0), V(0, 0, -1)),
                ((360.3 + ARC90 + 60, "Start", 90), V(500, 199.7, 0), V(0, 0, -1))):
            self.drilled(self.drill(t, *args), where, toward)
        self.assertEqual(t.InspectionHoleNote, "60.0 mm from the nearest bend")

    def test_inspection_hole_is_marked_on_the_unbent_tube(self):
        t = self.drill(self.l_tube(), 360.3 + ARC90 + 60, angle=270)
        row = export.bender_sheet_rows([t])[0]
        flat = 360.3 + ARC90 + 60
        self.assertEqual((row["hole_from_start_mm"], row["hole_from_end_mm"]),
                         (f"{flat:.1f}", "200.3"))
        self.assertEqual((row["hole_angle_deg"], row["hole_around_mm"]),
                         ("-90.0", f"{-math.pi * 44.45 / 4:.2f}"))
        self.assertEqual(row["hole_index_line"], "the outside of bend 1")
        # A die that stretches the tube brings the mark closer to the start.
        t.Die = self.die()
        self.doc.recompute()
        row = export.bender_sheet_rows([t])[0]
        self.assertEqual((row["hole_from_start_mm"], row["hole_from_end_mm"]),
                         (f"{flat - 8.59:.1f}", "200.3"))

    def test_index_line_runs_the_whole_tube(self):
        # Turning by a bend's roll gets from the outside of the bend before
        # it to its own outside, so both descriptions are the same hole.
        t = tube.create(self.doc, path=self.path(
            (0, 0, 0), (0, 0, 900), (300, 200, 1500), (1300, 100, 1250)))
        total = tube.layout(t).wire.Length
        roll = t.Bends[1]["rotation_deg"]
        self.assertGreater(abs(roll), 10)
        for distance in (80, total / 2, total - 80):
            self.drill(t, distance, "Start", roll)
            a = tube.inspection_hole(t)
            b = tube.inspection_hole(self.drill(t, total - distance, "End", 0))
            self.assertLess((a.center - b.center).Length + (a.out - b.out).Length, 1e-9)
            self.assertAlmostEqual(a.out.dot(a.axis), 0, 9)
            # The sheet says the same thing whichever end was measured from.
            self.assertAlmostEqual(a.shop_angle, roll, 6)
            self.assertAlmostEqual(b.shop_angle, roll, 6)
            self.assertAlmostEqual(b.angle, 0, 6)

    def test_inspection_hole_on_straight_tubes(self):
        t = tube.create(self.doc, path=self.path((0, 0, 0), (400, 300, 0)))
        self.drilled(self.drill(t, 100), V(80, 60, 0), V(0, 0, 1))
        self.assertEqual(t.InspectionHoleNote, "")
        t.InspectionHole = "0.1875 in"
        self.doc.recompute()
        row, = export.bender_sheet_rows([t])
        self.assertEqual((row["bend"], row["hole_diameter_in"]), ("", "0.188"))
        t = tube.create(self.doc, path=self.path((0, 0, 0), (0, 0, 500)))
        self.drilled(self.drill(t, 100, "End"), V(0, 0, 400), V(1, 0, 0))
        # Inside a turned container "top" is still up.
        t = tube.create(self.doc, path=self.path((0, 0, 0), (500, 0, 0)))
        part = self.doc.addObject("App::Part", "Part")
        part.Placement = FreeCAD.Placement(V(10, 20, 30), FreeCAD.Rotation(V(1, 0, 0), 90))
        part.addObject(t)
        self.assertLess((tube.inspection_hole(self.drill(t, 100)).out - V(0, 0, 1)).Length, 1e-9)
        shape = path.global_shape(t)
        self.assertFalse(shape.isInside(V(100, 0, 20.7), 1e-6, True))
        self.assertTrue(shape.isInside(V(100, 0, -20.7), 1e-6, True))

    def test_inspection_hole_mirrored(self):
        bent = ((100, 0, 0), (100, 0, 900), (400, 200, 1300), (1300, 100, 1250))
        for points in (bent, ((100, 0, 0), (500, 300, 200))):
            t = self.drill(tube.create(self.doc, path=self.path(*points)), 120, "End", 37)
            for name, flip in (("YZ", V(-1, 1, 1)), ("XZ", V(1, -1, 1)), ("XY", V(1, 1, -1))):
                m = tube.create_mirror(t, name)
                a, b = tube.inspection_hole(t), tube.inspection_hole(m)
                for p, q in ((a.center, b.center), (a.out, b.out)):
                    p = V(p.x * flip.x, p.y * flip.y, p.z * flip.z)
                    self.assertLess((p - q).Length, 1e-9)
                self.drilled(m, b.center, b.out)
                self.assertAlmostEqual(float(m.InspectionHoleAngle), b.angle, 6)
                if points is bent:
                    self.assertAlmostEqual(b.angle, -37, 6)
                self.assertNotIn("Touched", m.State)

    def test_inspection_hole_rejections(self):
        t = self.l_tube()
        for distance, size in ((2, 5), (1e4, 5), (100, 38.4)):
            self.drill(t, distance, size=size)
            self.assert_failed(t)
            self.assertEqual(t.InspectionHoleNote, "")
        self.drill(t, 100, size=0)
        self.assertTrue(t.isValid())
        self.assertIsNone(tube.inspection_hole(t))

    def test_inspection_hole_problems(self):
        hoop, brace = (tube.create(self.doc, path=self.path(*p)) for p in (
            ((0, 0, 0), (0, 0, 900), (1000, 0, 900), (1000, 0, 0)),
            ((0, 0, 500), (0, 600, 200))))

        def problems(*args):
            return export.hole_problems([self.drill(hoop, *args)])

        outside, rear = 0, -90  # the brace goes off toward +Y
        self.assertLess(
            (tube.inspection_hole(self.drill(hoop, 500, "Start", rear)).out - V(0, 1, 0)).Length,
            1e-9)
        self.assertEqual(problems(200, "Start", rear), [])
        self.assertEqual(problems(500, "Start", outside + 30), [])
        self.assertEqual(problems(500, "Start", -rear), [])
        self.assertEqual(problems(500, "Start", rear),
                         ["Tube: the inspection hole is covered by Tube001."])
        g = gusset.create(self.doc, hoop, brace)
        under = float(g.Shape.CenterOfMass.z)
        self.assertEqual(problems(under, "Start", rear),
                         ["Tube: the inspection hole is covered by Gusset."])
        self.assertEqual(problems(under, "Start", rear + 40), [])
        found = problems(900 - 139.7 + 50, "Start", outside)
        self.assertEqual(len(found), 1)
        self.assertIn("in bend 1", found[0])
        self.assertIn("in bend 1", hoop.InspectionHoleNote)
        with tempfile.TemporaryDirectory() as folder:
            page = os.path.join(folder, "b.html")
            export.write_bender_sheet(page, [hoop, brace])
            with open(page, encoding="utf-8") as f:
                text = f.read()
        self.assertEqual(text.count("CHECK: the inspection hole is in bend 1"), 1)
        self.assertEqual(text.count("through one wall only"), 1)

    def test_symmetric_tube_is_recognised(self):
        hoop = self.path((-600, 0, 0), (-600, 0, 900), (600, 0, 900), (600, 0, 0))
        layout = tube.layout(tube.create(self.doc, path=hoop))
        self.assertTrue(mirror.is_symmetric(layout, *mirror.plane("YZ", None)))
        self.assertTrue(mirror.is_symmetric(layout, *mirror.plane("XZ", None)))
        self.assertFalse(mirror.is_symmetric(layout, *mirror.plane("XY", None)))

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
        self.assertEqual(export.cutsheet_rows([straight])[0]["hole_diameter_mm"], "")
        t.BendRadius = 450
        self.doc.recompute()
        with self.assertRaisesRegex(export.ExportError, "Main"):
            export.cutsheet_rows([straight, t])
