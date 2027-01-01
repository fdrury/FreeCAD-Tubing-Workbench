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

import FreeCADGui


class TubingWorkbench(FreeCADGui.Workbench):
    # FreeCAD runs this file with exec(): __file__ is not defined, and names
    # imported at the top of the file are not visible in this class body.
    from tubing.workbench import icon_path

    MenuText = "Tubing"
    ToolTip = "Parametric tubing for roll cages and tubular frames"
    Icon = icon_path("workbench.svg")

    def Initialize(self):
        from tubing import commands  # noqa: F401  registers commands on import
        from tubing.workbench import TOOLBAR, MENU

        self.appendToolbar("Tubing", TOOLBAR)
        self.appendMenu("Tubing", MENU)

    def Activated(self):
        return

    def Deactivated(self):
        # Required by FreeCAD's Workbench API. No teardown needed:
        # commands stay registered across workbench switches.
        return

    def GetClassName(self):
        return "Gui::PythonWorkbench"


FreeCADGui.addWorkbench(TubingWorkbench())
