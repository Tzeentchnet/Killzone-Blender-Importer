# SPDX-License-Identifier: GPL-3.0-or-later

"""Read grass and bushes: many copies of one model, spread over an area.

The copies, called clumps here, are stored one by one, after a tree of boxes
that lets the game skip those out of view. The tree is not needed here.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct

from .core_format import CoreHeader
from .errors import CoreFormatError
from .native_core_sections import (
    NativeCoreFields,
    NativeCoreObject,
    NativeCoreSection,
    NativeObjectKey,
    iter_native_core_fields,
)
from .native_zones import NativeVector3

_NODE_SIZE = 8
# Position, scale, angle, up axis, a byte without meaning, colour, and another.
_CLUMP = struct.Struct("<3h2B3bx3Bx")
_TURN = 1024


@dataclass(frozen=True, slots=True)
class NativeClump:
    position: NativeVector3
    scale: float
    # Around the up axis, in radians.
    angle: float
    # Between straight up and the normal of the ground, and nearly unit length.
    up: NativeVector3
    # The only light on it, from 0 to 1.
    color: NativeVector3

    @property
    def matrix(self) -> tuple[float, ...]:
        """Row vectors with the translation last, as for all other objects.

        This is where it stands without wind. The scale counts twice along the
        Y axis, as in the game.
        """

        sine, cosine = _sine_and_cosine(self.angle)
        z = tuple(value * self.scale for value in self.up)
        x = _cross((sine, cosine, 0.0), z)
        factor = self.scale / math.hypot(*x)
        x = tuple(value * factor for value in x)
        y = _cross(z, x)
        return (*x, 0.0, *y, 0.0, *z, 0.0, *self.position, 1.0)


@dataclass(frozen=True, slots=True)
class NativeGrass:
    key: NativeObjectKey
    object_id: int
    name: str
    model_token: int
    sort_order: int
    sort_mode: int
    # False for one object on the disc, in ``7.1``.
    is_drawn: bool
    # The game hides clumps that are farther away. Like all distances of the
    # game, it is multiplied by 1.4356 with the normal field of view.
    maximum_visible_distance: float
    # Clumps farther away than this stand still in the wind, which tilts the
    # others by up to this angle, in radians.
    wind_distance: float
    wind_angle: float
    clumps: tuple[NativeClump, ...]


def _cross(first: NativeVector3, second: NativeVector3) -> NativeVector3:
    return (
        first[1] * second[2] - first[2] * second[1],
        first[2] * second[0] - first[0] * second[2],
        first[0] * second[1] - first[1] * second[0],
    )


def _sine_and_cosine(angle: float) -> tuple[float, float]:
    """As rough as in the game, which turns some clumps by two degrees."""

    steps = int(angle * (_TURN / math.tau))
    along = (steps & 0xFF) / 256.0 - 0.5
    middle = 0.7125676 - 0.8502703 * along * along
    rising, falling = middle + along, middle - along
    return (
        (rising, falling),
        (falling, -rising),
        (-rising, -falling),
        (-falling, rising),
    )[(steps >> 8) & 3]


def _parse_clump(values: tuple[int, ...]) -> NativeClump:
    clump = NativeClump(
        position=tuple(value * 0.02 for value in values[:3]),
        scale=values[3] / 64.0,
        angle=values[4] / 255.0 * math.tau,
        up=tuple(value / 127.0 for value in values[5:8]),
        color=tuple(value / 255.0 for value in values[8:11]),
    )
    if clump.scale <= 0.0 or clump.up[2] <= 0.0:
        raise CoreFormatError("a clump does not stand upright or has no size")
    return clump


def _parse_grass(
    obj: NativeCoreObject, fields: NativeCoreFields
) -> NativeGrass | None:
    blob = obj.blob
    node_count, clump_count = struct.unpack_from("<2I", blob, 0)
    if clump_count == 0:
        return None
    # What follows the nodes cannot be found by name.
    offset, _ = fields.records("Generated.Nodes")
    start = -(-offset // 8) * 8 + node_count * _NODE_SIZE
    rest = start + clump_count * _CLUMP.size
    # Two boxes around all clumps come first, and the object's switch last.
    if rest + 92 + 16 > len(blob):
        raise CoreFormatError("the clumps are truncated")
    (model_token,) = struct.unpack_from("<I", blob, rest + 48)
    distances = struct.unpack_from("<2f", blob, rest + 64)
    (wind_angle,) = struct.unpack_from("<f", blob, rest + 88)
    if not all(math.isfinite(value) for value in (*distances, wind_angle)):
        raise CoreFormatError("a distance is not finite")
    return NativeGrass(
        key=obj.key,
        object_id=obj.object_id,
        name=fields.string("General.Name"),
        model_token=model_token,
        sort_order=fields.word("Sorting.Sort Order"),
        sort_mode=fields.word("Sorting.Sort Mode"),
        is_drawn=blob[-16] != 0,
        maximum_visible_distance=distances[0],
        wind_distance=distances[1],
        wind_angle=math.radians(wind_angle),
        clumps=tuple(
            _parse_clump(values)
            for values in _CLUMP.iter_unpack(blob[start:rest])
        ),
    )


def parse_native_grass(
    header: CoreHeader,
    sections: tuple[NativeCoreSection, ...],
) -> tuple[NativeGrass, ...]:
    """Return every grass object that has clumps."""

    result = []
    for obj, fields in iter_native_core_fields(header, sections, "Grass"):
        try:
            grass = _parse_grass(obj, fields)
        except CoreFormatError as exc:
            raise CoreFormatError(
                f"Grass 0x{obj.object_id:08X}: {exc}"
            ) from exc
        if grass is not None:
            result.append(grass)
    return tuple(result)
