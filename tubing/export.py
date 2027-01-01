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

"""Shop paperwork: cutsheet and bender sheet files. No GUI code here."""

import csv
import html
import math

import Part

from tubing import die as die_mod
from tubing import inspection
from tubing import path as path_mod
from tubing import tube as tube_mod

MM_PER_INCH = 25.4

BENDER_NOTES = [
    "Measure and mark the tube while it is still straight.",
    "Roll is relative to the previous bend. Positive is counter-clockwise when "
    "looking from the end of the tube back toward its start.",
    "Lengths run to the ends of the path. Notch templates cut back from there.",
]
CALIBRATED_NOTE = (
    "Calibrated for {die}. Line up each mark, and point the start of the tube the "
    "same way as end A, exactly as in the test bend.")
UNCALIBRATED_NOTE = (
    "NOT CALIBRATED. Marks show where each bend must start, and nothing allows for "
    "springback or stretch. Make a test bend first.")


class ExportError(ValueError):
    """The tubes cannot be exported as they stand."""


def is_tube(obj):
    return type(getattr(obj, "Proxy", None)).__name__ == "Tube"


def check(objects, action="export", what="tubes"):
    """Refuse to use tubes or other parts that did not compute."""
    if not objects:
        raise ExportError(f"There are no {what} to {action}.")
    # When a tube's path or die fails, FreeCAD skips the tube without marking
    # it, so it still shows its old numbers. Check what it depends on too.
    bad = []
    for t in objects:
        failed = [o.Label for o in t.OutListRecursive if not o.isValid()]
        if failed:
            bad.append(f"{t.Label} (because of {', '.join(failed)})")
        elif not t.isValid() or t.Shape.isNull() or "Touched" in t.State:
            bad.append(t.Label)
    if bad:
        raise ExportError("Fix these first, they have errors: " + ", ".join(bad))


def cutsheet_rows(tubes):
    check(tubes)
    rows = []
    for t in tubes:
        rows.append({
            "label": t.Label,
            "material": t.Material,
            "od_mm": _mm(t.OuterDiameter),
            "od_in": _inch(t.OuterDiameter),
            "wall_mm": _mm(t.WallThickness),
            "wall_in": _inch(t.WallThickness),
            "cut_length_mm": _mm(t.DevelopedLength),
            "cut_length_in": _inch(t.DevelopedLength),
            "bends": len(t.Bends),
            "calibrated_die": t.Die.Label if _calibrated(t) else "",
            **_hole_cells(t),
        })
    return rows


def write_cutsheet(filename, tubes):
    _write_csv(filename, cutsheet_rows(tubes))


def bender_sheet_rows(tubes):
    """One row per bend, with the tube's inspection hole repeated on each.

    A straight tube gets a row without a bend if it has a hole to drill.
    """
    check(tubes)
    rows = []
    for t in tubes:
        hole = _hole_cells(t)
        bends = _bend_cells(t)
        if not bends and t.InspectionHole > 0:
            bends = [dict.fromkeys(BEND_COLUMNS, "")]
        rows += [{"label": t.Label, **b, **hole} for b in bends]
    if not rows:
        raise ExportError("The selected tubes have no bends and no inspection holes.")
    return rows


def hole_problems(tubes):
    """What is wrong with where these tubes' inspection holes are, as sentences."""
    return [f"{t.Label}: the inspection hole is {p}." for t in tubes for p in _hole_problems(t)]


def write_bender_sheet(filename, tubes):
    """Write a printable page, or a CSV when `filename` ends in .csv."""
    rows = bender_sheet_rows(tubes)
    if filename.lower().endswith(".csv"):
        _write_csv(filename, rows)
        return
    with open(filename, "w", encoding="utf-8") as f:
        f.write(_bender_html(tubes))


# --- helpers -------------------------------------------------------------

BEND_COLUMNS = (
    "bend", "mark_from_start_mm", "mark_from_start_in", "mark_from_end_mm", "mark_from_end_in",
    "finished_angle_deg", "bender_angle_deg", "roll_deg", "clr_mm", "clr_in", "calibrated_die")
HOLE_COLUMNS = (
    "hole_diameter_mm", "hole_diameter_in", "hole_from_start_mm", "hole_from_start_in",
    "hole_from_end_mm", "hole_from_end_in", "hole_angle_deg", "hole_around_mm",
    "hole_around_in", "hole_index_line", "hole_problem")


def _bend_cells(t):
    cells = []
    for b in tube_mod.bender_rows(t):
        start, end = b["distance_from_start_mm"], b["distance_from_end_mm"]
        if start < 0 or end < 0:
            raise ExportError(
                f"{t.Label}: the mark for bend {b['index']} falls off the end of the "
                "tube. Lengthen that leg and trim it after bending.")
        cells.append(dict(zip(BEND_COLUMNS, (
            b["index"], _mm(start), _inch(start), _mm(end), _inch(end),
            f"{b['angle_deg']:.1f}",
            f"{b['bender_angle_deg']:.1f}" if _calibrated(t) else "",
            f"{b['rotation_deg']:.1f}", _mm(b["clr_mm"]), _inch(b["clr_mm"]),
            t.Die.Label if _calibrated(t) else ""))))
    return cells


