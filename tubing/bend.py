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

Angles are in degrees, lengths in mm. CLR is the centerline bend radius.

A bend's theoretical developed length is its centerline arc. Real benders
differ from that in three ways, which a Calibration holds:

    springback   the tube opens up on release, so it must be bent further
    stretch      the tube comes out longer than it went in
    mark_offset  the bend starts some way past the mark that was lined up
                 on the bender
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Calibration:
    """Corrections for one die. The default makes none."""

    springback: float = 0.0  # extra bender angle / finished angle
    stretch: float = 0.0  # length gained / centerline arc length
    mark_offset: float = 0.0  # mm from the mark to the start of the bend


def calibrate(od: float, clr: float, cut_length_mm: float, mark_mm: float,
              bender_angle: float, finished_angle: float,
              leg_a_mm: float, leg_b_mm: float) -> Calibration:
    """Work out a Calibration from one measured test bend.

    cut_length_mm   straight length of the piece before bending
    mark_mm         end A to the mark that was lined up on the bender
    bender_angle    angle read on the bender
    finished_angle  angle the tube is really bent through after release
    leg_a_mm        end A, along the outside of the bend, to a straightedge
                    held against the outside of the other leg
    leg_b_mm        the same from end B

    Raises ValueError for readings that cannot be right.
    """
    if not 60.0 <= finished_angle <= 120.0:
        raise ValueError("the test bend should be close to 90 degrees (60 to 120)")
    half = math.tan(math.radians(finished_angle) / 2.0)
    setback = clr * half
    arc = math.radians(finished_angle) * clr
    # The outside faces meet beyond the point where the centerlines do.
    center_a = leg_a_mm - od / 2.0 * half
    center_b = leg_b_mm - od / 2.0 * half
    stretch = (center_a + center_b - (cut_length_mm - arc + 2.0 * setback)) / arc
    springback = bender_angle / finished_angle - 1.0
    if not -0.05 <= springback <= 0.25:
        raise ValueError(
            f"springback works out as {springback:.0%}; check the bender angle "
            "and the finished angle")
    if not -0.05 <= stretch <= 0.15:
        raise ValueError(
            f"stretch works out as {stretch:.0%}; check the test cut length, both "
            "legs, the tube OD and the centerline radius")
    return Calibration(springback, stretch, center_a - setback - mark_mm)


def developed_length(theta_deg: float, clr: float, stretch: float = 0.0) -> float:
    """Straight tube length that one bend uses up."""
    if not 0.0 < theta_deg < 360.0:
        raise ValueError(
            f"bend angle must be between 0 and 360 degrees, not {theta_deg}; "
            "use rotation_deg for direction"
        )
    return math.radians(theta_deg) * clr * (1.0 - stretch)


def cut_length(straight_segments_mm: list[float], bends: list[dict],
               cal: Calibration = Calibration()) -> float:
    """Total stock length needed for one tube.

    straight_segments_mm: lengths of the straight runs between bends,
        including the two end segments.  Always len(bends) + 1 entries.
    bends: list of {"angle_deg", "clr_mm", "rotation_deg"}.
    """
    if len(straight_segments_mm) != len(bends) + 1:
        raise ValueError(
            "straight_segments must have exactly one more entry than bends"
        )
    return sum(straight_segments_mm) + sum(
        developed_length(b["angle_deg"], b["clr_mm"], cal.stretch) for b in bends)


def bender_template(bends: list[dict], straight_segments_mm: list[float],
                    cal: Calibration = Calibration()) -> list[dict]:
    """Per-bend instructions for a manual rotary draw bender.

    For each bend, returns:
        index                   1-based bend number
        distance_from_start_mm  where to mark the straight, unbent tube,
                                from its start
        distance_from_end_mm    the same mark, from its other end
        angle_deg               finished bend angle
        bender_angle_deg        angle to bend to on the bender
        rotation_deg            roll between this bend and the previous
                                (0 for the first bend), as given in `bends`
        clr_mm                  centerline radius of this bend
    """
    total = cut_length(straight_segments_mm, bends, cal)
    out = []
    consumed = 0.0
    for i, bend in enumerate(bends):
        consumed += straight_segments_mm[i]
        mark = consumed - cal.mark_offset
        out.append({
            "index": i + 1,
            "distance_from_start_mm": mark,
            "distance_from_end_mm": total - mark,
            "angle_deg": bend["angle_deg"],
            "bender_angle_deg": bend["angle_deg"] * (1.0 + cal.springback),
            "rotation_deg": bend.get("rotation_deg", 0.0),
            "clr_mm": bend["clr_mm"],
        })
        consumed += developed_length(bend["angle_deg"], bend["clr_mm"], cal.stretch)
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
