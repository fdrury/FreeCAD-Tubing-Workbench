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

from tubing.tube import bender_rows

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
        })
    return rows


def write_cutsheet(filename, tubes):
    _write_csv(filename, cutsheet_rows(tubes))


def bender_sheet_rows(tubes):
    check(tubes)
    rows = []
    for t in tubes:
        for b in bender_rows(t):
            if b["distance_from_start_mm"] < 0 or b["distance_from_end_mm"] < 0:
                raise ExportError(
                    f"{t.Label}: the mark for bend {b['index']} falls off the end of the "
                    "tube. Lengthen that leg and trim it after bending.")
            rows.append({
                "label": t.Label,
                "bend": b["index"],
                "mark_from_start_mm": _mm(b["distance_from_start_mm"]),
                "mark_from_start_in": _inch(b["distance_from_start_mm"]),
                "mark_from_end_mm": _mm(b["distance_from_end_mm"]),
                "mark_from_end_in": _inch(b["distance_from_end_mm"]),
                "finished_angle_deg": f"{b['angle_deg']:.1f}",
                "bender_angle_deg": f"{b['bender_angle_deg']:.1f}" if _calibrated(t) else "",
                "roll_deg": f"{b['rotation_deg']:.1f}",
                "clr_mm": _mm(b["clr_mm"]),
                "clr_in": _inch(b["clr_mm"]),
                "calibrated_die": t.Die.Label if _calibrated(t) else "",
            })
    if not rows:
        raise ExportError("The selected tubes have no bends.")
    return rows


def write_bender_sheet(filename, tubes):
    """Write a printable page, or a CSV when `filename` ends in .csv."""
    rows = bender_sheet_rows(tubes)
    if filename.lower().endswith(".csv"):
        _write_csv(filename, rows)
        return
    with open(filename, "w", encoding="utf-8") as f:
        f.write(_bender_html(tubes, rows))


# --- helpers -------------------------------------------------------------

def _calibrated(tube):
    return tube.Die is not None and tube.Die.Calibrated


def _mm(value):
    return f"{float(value):.1f}" if float(value) >= 100 else f"{float(value):.2f}"


def _inch(value):
    return f"{float(value) / MM_PER_INCH:.3f}"


def _both(value):
    return f"{_mm(value)} mm ({_inch(value)} in)"


def _write_csv(filename, rows):
    # utf-8-sig so that Excel recognises non-ASCII labels.
    with open(filename, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _bender_html(tubes, rows):
    head = ["Bend", "Mark from start", "Mark from end", "Bend to", "Finished angle",
            "Roll", "CLR"]
    parts = []
    for t in tubes:
        mine = [r for r, owner in zip(rows, _owners(tubes)) if owner is t]
        parts.append(f"<h1>{html.escape(t.Label)}</h1>")
        parts.append(
            f"<p>{html.escape(t.Material)}, OD {_both(t.OuterDiameter)}, "
            f"wall {_both(t.WallThickness)}<br>"
            f"<strong>Cut length {_both(t.DevelopedLength)}</strong></p>")
        note = (CALIBRATED_NOTE.format(die=t.Die.Label) if _calibrated(t)
                else UNCALIBRATED_NOTE)
        parts.append(f"<p><strong>{html.escape(note)}</strong></p>")
        if not mine:
            parts.append("<p>No bends.</p>")
            continue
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
    notes = "".join(f"<li>{n}</li>" for n in BENDER_NOTES)
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        "<title>Bender sheet</title><style>"
        "body{font:12pt sans-serif;margin:2em}"
        "table{border-collapse:collapse}"
        "th,td{border:1px solid #444;padding:.4em .8em;text-align:right}"
        "</style></head><body>\n" + "\n".join(parts)
        + f"\n<ul>{notes}</ul>\n</body></html>\n")


def _owners(tubes):
    """The tube each bender_sheet_rows() entry belongs to, in order."""
    return [t for t in tubes for _ in t.Bends]
