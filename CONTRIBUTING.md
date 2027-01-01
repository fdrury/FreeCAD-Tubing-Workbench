# Contributing

Thanks for your interest in the Tubing workbench. This document covers
how to file issues, propose changes, and what shape contributions
should take.

## Filing issues

Use the GitHub issue templates:
- **Bug report** — something that crashes, raises an exception, or
  produces visibly wrong geometry.
- **Feature request** — a new tube/cage/gusset/landing capability, a
  new export, a new symmetry rule.

Please include FreeCAD version, OS, the workbench commit you're on,
and a minimal `.FCStd` file or reproduction steps. Roll-cage sizing
details (OD, wall, CLR, material) help when the report is about bend
or cutsheet output.

## Working on the code

1. Fork the repo and create a feature branch off `main`.
2. Install the workbench in development mode by symlinking (or
   junctioning, on Windows) this checkout into your FreeCAD `Mod/`
   directory. On Windows that is typically:
   `%APPDATA%\FreeCAD\Mod\Tubing`.
3. Make your change. Keep PRs focused on one feature or fix.
4. Open a PR against `main`.

### Branches and commits

We follow FreeCAD's own conventions:

- `main` always works. Nothing is committed to it directly; changes arrive
  from a topic branch.
- Each commit does one thing and passes the tests on its own. Squash
  checkpoint commits before opening the PR.
- Start the commit title with the area it touches, then say what changed:
  `Gusset: Place plates against the tube surfaces`.

### Style

- Python 3.10+, PEP 8, max line length 99.
- Document objects live in their own module under `tubing/`.
- Geometry helpers that are reused across objects (corner cutouts,
  dimple dies, lightening holes) live in `tubing/gusset.py` for now;
  if the list grows, we'll spin out `tubing/features.py`.
- `tubing/path.py` turns a sketch or wire into straights and bends.
- `tubing/notch.py` works out notches; `tubing/notch_pdf.py` draws them.
- Commands that do not work yet stay in `UNFINISHED` in
  `tubing/workbench.py`, off the toolbar.
- Bend math and die calibration live in `tubing/bend.py`; the method is
  described in `docs/die-calibration.md`. All angles in degrees at the
  module boundary; convert to radians internally.
- FreeCAD's command API uses PascalCase (`Activated`, `GetResources`,
  `IsActive`) — those names are framework-mandated, not optional.

### Testing

Tests live in `tests/` and run inside FreeCAD. Each command exits
non-zero on failure:

- `freecadcmd tests/run_headless.py` covers the math, paths, objects and
  exports.
- `freecad tests/run_gui.py` opens a FreeCAD window, drives the toolbar
  commands, and closes it. The workbench must be installed as above.

On Windows both programs are in `C:\Program Files\FreeCAD <version>\bin`.
`freecad` has no console there, so set `TUBING_TEST_LOG` to a file path to
capture its results.

In `execute()`, never raise `NotImplementedError`: FreeCAD silently
ignores it and marks the object valid. Raise `RuntimeError` instead.

## License

By contributing you agree your work is licensed under
**LGPL-2.1-or-later**, matching the workbench's [LICENSE](LICENSE).
