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

"""Bend math for tubular structures.

All angles in this module are in degrees unless noted. Lengths are in
the same units the caller passes (FreeCAD's internal unit is mm, so
prefer mm everywhere).

Conventions:
    OD   tube outside diameter
    t    wall thickness
    CLR  centerline bend radius
    K    neutral-axis position, 0..1, as a fraction of a band one wall
         thickness wide centered on the CLR. 0.5 is the centerline and
         the right default for round tube; lower moves the neutral axis
         toward the inside of the bend, higher toward the outside.
    theta bend angle in degrees
"""

from __future__ import annotations

import math


def neutral_radius(clr: float, t: float, k: float) -> float:
    """Radius of the neutral axis.

    This is the centerline when K=0.5; see K in the module docstring.
    """
    if not 0.0 <= k <= 1.0:
        raise ValueError(f"K-factor must be between 0 and 1, not {k}")
    inner_radius = clr - t / 2.0
    return inner_radius + k * t


def developed_length(theta_deg: float, clr: float, t: float, k: float = 0.5) -> float:
    """Arc length along the neutral axis for one bend."""
    r_n = neutral_radius(clr, t, k)
    return math.radians(theta_deg) * r_n


def bend_allowance(theta_deg: float, clr: float, t: float, k: float = 0.5) -> float:
    """Alias for developed_length, named per sheet-metal convention."""
    return developed_length(theta_deg, clr, t, k)


def _bend_arc(bend: dict, clr: float, t: float, k: float) -> float:
    """Developed length of one bend dict, which may carry its own CLR."""
    angle = bend["angle_deg"]
    if not 0.0 < angle < 360.0:
        raise ValueError(
            f"bend angle must be between 0 and 360 degrees, not {angle}; "
            "use rotation_deg for direction"
        )
    return developed_length(angle, bend.get("clr_mm", clr), t, k)


def cut_length(straight_segments_mm: list[float],
               bends: list[dict],
               clr: float, t: float, k: float = 0.5) -> float:
    """Total stock length needed for one tube.

    straight_segments_mm: lengths of the straight runs between bends,
        including the two end segments.  Always len(bends) + 1 entries.
    bends: list of {"angle_deg": ..., "rotation_deg": ...}, optionally
        with "clr_mm" where a bend differs from `clr`.
    """
    if len(straight_segments_mm) != len(bends) + 1:
        raise ValueError(
            "straight_segments must have exactly one more entry than bends"
        )
    arc = sum(_bend_arc(b, clr, t, k) for b in bends)
    return sum(straight_segments_mm) + arc


def bender_template(bends: list[dict],
                    straight_segments_mm: list[float],
                    clr: float, t: float, k: float = 0.5) -> list[dict]:
    """Per-bend instructions for a manual rotary draw bender.

    For each bend, returns:
        index            1-based bend number
        distance_from_start_mm  distance from the leading end of the
                           tube to the same tangent point
        distance_from_end_mm  distance from the trailing end of the tube
                           (the end that hasn't been bent yet) to the
                           tangent point where the bend starts. This is
                           what you mark on the tube before chucking.
        angle_deg          bend angle
        rotation_deg       roll between this bend and the previous
                           (0 for the first bend), as given in `bends`
        clr_mm             centerline radius of this bend
    """
    if len(straight_segments_mm) != len(bends) + 1:
        raise ValueError(
            "straight_segments must have exactly one more entry than bends"
        )
    out = []
    remaining = cut_length(straight_segments_mm, bends, clr, t, k)
    consumed = 0.0
    for i, bend in enumerate(bends):
        consumed += straight_segments_mm[i]
        distance_from_end = remaining - consumed
        out.append({
            "index": i + 1,
            "distance_from_start_mm": consumed,
            "distance_from_end_mm": distance_from_end,
            "angle_deg": bend["angle_deg"],
            "rotation_deg": bend.get("rotation_deg", 0.0),
            "clr_mm": bend.get("clr_mm", clr),
        })
        consumed += _bend_arc(bend, clr, t, k)
    return out


def fishmouth_profile(od_branch: float,
                       od_main: float,
                       angle_deg: float,
                       offset: float = 0.0,
                       n_samples: int = 180) -> list[tuple[float, float]]:
    """2D unrolled coping profile for a fish-mouth notch.

    Returns (x, y) pairs to draw on a flat strip that wraps around the
    branch tube; cut to the profile and the branch will sit against
    the main with the requested intersection angle.

        od_branch  outside diameter of the tube being notched
        od_main    outside diameter of the tube it lands against
        angle_deg  included angle between the two tube axes (90 = tee)
        offset     perpendicular offset between the axes; 0 means the
                   branch axis intersects the main axis
        n_samples  number of points around the branch circumference

    The math: parameterize the branch surface by phi (0..2*pi) around
    its axis. For each phi, intersect the line along the branch axis
    at that radial position with the main cylinder. The axial depth y
    is the y-position of the intersection in the branch's local frame.

    Reference: standard rotary-coping flat-pattern derivation. The
    branch x-axis is "unrolled circumference" = r_b * phi.
    """
    if od_branch <= 0 or od_main <= 0:
        raise ValueError("diameters must be positive")
    r_b = od_branch / 2.0
    r_m = od_main / 2.0
    theta = math.radians(angle_deg)
    sin_t = math.sin(theta)
    cos_t = math.cos(theta)
    pts: list[tuple[float, float]] = []
    for i in range(n_samples + 1):
        phi = 2.0 * math.pi * i / n_samples
        x_b = r_b * math.cos(phi)
        z_b = r_b * math.sin(phi)
        # Branch point in main-tube coordinates (branch axis tilted by theta,
        # offset in x).
        # Solve for axial depth y_b such that (x_m^2 + z_m^2) == r_m^2.
        # Closed form for the standard tee with offset:
        x_m_const = x_b + offset
        a = sin_t * sin_t
        b = -2.0 * z_b * sin_t * cos_t
        c = (x_m_const ** 2) + (z_b * cos_t) ** 2 - r_m ** 2
        disc = b * b - 4 * a * c
        if a == 0 or disc < 0:
            y_b = 0.0
        else:
            y_b = (-b - math.sqrt(disc)) / (2.0 * a)
        pts.append((r_b * phi, y_b))
    return pts


def springback_compensation(theta_deg: float, material: str = "DOM 1020") -> float:
    """Return the extra angle (degrees) to add to compensate for springback.

    Stub. Real values depend on material, bender, lubrication, and CLR;
    most shops calibrate empirically. Defaults are typical for mild
    DOM at 5xOD CLR: ~3% over-bend.
    """
    factor = {
        "DOM 1020": 0.03,
        "4130": 0.05,
        "6061-T6": 0.07,
    }.get(material, 0.03)
    return theta_deg * factor
