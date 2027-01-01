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
4. Open a PR against `main`. Squash-merge is the default.

### Style

- Python 3.10+, PEP 8, max line length 99.
- Document objects live in their own module under `tubing/`.
- Geometry helpers that are reused across objects (corner cutouts,
  dimple dies, lightening holes) live in `tubing/gusset.py` for now;
  if the list grows, we'll spin out `tubing/features.py`.
- Bend math lives in `tubing/bend.py`. All angles in degrees at the
  module boundary; convert to radians internally.
- FreeCAD's command API uses PascalCase (`Activated`, `GetResources`,
  `IsActive`) — those names are framework-mandated, not optional.

### Testing

There is no automated test rig yet. For now:
- Load the workbench in a fresh FreeCAD session.
- Walk through the toolbar in order: cage, tube, bend, gusset,
  landing, export.
- Confirm the model recomputes without exceptions and that property
  changes propagate.

When test infrastructure lands it will sit under `tests/` and use
FreeCAD's headless runner.

## License

By contributing you agree your work is licensed under
**LGPL-2.1-or-later**, matching the workbench's [LICENSE](LICENSE).
