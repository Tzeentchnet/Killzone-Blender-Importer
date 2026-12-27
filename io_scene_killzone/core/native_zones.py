# SPDX-License-Identifier: GPL-3.0-or-later

"""Read the lights, light areas, fog areas and sky of a level.

The lookup follows the game's code (``CLightingManager_CullDirectional`` and
``CRenderZoneManager_FindZoneForPoint``). An object takes its light from the
area around its middle, as six colours: one for each direction along the axes.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import math
import struct
from typing import TypeVar

from .core_format import CoreHeader
from .errors import CoreFormatError
from .native_core_sections import (
    NativeCoreSection,
    NativeObjectKey,
    iter_native_core_fields,
)

NativeVector3 = tuple[float, float, float]
# Light on surfaces that face -X, +X, -Y, +Y, -Z and +Z. 1.0 leaves a texture
# as it is.
NativeCubicLight = tuple[NativeVector3, ...]

_SHAPE = struct.Struct("<I15f")
# The game asks for a small box around the point.
_MARGIN = 0.01
_FALLOFFS = ("none", "linear", "square")
# How far the game shows a level where no area says anything.
_DEFAULT_FAR_PLANE = 80.0
_T = TypeVar("_T")


@dataclass(frozen=True, slots=True)
class NativeLight:
    key: NativeObjectKey
    object_id: int
    name: str
    kind: str  # "directional" or "omni"
    # Row vectors with the translation last. A directional light shines along
    # its own +Y.
    matrix: tuple[float, ...]
    diffuse: tuple[int, int, int, int]
    ambient: tuple[int, int, int, int]
    intensity: float
    falloff: str

    @property
    def direction(self) -> NativeVector3:
        x, y, z = self.matrix[4:7]
        length = math.sqrt(x * x + y * y + z * z)
        return x / length, y / length, z / length


@dataclass(frozen=True, slots=True)
class NativeLightBox:
    # Unit length, and at right angles to each other.
    axes: tuple[NativeVector3, NativeVector3, NativeVector3]
    center: NativeVector3
    half_extents: NativeVector3


@dataclass(frozen=True, slots=True)
class NativeLightZone:
    key: NativeObjectKey
    object_id: int
    name: str
    boxes: tuple[NativeLightBox, ...]
    # Positions in ``NativeZones.lights``.
    lights: tuple[int, ...]
    # The area has its full effect only this far inside.
    fade_distance: float
    priority: int


@dataclass(frozen=True, slots=True)
class NativeRenderZone:
    """An area with its own view distance and fog."""

    key: NativeObjectKey
    object_id: int
    name: str
    # Outline in the area's own X and Y. It reaches from 0 to ``height`` along
    # its own Z, and ``matrix`` moves it into the level.
    outline: tuple[tuple[float, float], ...]
    height: float
    matrix: tuple[float, ...]
    far_plane: float
    fog_enabled: bool
    fog_start: float
    fog_end: float
    fog_start_density: float
    fog_end_density: float
    fog_color: tuple[int, int, int, int]
    fade_distance: float
    priority: int
    filter_name: str


@dataclass(frozen=True, slots=True)
class NativeFog:
    """The fog grows evenly from ``start`` to ``end``, where it is complete."""

    start: float
    end: float
    # 0 to 255.
    color: NativeVector3


@dataclass(frozen=True, slots=True)
class NativeView:
    """What a camera sees at its place."""

    far_plane: float
    fog: NativeFog | None


@dataclass(frozen=True, slots=True)
class NativeSky:
    """Which placed objects are the sky, drawn behind everything else."""

    # The game moves these along with the camera. The disc calls them
    # "Nonmoving objects", and the others "Moving objects".
    around_camera_tokens: tuple[int, ...]
    in_level_tokens: tuple[int, ...]
    near_plane: float
    far_plane: float


@dataclass(frozen=True, slots=True)
class NativeZones:
    lights: tuple[NativeLight, ...] = ()
    light_zones: tuple[NativeLightZone, ...] = ()
    render_zones: tuple[NativeRenderZone, ...] = ()
    sky: NativeSky | None = None


def _parse_light_zone(obj, fields, light_numbers) -> NativeLightZone:
    label = f"LightZone 0x{obj.object_id:08X}"
    blob = obj.blob
    # What follows the shapes cannot be found by name.
    offset, count = fields.records("General.Shapes")
    offset = -(-offset // 4) * 4
    lights_offset = offset + count * _SHAPE.size
    light_count = struct.unpack_from("<I", blob, 4)[0]
    rest = lights_offset + light_count * 4
    if rest + 8 > len(blob) or any(blob[rest + 8 :]):
        raise CoreFormatError(f"{label} has an unexpected size")
    boxes = []
    for index in range(count):
        kind, *values = _SHAPE.unpack_from(blob, offset + index * _SHAPE.size)
        if kind != 0 or not all(math.isfinite(value) for value in values):
            raise CoreFormatError(f"{label} has an unknown shape")
        boxes.append(
            NativeLightBox(
                axes=(tuple(values[0:3]), tuple(values[3:6]), tuple(values[6:9])),
                center=tuple(values[9:12]),
                half_extents=tuple(values[12:15]),
            )
        )
    tokens = struct.unpack_from(f"<{light_count}I", blob, lights_offset)
    try:
        lights = tuple(light_numbers[token] for token in tokens)
    except KeyError as exc:
        raise CoreFormatError(f"{label} names a missing light") from exc
    fade_distance, priority = struct.unpack_from("<fi", blob, rest)
    return NativeLightZone(
        key=obj.key,
        object_id=obj.object_id,
        name=fields.string("General.Name"),
        boxes=tuple(boxes),
        lights=lights,
        fade_distance=fade_distance,
        priority=priority,
    )


def _signed(value: int) -> int:
    return value - 0x1_0000_0000 if value & 0x8000_0000 else value


def parse_native_zones(
    header: CoreHeader,
    sections: tuple[NativeCoreSection, ...],
) -> NativeZones:
    lights: list[NativeLight] = []
    light_numbers: dict[int, int] = {}
    for type_name, kind in (
        ("DirectionalLight", "directional"),
        ("OmniLight", "omni"),
    ):
        for obj, fields in iter_native_core_fields(
            header, sections, type_name
        ):
            falloff = fields.word("General.Falloff Type")
            if falloff >= len(_FALLOFFS):
                raise CoreFormatError(
                    f"{type_name} 0x{obj.object_id:08X} has an unknown falloff"
                )
            light_numbers[obj.object_id] = len(lights)
            lights.append(
                NativeLight(
                    key=obj.key,
                    object_id=obj.object_id,
                    name=fields.string("General.Name"),
                    kind=kind,
                    matrix=fields.matrix("General.Orientation"),
                    diffuse=fields.color("Color.Diffuse"),
                    ambient=fields.color("Color.Ambient"),
                    intensity=fields.float("Color.Intensity"),
                    falloff=_FALLOFFS[falloff],
                )
            )

    render_zones = tuple(
        NativeRenderZone(
            key=obj.key,
            object_id=obj.object_id,
            name=fields.string("General.Name"),
            outline=fields.array("General.Points", "2f"),
            height=fields.float("General.Height"),
            matrix=fields.matrix("General.Orientation"),
            far_plane=fields.float("Render.Far plane"),
            fog_enabled=fields.flag("Fog.Enabled"),
            fog_start=fields.float("Fog.Start"),
            fog_end=fields.float("Fog.End"),
            fog_start_density=fields.float("Fog.Start density"),
            fog_end_density=fields.float("Fog.End density"),
            fog_color=fields.color("Fog.Color"),
            fade_distance=fields.float("General.Fade distance"),
            priority=_signed(fields.word("General.Priority")),
            filter_name=fields.string("Game specific.Filter name"),
        )
        for obj, fields in iter_native_core_fields(
            header, sections, "RenderZone"
        )
    )
    skies = tuple(
        NativeSky(
            around_camera_tokens=fields.tokens("Objects.Nonmoving objects"),
            in_level_tokens=fields.tokens("Objects.Moving objects"),
            near_plane=fields.float("Camera.Near plane"),
            far_plane=fields.float("Camera.Far plane"),
        )
        for _, fields in iter_native_core_fields(header, sections, "SkyScene")
    )
    if len(skies) > 1:
        raise CoreFormatError("Native level has more than one SkyScene")
    return NativeZones(
        lights=tuple(lights),
        light_zones=tuple(
            _parse_light_zone(obj, fields, light_numbers)
            for obj, fields in iter_native_core_fields(
                header, sections, "LightZone"
            )
        ),
        render_zones=render_zones,
        sky=skies[0] if skies else None,
    )


def _sort_like_game(items: Sequence[_T], rank: Callable[[_T], int]) -> list[_T]:
    """Put the highest rank first, with ties in the same order as in the game.

    That order decides which of two areas with one priority counts. The game's
    quicksort picks pivots at random, but from the same numbers each time.
    """

    result = list(items)
    seed = 0

    def sort(start: int, count: int) -> None:
        nonlocal seed
        last = count - 1
        if last <= 0:
            return
        seed = (seed * 1_664_525 + 0x3C6EF35F) & 0xFFFFFFFF
        other = start + (seed >> 8) % last
        result[start], result[other] = result[other], result[start]
        pivot = rank(result[start + last])
        low, high = 0, last
        while True:
            while rank(result[start + low]) > pivot:
                low += 1
            while low < high:
                high -= 1
                if rank(result[start + high]) >= pivot:
                    break
            if low >= high:
                break
            result[start + low], result[start + high] = (
                result[start + high],
                result[start + low],
            )
            low += 1
        result[start + low], result[start + last] = (
            result[start + last],
            result[start + low],
        )
        sort(start, low)
        sort(start + low + 1, last - low)

    sort(0, len(result))
    return result


def _move(matrix: tuple[float, ...], point: NativeVector3) -> NativeVector3:
    return tuple(
        sum(point[row] * matrix[row * 4 + column] for row in range(3))
        + matrix[12 + column]
        for column in range(3)
    )


def _move_back(
    matrix: tuple[float, ...], point: NativeVector3
) -> NativeVector3:
    """The point that ``_move`` moves to ``point``."""

    a, b, c = (matrix[row * 4 : row * 4 + 3] for row in range(3))

    def cross(left, right):
        return (
            left[1] * right[2] - left[2] * right[1],
            left[2] * right[0] - left[0] * right[2],
            left[0] * right[1] - left[1] * right[0],
        )

    def dot(left, right):
        return sum(x * y for x, y in zip(left, right))

    offset = [value - matrix[12 + i] for i, value in enumerate(point)]
    size = dot(a, cross(b, c))
    if size == 0.0:
        raise CoreFormatError("A fog area has a matrix without an inverse")
    return (
        dot(offset, cross(b, c)) / size,
        dot(offset, cross(c, a)) / size,
        dot(offset, cross(a, b)) / size,
    )


def _depth_in_render_zone(
    area: NativeRenderZone, point: NativeVector3
) -> float | None:
    """Distance to the nearest side, or None outside of the area."""

    x, y, z = _move_back(area.matrix, point)
    if not 0.0 <= z <= area.height:
        return None
    nearest = None
    for (ax, ay), (bx, by) in zip(
        area.outline, area.outline[1:] + area.outline[:1]
    ):
        side_x, side_y = bx - ax, by - ay
        # The outline runs counter-clockwise, so the inside is on the left.
        if side_x * (y - ay) - side_y * (x - ax) < 0.0:
            return None
        length = side_x * side_x + side_y * side_y
        if length == 0.0:
            continue
        along = ((x - ax) * side_x + (y - ay) * side_y) / length
        spot = ax + side_x * along, ay + side_y * along
        distance = math.dist(spot, (x, y))
        if nearest is None or distance < nearest[0]:
            nearest = distance, spot
    if nearest is None:
        return None
    # The game finds the nearest place in the area's own scale, and measures
    # how far away it is in the level.
    end = 0.0 if z < area.height / 2.0 else area.height
    return min(
        math.dist(_move(area.matrix, place), point)
        for place in ((*nearest[1], z), (x, y, end))
    )


def native_view_at(zones: NativeZones, point: NativeVector3) -> NativeView:
    """How far a camera at ``point`` sees, and through what fog.

    The area with the highest priority counts. Close to its edge it is mixed
    with the next one.
    """

    # The game sorts these the other way round and starts at the end.
    areas = []
    for area in reversed(
        _sort_like_game(zones.render_zones, lambda area: -area.priority)
    ):
        depth = _depth_in_render_zone(area, point)
        if depth is not None:
            areas.append((area, depth))
    if not areas:
        return NativeView(far_plane=_DEFAULT_FAR_PLANE, fog=None)

    def fog_of(area: NativeRenderZone) -> NativeFog | None:
        if not area.fog_enabled:
            return None
        return NativeFog(area.fog_start, area.fog_end, area.fog_color[:3])

    area, depth = areas[0]
    fog = fog_of(area)
    if depth >= area.fade_distance or len(areas) == 1:
        return NativeView(far_plane=area.far_plane, fog=fog)
    share = depth / area.fade_distance
    below = areas[1][0]
    other = fog_of(below)

    def mix(first: float, second: float) -> float:
        return second + (first - second) * share

    if fog is not None and other is not None:
        fog = NativeFog(
            mix(fog.start, other.start),
            mix(fog.end, other.end),
            tuple(map(mix, fog.color, other.color)),
        )
    return NativeView(far_plane=mix(area.far_plane, below.far_plane), fog=fog)


def _is_around(box: NativeLightBox, point: NativeVector3) -> bool:
    """The point is in the upright box around ``box``."""

    return all(
        abs(point[i] - box.center[i])
        <= sum(
            abs(axis[i]) * extent
            for axis, extent in zip(box.axes, box.half_extents)
        )
        + _MARGIN
        for i in range(3)
    )


def _depth_in_box(box: NativeLightBox, point: NativeVector3) -> float:
    """Distance to the nearest side; negative outside of the box."""

    offset = [value - center for value, center in zip(point, box.center)]
    return min(
        extent - abs(sum(a * b for a, b in zip(axis, offset)))
        for axis, extent in zip(box.axes, box.half_extents)
    )


def native_lights_at(
    zones: NativeZones, point: NativeVector3
) -> tuple[tuple[int, float], ...]:
    """The lights that reach a point, and how much of each there is.

    The area with the highest priority counts. Close to its edge it is mixed
    with the next one. Where there is no area, all lights of the level count.
    """

    # The game looks for an area by the upright boxes around its boxes. In
    # their corners, a turned area has no effect of its own.
    areas = [
        area
        for area in _sort_like_game(
            zones.light_zones, lambda area: area.priority
        )
        if any(_is_around(box, point) for box in area.boxes)
    ]
    everything = tuple(range(len(zones.lights)))
    if not areas:
        return tuple((light, 1.0) for light in everything)
    area = areas[0]
    depth = max(_depth_in_box(box, point) for box in area.boxes)
    if depth < 0.0:
        share = 0.0
    elif depth < area.fade_distance:
        share = depth / area.fade_distance
    else:
        share = 1.0
    result = [(light, share) for light in area.lights]
    if share < 1.0:
        below = areas[1].lights if len(areas) > 1 else everything
        result += [(light, 1.0 - share) for light in below]
    return tuple(result)


def native_light_at(
    zones: NativeZones, point: NativeVector3
) -> NativeCubicLight:
    """The light on an object with its middle at ``point``.

    A light's ambient colour reaches every side, and its diffuse colour those
    that face it. An omni light only has an ambient colour.
    """

    total = [[0.0, 0.0, 0.0] for _ in range(6)]
    for number, share in native_lights_at(zones, point):
        light = zones.lights[number]
        x, y, z = (
            light.direction if light.kind == "directional" else (0.0, 0.0, 0.0)
        )
        for side, facing in zip(total, (x, -x, y, -y, z, -z)):
            for channel in range(3):
                side[channel] += (
                    (
                        light.ambient[channel]
                        + light.diffuse[channel] * max(facing, 0.0)
                    )
                    * light.intensity
                    / 255.0
                    * share
                )
    return tuple(
        tuple(min(max(value, 0.0), 1.0) for value in side) for side in total
    )
