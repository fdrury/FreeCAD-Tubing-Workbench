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

import os

ICONS_DIR = os.path.join(os.path.dirname(__file__), "resources", "icons")

TOOLBAR = [
    "Tubing_CreateDie",
    "Tubing_CreateCage",
    "Tubing_CreateTube",
    "Tubing_ExportCutsheet",
    "Tubing_ExportBenderTemplate",
]

MENU = list(TOOLBAR)

# Written but not registered, because they do not do what their names
# say yet. Move a command into TOOLBAR once it works.
UNFINISHED = [
    "Tubing_SetSymmetry",
    "Tubing_MirrorTube",
    "Tubing_CreateGusset",
    "Tubing_AddDimpleDie",
    "Tubing_CreateLanding",
    "Tubing_SetLandingKind",
    "Tubing_ExportNotchTemplate",
]


def icon_path(name):
    return os.path.join(ICONS_DIR, name)
