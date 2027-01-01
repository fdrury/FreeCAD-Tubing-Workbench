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

"""Flat plates as a DXF file for laser, plasma or waterjet cutting.

Written as plain R12 DXF in mm, which every cutting program reads.
"""

import math

import Part

SPACING = 20.0  # mm between plates
TEXT_HEIGHT = 4.0

CUT = "CUT"
FLARED = "FLARED_HOLES"
NOTES = "NOTES"


def write(filename, plates):
    """Write [(Plate, label, material), ...] side by side."""
    body = []
    x = 0.0
    for plate, label, material in plates:
        box = plate.flat_face().BoundBox
        dx, dy = x - box.XMin, -box.YMin
        for edge in plate.outline.Edges:
            body += _edge(edge, dx, dy)
        notes = [label, f"{plate.thickness:.2f} mm ({plate.thickness / 25.4:.3f} in) {material}"]
        if plate.hole is not None:
            center, diameter, flare = plate.hole
            hx, hy = center.x + dx, center.y + dy
            if flare > 0:
                # The hole to drill before flaring is smaller and depends on
                # the die, so mark the center instead of drawing a circle
                # that someone could cut.
                body += _line(FLARED, hx - 3, hy, hx + 3, hy)
                body += _line(FLARED, hx, hy - 3, hx, hy + 3)
                notes.append(f"Flared hole, {diameter:.1f} mm finished: "
                             "cut to the die maker's size")
            else:
                body += _entity("CIRCLE", CUT, (10, hx), (20, hy), (30, 0.0),
                                (40, diameter / 2.0))
        for i, note in enumerate(notes, 1):
            body += _entity("TEXT", NOTES, (10, x), (20, -i * 1.6 * TEXT_HEIGHT), (30, 0.0),
                            (40, TEXT_HEIGHT), (1, _ascii(note)))
        longest = max(len(n) for n in notes) * TEXT_HEIGHT
        x += max(box.XLength, longest) + SPACING

    header = [(0, "SECTION"), (2, "HEADER"), (9, "$ACADVER"), (1, "AC1009"),
              (9, "$INSUNITS"), (70, 4), (0, "ENDSEC"), (0, "SECTION"), (2, "ENTITIES")]
    with open(filename, "w", encoding="ascii", newline="\r\n") as f:
        for code, value in header + body + [(0, "ENDSEC"), (0, "EOF")]:
            f.write(f"{code}\n{value:.6f}\n" if isinstance(value, float)
                    else f"{code}\n{value}\n")


# --- helpers -------------------------------------------------------------

def _entity(kind, layer, *pairs):
    return [(0, kind), (8, layer), *pairs]


def _line(layer, x1, y1, x2, y2):
    return _entity("LINE", layer, (10, x1), (20, y1), (30, 0.0),
                   (11, x2), (21, y2), (31, 0.0))


def _edge(edge, dx, dy):
    first, last = edge.FirstParameter, edge.LastParameter
    a, middle, b = (edge.valueAt(t) for t in (first, (first + last) / 2.0, last))
    if not isinstance(edge.Curve, Part.Circle):
        return _line(CUT, a.x + dx, a.y + dy, b.x + dx, b.y + dy)
    c = edge.Curve.Center

    def angle(p):
        return math.degrees(math.atan2(p.y - c.y, p.x - c.x)) % 360.0

    # DXF arcs always run counter-clockwise.
    start, end = angle(a), angle(b)
    if (angle(middle) - start) % 360.0 > (end - start) % 360.0:
        start, end = end, start
    return _entity("ARC", CUT, (10, c.x + dx), (20, c.y + dy), (30, 0.0),
                   (40, edge.Curve.Radius), (50, start), (51, end))


def _ascii(text):
    return "".join(c if 32 <= ord(c) < 127 else f"\\U+{ord(c):04X}" for c in text)
