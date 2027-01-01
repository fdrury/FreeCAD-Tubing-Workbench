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

"""Mirror planes for tubes."""

import FreeCAD

PLANE_CUSTOM = "Custom"
NORMALS = {
    "YZ": FreeCAD.Vector(1, 0, 0),
    "XZ": FreeCAD.Vector(0, 1, 0),
    "XY": FreeCAD.Vector(0, 0, 1),
}
PLANES = list(NORMALS) + [PLANE_CUSTOM]


def plane(name, obj):
    """(point, normal) of a mirror plane in global coordinates.

    `obj` is the datum plane to use when `name` is Custom.
    """
    if name != PLANE_CUSTOM:
        return FreeCAD.Vector(), NORMALS[name]
    if obj is None:
        raise ValueError("the mirror plane is Custom, but no plane object is set")
    placement = obj.getGlobalPlacement()
    return placement.Base, placement.Rotation.multVec(FreeCAD.Vector(0, 0, 1))


def is_symmetric(layout, base, normal):
    """True if mirroring would only put the tube on top of itself."""
    points = layout.points()
    mirrored = [p - normal * (2.0 * (p - base).dot(normal)) for p in points]
    return any(
        all((p - q).Length < 0.01 for p, q in zip(points, other))
        for other in (mirrored, mirrored[::-1]))
