# Copyright (c) 2025 Stephen G. Pope
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License along
# with this program; if not, write to the Free Software Foundation, Inc.,
# 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA.

"""Colour tables (LUTs) for the lut3d filter in /v1/ffmpeg/compose.

A LUT is a .cube text file: a few header lines, then one "r g b" line for every point of
a cube of colours. Editors such as Premiere, DaVinci Resolve, Final Cut and CapCut export
them. A link given to lut3d is downloaded, checked here and saved with the .cube ending,
which is how FFmpeg tells which kind of table it reads. Anything else is refused before
FFmpeg sees it.
"""

import os
import re

# 65 points a side is the largest size editors export (about 7 MB of text).
LARGEST_SIDE = 65
LARGEST_BYTES = 12 * 1024 * 1024

HEADER = re.compile(
    r"^(TITLE\s.*|DOMAIN_MIN(\s+-?[\d.eE+-]+){3}|DOMAIN_MAX(\s+-?[\d.eE+-]+){3}|LUT_IN_VIDEO_RANGE|LUT_OUT_VIDEO_RANGE)$"
)
POINT = re.compile(r"^-?[\d.eE+-]+\s+-?[\d.eE+-]+\s+-?[\d.eE+-]+$")


class LutError(ValueError):
    """A link given to lut3d is not a colour table this server will read."""


def check_cube(path):
    """Raises LutError, in plain words, unless the file is a 3D .cube table."""
    if os.path.getsize(path) > LARGEST_BYTES:
        raise LutError("The colour table (LUT) is too big. Use a .cube file under 12 MB.")
    side = None
    points = 0
    with open(path, "rb") as handle:
        raw = handle.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise LutError("The colour table (LUT) is not a .cube text file.") from None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("LUT_3D_SIZE"):
            parts = line.split()
            if len(parts) != 2 or not parts[1].isdigit():
                raise LutError("The colour table (LUT) has a size FFmpeg can't read.")
            side = int(parts[1])
            if side < 2 or side > LARGEST_SIDE:
                raise LutError(
                    f"The colour table (LUT) is {side} points a side. Use one of 2 to {LARGEST_SIDE}."
                )
            continue
        if line.startswith("LUT_1D_SIZE"):
            raise LutError("That is a 1D colour table. Use a 3D .cube LUT.")
        if POINT.match(line):
            points += 1
            continue
        if HEADER.match(line):
            continue
        raise LutError("The colour table (LUT) is not a .cube file.")
    if side is None:
        raise LutError("The colour table (LUT) does not say its size (LUT_3D_SIZE).")
    if points != side ** 3:
        raise LutError("The colour table (LUT) is missing some of its colours.")


def keep_cube(path):
    """Checks a downloaded table and gives it the .cube ending. Returns the new path."""
    try:
        check_cube(path)
    except Exception:
        if os.path.exists(path):
            os.remove(path)
        raise
    root, ending = os.path.splitext(path)
    if ending.lower() == ".cube":
        return path
    cube = f"{root}.cube"
    os.replace(path, cube)
    return cube
