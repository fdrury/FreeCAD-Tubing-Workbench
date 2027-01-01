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

"""True-size notch templates as a PDF, one page per tube end.

Needs a running QApplication for its fonts, so it is GUI code.
"""

import math

from PySide import QtCore, QtGui

MARGIN = 10.0  # mm; home printers cannot print closer to the edge
HEADER = 78.0  # mm of text above the template
HEM = 15.0  # mm of paper below the lowest point of the curve

LETTER = (215.9, 279.4)
A4 = (210.0, 297.0)


class _Page:
    """Draws in mm on a QPdfWriter."""

    def __init__(self, painter, dpi):
        self.painter = painter
        self.scale = dpi / 25.4

    def point(self, x, y):
        return QtCore.QPointF(x * self.scale, y * self.scale)

    def pen(self, width, style=QtCore.Qt.SolidLine, gray=0):
        pen = QtGui.QPen(QtGui.QColor(gray, gray, gray))
        pen.setWidthF(width * self.scale)
        pen.setStyle(style)
        self.painter.setPen(pen)

    def line(self, x1, y1, x2, y2):
        self.painter.drawLine(self.point(x1, y1), self.point(x2, y2))

    def curve(self, points):
        self.painter.drawPolyline(QtGui.QPolygonF([self.point(x, y) for x, y in points]))

    def text(self, x, y, width, height, size, text, bold=False, center=False):
        font = QtGui.QFont("Helvetica")
        font.setPixelSize(max(1, int(size * self.scale)))
        font.setBold(bold)
        self.painter.setFont(font)
        option = QtGui.QTextOption(
            QtCore.Qt.AlignHCenter if center else QtCore.Qt.AlignLeft)
        rect = QtCore.QRectF(self.point(x, y), self.point(x + width, y + height))
        self.painter.drawText(rect, text, option)


def page_size(notch):
    """(width, height) in mm: normal paper when the template fits on it."""
    width = math.pi * notch.od + 2.0 * MARGIN
    height = _depth(notch) + HEADER + HEM + 2.0 * MARGIN
    imperial = (QtCore.QLocale.system().measurementSystem()
                != QtCore.QLocale.MetricSystem)
    paper = LETTER if imperial else A4
    for size in (paper, paper[::-1]):
        if width <= size[0] and height <= size[1]:
            return size
    return max(width, paper[0]), max(height, paper[1])


def write(filename, label, notches, landed_on):
    """Write the templates. Raises OSError if the file cannot be written."""
    writer = QtGui.QPdfWriter(filename)
    dpi = 600
    writer.setResolution(dpi)
    writer.setTitle(f"Notch template: {label}")
    _set_page(writer, page_size(notches[0]))
    painter = QtGui.QPainter()
    if not painter.begin(writer):
        raise OSError(f"Cannot write {filename}")
    try:
        for i, notch in enumerate(notches):
            if i:
                _set_page(writer, page_size(notch))
                writer.newPage()
            _draw(_Page(painter, dpi), page_size(notch), label, notch, landed_on)
    finally:
        painter.end()


# --- helpers -------------------------------------------------------------

def _depth(notch):
    return -min(y for _, y in notch.cut)


def _set_page(writer, size):
    paper = QtGui.QPageSize(QtCore.QSizeF(*size), QtGui.QPageSize.Millimeter, "Template",
                            QtGui.QPageSize.ExactMatch)
    writer.setPageLayout(QtGui.QPageLayout(
        paper, QtGui.QPageLayout.Portrait, QtCore.QMarginsF(0, 0, 0, 0)))


def _steps(notch):
    index = ("the outside of the nearest bend" if notch.on_bend
             else "a straight line drawn along the tube. Use the same line for both ends")
    return (
        '1. Print at 100% ("Actual size"). Check the ruler lines below with a tape.\n'
        "2. Cut out the strip and wrap it around the tube, print side out. Its ends "
        "should just meet.\n"
        "3. Line up the TUBE END edge with the square-cut end of the tube, and the INDEX "
        f"edges with {index}.\n"
        "4. Cut along the solid line, square to the tube's surface. The tube drops on with "
        "its inner edge touching. For a tighter joint, cut along the dashed line and "
        "grind the inside edge back until it fits."
    )


def _draw(page, size, label, notch, landed_on):
    width = math.pi * notch.od
    bottom = _depth(notch) + HEM
    text_width = size[0] - 2.0 * MARGIN
    page.pen(0.2)
    page.text(MARGIN, MARGIN, text_width, 8, 5.5,
              f"{label}: {notch.end} of tube", bold=True)
    page.text(MARGIN, MARGIN + 8, text_width, 6, 3.5,
              f"Lands on {landed_on}. Tube OD {notch.od:.2f} mm ({notch.od / 25.4:.3f} in)")
    page.text(MARGIN, MARGIN + 15, text_width, 40, 3.3, _steps(notch))
    for y, length, name in ((60, 100.0, "100 mm"), (68, 101.6, "4 in")):
        y += MARGIN
        page.line(MARGIN, y, MARGIN + length, y)
        for x in (MARGIN, MARGIN + length):
            page.line(x, y - 1.5, x, y + 1.5)
        page.text(MARGIN + length + 3, y - 2, 30, 5, 3.3, name)

    left, top = (size[0] - width) / 2.0, MARGIN + HEADER
    page.line(left, top, left + width, top)
    page.line(left, top + bottom, left + width, top + bottom)
    for x in (left, left + width):
        page.line(x, top, x, top + bottom)
    page.pen(0.15, QtCore.Qt.DotLine, gray=150)  # quarter turns
    for quarter in (1, 2, 3):
        x = left + width * quarter / 4.0
        page.line(x, top, x, top + bottom)

    def placed(points):
        return [(left + x, top - y) for x, y in points]

    page.pen(0.25, QtCore.Qt.DashLine)
    page.curve(placed(notch.outside))
    page.pen(0.35)
    page.curve(placed(notch.cut))
    page.text(left, top - 4.5, width, 4, 3, "TUBE END", center=True)
    page.text(left + 1, top + bottom - 5, 30, 4, 3, "INDEX")
    page.text(left, top + bottom - 5, width, 4, 3, "KEEP THIS SIDE", center=True)
