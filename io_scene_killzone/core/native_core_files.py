# SPDX-License-Identifier: GPL-3.0-or-later
"""Reads a Core file from the disc, together with what belongs to it."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .archive_source import KillzoneArchiveSource
from .errors import CoreFormatError

_GLOW_PALETTE_PATH = "effects/glow/glow-palette.act"
_GLOW_COLORS = 128


@dataclass(frozen=True, slots=True)
class NativeCoreFiles:
    core: bytes
    # Empty for files that hold everything themselves.
    corestream: bytes
    # RGBA of 256 colours for the ``GLOW_8`` textures, which have none of
    # their own. Empty if the source does not have the file with them.
    glow_palette: bytes


def parse_glow_palette(data: bytes) -> bytes:
    """Make the palette of the glow textures as the game does at its start.

    ``data`` is an Adobe colour table. The lower half of the palette is empty.
    The upper half has the first half of the table backwards, with an alpha
    that rises from 128, which the console takes as 1, to 255.
    """

    if len(data) < _GLOW_COLORS * 3:
        raise CoreFormatError("The glow palette is truncated")
    palette = bytearray(_GLOW_COLORS * 4)
    for index in range(_GLOW_COLORS):
        start = (_GLOW_COLORS - 1 - index) * 3
        palette += data[start : start + 3]
        palette.append(_GLOW_COLORS + index)
    return bytes(palette)


def read_native_core_files(
    source_path: str | Path, core_path: str
) -> NativeCoreFiles:
    with KillzoneArchiveSource(source_path) as source:
        entries_by_path = {
            entry.path.as_posix().casefold(): entry
            for entry in source.load_catalog().entries
        }

        def read(path: str) -> bytes | None:
            entry = entries_by_path.get(path.casefold())
            if entry is None:
                return None
            return source.read_entry_range(entry, 0, entry.size)

        core = read(core_path)
        if core is None:
            raise CoreFormatError(f"{core_path}: not in the catalog")
        corestream = read(core_path + "stream")
        glow = read(_GLOW_PALETTE_PATH)
    return NativeCoreFiles(
        core=core,
        corestream=corestream or b"",
        glow_palette=b"" if glow is None else parse_glow_palette(glow),
    )
