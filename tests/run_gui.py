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

"""Run the toolbar tests in a FreeCAD window: freecad tests/run_gui.py

Set TUBING_TESTS to run only some, for example "Commands.test_exports".
"""

import os
import sys
import unittest

from PySide import QtCore

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def run():
    log = os.environ.get("TUBING_TEST_LOG")
    stream = open(log, "w", encoding="utf-8") if log else sys.__stdout__
    ok = False
    try:
        import test_gui
        loader = unittest.defaultTestLoader
        names = [n.strip() for n in os.environ.get("TUBING_TESTS", "").split(",") if n.strip()]
        suite = (loader.loadTestsFromNames(names, test_gui) if names
                 else loader.loadTestsFromModule(test_gui))
        ok = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite).wasSuccessful()
    finally:
        if stream:
            stream.flush()
        os._exit(0 if ok else 1)


# Let FreeCAD finish starting first.
QtCore.QTimer.singleShot(1500, run)