def _hole_marks(t, hole):
    """Where to mark the unbent tube: from its start, from its end, and around."""
    start = hole.mark(die_mod.calibration(t.Die).stretch)
    around = math.pi * float(t.OuterDiameter) * hole.shop_angle / 360.0
    return start, float(t.DevelopedLength) - start, around


def _hole_cells(t):
    hole = tube_mod.inspection_hole(t)
    if hole is None:
        return dict.fromkeys(HOLE_COLUMNS, "")
    start, end, around = _hole_marks(t, hole)
    return dict(zip(HOLE_COLUMNS, (
        _mm(hole.diameter), _inch(hole.diameter), _mm(start), _inch(start), _mm(end),
        _inch(end), f"{hole.shop_angle:.1f}", _mm(around), _inch(around), hole.shop_line,
        "; ".join(_hole_problems(t)))))


def _hole_problems(t):
    hole = tube_mod.inspection_hole(t)
    if hole is None:
        return []
    found = [hole.note()] if hole.bend is not None else []
    od = float(t.OuterDiameter)
    spot = Part.Vertex(hole.surface_point(od))
    covering = []
    for other in t.Document.Objects:
        kind = type(getattr(other, "Proxy", None)).__name__
        if (other is t or kind not in ("Tube", "Gusset", "Landing")
                or not other.isValid() or other.Shape.isNull()):
            continue
        if kind == "Tube":
            covered = inspection.under_tube(
                hole, od, tube_mod.layout(other), float(other.OuterDiameter))
        else:
            gap = spot.distToShape(path_mod.global_shape(other))[0]
            covered = gap <= hole.diameter / 2.0
        if covered:
            covering.append(other.Label)
    if covering:
        found.append(f"covered by {', '.join(covering)}")
    return found


def _hole_html(t):
    hole = tube_mod.inspection_hole(t)
    if hole is None:
        return []
    start, end, around = _hole_marks(t, hole)
    where = "on the index line"
    if abs(around) >= 0.05:
        turn = "counter-clockwise" if around > 0 else "clockwise"
        where = (f"{_both(abs(around))} {turn} around the tube from the index line "
                 f"({abs(hole.shop_angle):.1f}&deg;), looking from the end back toward the start")
    line = f"It is {hole.shop_line}."
    if not t.Bends:
        line += " Use the same line for this tube's notch templates."
    parts = [
        f"<p><strong>Inspection hole {_both(hole.diameter)}</strong>, through one wall only. "
        f"On the unbent tube, mark it {_both(start)} from the start, which is {_both(end)} "
        f"from the end, {where}. Draw the index line straight along the unbent tube. "
        f"{line}</p>"]
    parts += [f"<p><strong>CHECK: the inspection hole is {html.escape(p)}.</strong></p>"
              for p in _hole_problems(t)]
    return parts


def _calibrated(tube):
    return tube.Die is not None and tube.Die.Calibrated


def _mm(value):
    return f"{float(value):.1f}" if float(value) >= 100 else f"{float(value):.2f}"


def _inch(value):
    # Rounded twice so that 3/16 in always prints as 0.188.
    return f"{round(float(value) / MM_PER_INCH, 6):.3f}"


def _both(value):
    return f"{_mm(value)} mm ({_inch(value)} in)"


def _write_csv(filename, rows):
    # utf-8-sig so that Excel recognises non-ASCII labels.
    with open(filename, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _bender_html(tubes):
    head = ["Bend", "Mark from start", "Mark from end", "Bend to", "Finished angle",
            "Roll", "CLR"]
    parts = []
    for t in tubes:
        mine = _bend_cells(t)
        parts.append(f"<h1>{html.escape(t.Label)}</h1>")
        parts.append(
            f"<p>{html.escape(t.Material)}, OD {_both(t.OuterDiameter)}, "
            f"wall {_both(t.WallThickness)}<br>"
            f"<strong>Cut length {_both(t.DevelopedLength)}</strong></p>")
        note = (CALIBRATED_NOTE.format(die=t.Die.Label) if _calibrated(t)
                else UNCALIBRATED_NOTE)
        if not mine:
            parts.append("<p>No bends.</p>")
            parts += _hole_html(t)
            continue
        parts.append(f"<p><strong>{html.escape(note)}</strong></p>")
        parts.append("<table><tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr>")
        for r in mine:
            cells = [
                r["bend"],
                f"{r['mark_from_start_mm']} mm<br>{r['mark_from_start_in']} in",
                f"{r['mark_from_end_mm']} mm<br>{r['mark_from_end_in']} in",
                f"{r['bender_angle_deg']}&deg;" if r["bender_angle_deg"] else "?",
                f"{r['finished_angle_deg']}&deg;",
                f"{r['roll_deg']}&deg;",
                f"{r['clr_mm']} mm<br>{r['clr_in']} in",
            ]
            parts.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
        parts.append("</table>")
        parts += _hole_html(t)
    notes = "".join(f"<li>{n}</li>" for n in BENDER_NOTES)
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        "<title>Bender sheet</title><style>"
        "body{font:12pt sans-serif;margin:2em}"
        "table{border-collapse:collapse}"
        "th,td{border:1px solid #444;padding:.4em .8em;text-align:right}"
        "</style></head><body>\n" + "\n".join(parts)
        + f"\n<ul>{notes}</ul>\n</body></html>\n")
