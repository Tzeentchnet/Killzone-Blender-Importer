# SPDX-License-Identifier: GPL-3.0-or-later
"""Show an imported level as the game does from one place.

The fog of a level depends on where the camera is, and its sky moves along
with it. An import cannot know that place. It stores the fog areas on the
level's collection, so that this module can look them up later.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict
import json

import bpy
from mathutils import Vector

from .core.native_level import NativeObjectKey
from .core.native_zones import (
    NativeRenderZone,
    NativeView,
    NativeZones,
    native_view_at,
)
from .native_layer_nodes import native_fog_group


SKY_PATH = "sky-around-camera"
_ZONES_PROPERTY = "killzone_render_zones_json"


def store_native_render_zones(
    collection: bpy.types.Collection,
    zones: Iterable[NativeRenderZone],
) -> None:
    collection[_ZONES_PROPERTY] = json.dumps(
        [asdict(zone) for zone in zones], separators=(",", ":")
    )


def _tuples(value: object) -> object:
    if isinstance(value, list):
        return tuple(_tuples(entry) for entry in value)
    return value


def _load_native_render_zones(
    collection: bpy.types.Collection,
) -> tuple[NativeRenderZone, ...]:
    zones = []
    for document in json.loads(collection[_ZONES_PROPERTY]):
        values = {name: _tuples(value) for name, value in document.items()}
        values["key"] = NativeObjectKey(**document["key"])
        zones.append(NativeRenderZone(**values))
    return tuple(zones)


def native_level_collections(
    scene: bpy.types.Scene,
) -> list[bpy.types.Collection]:
    return [
        collection
        for collection in scene.collection.children_recursive
        if _ZONES_PROPERTY in collection
    ]


def _carriers(level: bpy.types.Collection) -> list[bpy.types.Object]:
    return [
        obj
        for obj in level.all_objects
        if obj.get("killzone_path") == SKY_PATH
    ]


def _set_fog(view: NativeView | None) -> None:
    nodes = native_fog_group().nodes
    fog = None if view is None else view.fog
    nodes["Strength"].outputs[0].default_value = 0.0 if fog is None else 1.0
    if fog is None:
        return
    nodes["Start"].outputs[0].default_value = fog.start
    nodes["End"].outputs[0].default_value = fog.end
    nodes["Color"].outputs[0].default_value = (
        *((channel / 255.0) ** 2.2 for channel in fog.color),
        1.0,
    )


def show_native_level_from(
    level: bpy.types.Collection,
    point: Vector,
) -> tuple[NativeView, float]:
    """Use the fog at ``point``, and put the sky around it.

    Returns what the game shows there, and how far away the sky ends.
    """

    # A level can have been moved as a whole, but the areas have not.
    zones = NativeZones(render_zones=_load_native_render_zones(level))
    view = native_view_at(zones, tuple(point))
    _set_fog(view)
    radius = 0.0
    for carrier in _carriers(level):
        carrier.location = point
        radius = max(radius, carrier.get("killzone_sky_radius", 0.0))
    return view, radius


def show_native_level_as_imported(level: bpy.types.Collection) -> None:
    """No fog, and the sky around the whole level."""

    _set_fog(None)
    for carrier in _carriers(level):
        carrier.location = (0.0, 0.0, 0.0)
