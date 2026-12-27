# SPDX-License-Identifier: GPL-3.0-or-later
"""Checks of a level with pickups, a door, lights, fog and a sky."""

from __future__ import annotations

from dataclasses import replace
import json
import math

import bpy
from mathutils import Matrix, Vector

from io_scene_killzone.core.native_grass import NativeClump, NativeGrass
from io_scene_killzone.core.native_level import (
    NativeLevel,
    NativeObjectKey,
    build_static_render_plan,
)
from io_scene_killzone.core.native_mesh_settings import NativeMeshSettings
from io_scene_killzone.core.native_placement import NativePlacedModel
from io_scene_killzone.core.native_posed_model import NativePosedModel
from io_scene_killzone.core.native_skinned_model import NativeSkinnedModel
from io_scene_killzone.core.native_zones import (
    NativeLight,
    NativeLightBox,
    NativeLightZone,
    NativeRenderZone,
    NativeSky,
    NativeZones,
)
from io_scene_killzone.native_layer_nodes import (
    NATIVE_FOG_GROUP,
    NATIVE_LIGHT_NORMAL_PROPERTY,
    NATIVE_NORMAL_SHORTNESS_ATTRIBUTE,
    NATIVE_ZONE_LIGHT_PROPERTIES,
)
from io_scene_killzone.native_level_io import (
    NativeLevelImportResult,
    import_native_level_data,
)
from io_scene_killzone.native_level_view import (
    native_level_collections,
    show_native_level_as_imported,
    show_native_level_from,
)


# Turned a quarter around Z, like all matrices of the game stored by rows.
_TURNED = (
    *(0.0, 1.0, 0.0, 0.0),
    *(-1.0, 0.0, 0.0, 0.0),
    *(0.0, 0.0, 1.0, 0.0),
)
_AXES = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
_IDENTITY = (
    *(1.0, 0.0, 0.0, 0.0),
    *(0.0, 1.0, 0.0, 0.0),
    *(0.0, 0.0, 1.0, 0.0),
    *(0.0, 0.0, 0.0, 1.0),
)


def _placed(
    number: int, role: str, model_token: int, x: float, **changes: object
) -> NativePlacedModel:
    placed = NativePlacedModel(
        key=NativeObjectKey(0x900, number),
        object_id=0x9000 + number,
        type_name=f"Fixture{number}",
        role=role,
        name=f"{role} {number}",
        state="",
        model_token=model_token,
        default_animation_token=0,
        parent_token=0,
        matrix=(*_TURNED, x, 0.0, 0.0, 1.0),
    )
    return replace(placed, **changes)


def _level(level: NativeLevel, model: NativeSkinnedModel) -> NativeLevel:
    crate = _placed(1, "destructible", 0x2000, 100.0)
    # The console has it only 2 metres away.
    sky = _placed(3, "animated", 0x3333, 0.0, matrix=_IDENTITY)
    door = _placed(
        2,
        "toggle",
        0x3333,
        300.0,
        default_animation_token=0x7777,
        parent_token=0x55,
    )
    bushes = NativeGrass(
        key=NativeObjectKey(0xD00, 0),
        object_id=0xD0,
        name="Bushes",
        model_token=0x3500,
        sort_order=9,
        sort_mode=1,
        is_drawn=True,
        maximum_visible_distance=60.0,
        wind_distance=15.0,
        wind_angle=math.pi / 4,
        clumps=tuple(
            NativeClump(
                position=(x, 0.0, 5.0),
                scale=0.5,
                angle=math.tau / 4 + 1.0e-6,
                up=(0.0, 0.0, 1.0),
                color=color,
            )
            for x, color in ((400.0, (1.0, 0.5, 0.0)), (410.0, (0.0,) * 3))
        ),
    )
    grass = (
        bushes,
        replace(
            bushes,
            key=NativeObjectKey(0xD00, 1),
            object_id=0xD1,
            name="Hidden Bushes",
            is_drawn=False,
        ),
    )
    placed_models = (
        _placed(0, "pickup", 0x1000, 200.0),
        crate,
        replace(crate, state="destroyed", model_token=0x3500),
        door,
        sky,
    )
    leaf = next(
        node for node in model.resources if node.key == model.root_key
    )
    # Both bones two metres up.
    raised = (*_IDENTITY[:11], 2.0, *_IDENTITY[12:])
    posed = NativePosedModel(
        model_token=0x3333,
        animation_token=0x7777,
        pose_time=0.5,
        repeats=False,
        skeleton=model.skeleton,
        bone_matrices=(raised, raised),
        leaves=(leaf,),
        linked_parts=(),
    )
    sun = NativeLight(
        key=NativeObjectKey(0xA00, 0),
        object_id=0xA0,
        name="Sun",
        kind="directional",
        matrix=_IDENTITY,
        diffuse=(255, 0, 0, 255),
        ambient=(0, 0, 0, 255),
        intensity=0.5,
        falloff="none",
    )
    lamp = replace(
        sun,
        object_id=0xA1,
        name="Lamp",
        kind="omni",
        ambient=(0, 255, 0, 255),
        intensity=0.25,
    )
    zone = NativeLightZone(
        key=NativeObjectKey(0xB00, 0),
        object_id=0xB0,
        name="Hall",
        boxes=(
            NativeLightBox(
                axes=_AXES,
                center=(200.0, 0.0, 0.0),
                half_extents=(10.0, 20.0, 30.0),
            ),
        ),
        lights=(1,),
        fade_distance=1.0,
        priority=1,
    )
    fog = NativeRenderZone(
        key=NativeObjectKey(0xC00, 0),
        object_id=0xC0,
        name="Haze",
        outline=((0.0, 0.0), (50.0, 0.0), (50.0, 50.0), (0.0, 50.0)),
        height=10.0,
        matrix=_IDENTITY,
        far_plane=90.0,
        fog_enabled=True,
        fog_start=5.0,
        fog_end=60.0,
        fog_start_density=0.0,
        fog_end_density=1.0,
        fog_color=(255, 0, 255, 128),
        fade_distance=0.0,
        priority=1,
        filter_name="",
    )
    return replace(
        level,
        render_plan=build_static_render_plan(
            level.resources,
            level.instances,
            level.collision_instances,
            placed_models,
            grass,
        ),
        grass=grass,
        skinned_instances=(),
        placed_models=placed_models,
        posed_models=(
            posed,
            replace(posed, animation_token=0, bone_matrices=None),
        ),
        zones=NativeZones(
            lights=(sun, lamp),
            light_zones=(zone,),
            render_zones=(fog,),
            sky=NativeSky(
                around_camera_tokens=(sky.object_id,),
                in_level_tokens=(level.instances[1].object_id,),
                near_plane=1.0,
                far_plane=2000.0,
            ),
        ),
        mesh_settings={
            node.key: NativeMeshSettings(
                sort_order=7 if node.object_id == 0x1000 else 3,
                sort_mode=2,
                prelit=True,
                receives_dynamic_shadows=False,
                casts_static_shadows=False,
                casts_dynamic_shadows=False,
                maximum_visible_distance=120.0,
            )
            for node in level.resources
            if node.regular is not None
        },
    )


def _near(actual: object, expected: object) -> None:
    pairs = tuple(zip(tuple(actual), tuple(expected), strict=True))
    assert all(abs(a - b) < 1.0e-4 for a, b in pairs), (
        tuple(actual),
        tuple(expected),
    )


def _check_grass(result: NativeLevelImportResult) -> None:
    """Grass is one object with a small model on each of its points."""

    shown, hidden = result.grass_objects
    assert shown.users_collection[0].name.startswith("Grass")
    assert hidden.users_collection[0].name.startswith("Other States")
    assert not {shown, hidden} & set(result.objects)
    assert result.root_collection["killzone_grass_clump_count"] == 4
    assert shown["killzone_clump_count"] == 2
    assert shown["killzone_wind_distance"] == 15.0
    assert abs(shown["killzone_wind_angle_degrees"] - 45.0) < 1.0e-4
    assert shown.data["killzone_sort_mode"] == "front-to-back"
    assert shown.data["killzone_maximum_visible_distance"] == 60.0

    # The model itself is not in the level.
    (model,) = (
        obj
        for obj in result.root_collection.all_objects
        if obj.get("killzone_path") == "grass-model"
    )
    visible = set(bpy.context.view_layer.objects)
    assert shown in visible
    assert not {hidden, model} & visible

    copies = [
        (item.matrix_world.copy(), len(item.object.data.vertices))
        for item in bpy.context.evaluated_depsgraph_get().object_instances
        if item.is_instance and item.parent.original == shown
    ]
    assert len(copies) == 2
    for (matrix, vertex_count), x in zip(copies, (400.0, 410.0)):
        assert vertex_count == len(model.data.vertices)
        # A quarter turn clockwise at half the size, and a quarter along Y.
        _near(matrix @ Vector((1.0, 0.0, 0.0)), (x, -0.5, 5.0))
        _near(matrix @ Vector((0.0, 1.0, 0.0)), (x + 0.25, 0.0, 5.0))
        _near(matrix @ Vector((0.0, 0.0, 1.0)), (x, 0.0, 5.5))
    for name in NATIVE_ZONE_LIGHT_PROPERTIES:
        light = shown.data.attributes[name].data
        _near(light[0].vector, (1.0, 0.5, 0.0))
        _near(light[1].vector, (0.0, 0.0, 0.0))


def check_native_level_objects(
    level: NativeLevel, model: NativeSkinnedModel
) -> None:
    result = import_native_level_data(
        bpy.context,
        _level(level, model),
        level_path="synthetic/level.placed.core",
        import_textures=False,
    )
    root = result.root_collection
    assert [child.name.split(".")[0] for child in root.children] == [
        "Sky",
        "Props",
        "Other States",
        "Models Without A Place",
        "Lights And Areas",
    ]
    pickup, crate, door, dome = result.placed_objects
    (rubble,) = result.state_objects
    assert json.loads(
        root["killzone_placed_model_count_by_role_json"]
    ) == {"animated": 1, "destructible": 1, "pickup": 1, "toggle": 1}
    assert root["killzone_other_state_count"] == 1

    # Each role has a collection, and what the level hides is turned off.
    for obj, name in (
        (pickup, "Pickups"),
        (crate, "Destructible Objects"),
        (door, "Toggle Objects"),
        (dome, "Sky"),
        (rubble, "Other States"),
    ):
        assert obj.users_collection[0].name.startswith(name), obj.name
    visible = set(bpy.context.view_layer.objects)
    assert {pickup, crate, door, dome} <= visible
    assert not visible & {rubble, *result.unplaced_objects}
    assert not any(obj.get("killzone_path") == "light" for obj in visible)

    # Place and pose.
    for obj, x in ((pickup, 200.0), (crate, 100.0), (rubble, 100.0)):
        _near(obj.matrix_world @ Vector((1.0, 0.0, 0.0)), (x, 1.0, 0.0))
    assert rubble["killzone_state"] == "destroyed"
    assert pickup["killzone_state"] == "initial"
    assert door["killzone_geometry_status"] == "last-pose-of-clip"
    assert door["killzone_parenting_status"] == "parent-transform-included"
    assert dome["killzone_geometry_status"] == "resting-pose"
    leaf = next(
        node for node in model.resources if node.key == model.root_key
    )
    first = leaf.regular.packets[0].vertices[0].local_position
    _near(
        door.data.vertices[0].co, (first[0], first[1], first[2] + 2.0)
    )
    assert door.data is not dome.data

    # How the game draws a mesh is on the mesh.
    assert pickup.data["killzone_sort_order"] == 7
    assert pickup.data["killzone_sort_mode"] == "back-to-front"
    assert pickup.data["killzone_maximum_visible_distance"] == 120.0

    _check_grass(result)

    # Light. The pickup is in the lamp's area, and the crate outside of all.
    for name in NATIVE_ZONE_LIGHT_PROPERTIES:
        _near(pickup[name], (0.0, 0.25, 0.0))
    _near(crate["killzone_zone_light_pos_x"], (0.0, 0.25, 0.0))
    _near(crate["killzone_zone_light_neg_y"], (0.5, 0.25, 0.0))
    # The game's error in static normals turns with the object.
    _near(
        pickup[NATIVE_LIGHT_NORMAL_PROPERTY],
        (1 / 31, -1 / 31, -1 / 31, 30 / 31),
    )
    _near(door[NATIVE_LIGHT_NORMAL_PROPERTY], (0.0, 0.0, 0.0, 1.0))
    # The mesh has how much shorter than 1 they are. Skinned ones are not.
    shortness = pickup.data.attributes[NATIVE_NORMAL_SHORTNESS_ATTRIBUTE]
    assert len(shortness.data) == len(pickup.data.vertices)
    _near((shortness.data[0].value,), (1 / 15,))
    assert NATIVE_NORMAL_SHORTNESS_ATTRIBUTE not in door.data.attributes
    # A model without a place gets no light, but must not be black.
    for name in NATIVE_ZONE_LIGHT_PROPERTIES:
        _near(result.unplaced_objects[0][name], (1.0, 1.0, 1.0))

    lights = {
        obj.name.split(".")[0]: obj
        for obj in root.all_objects
        if obj.get("killzone_path") == "light"
    }
    assert set(lights) == {"Sun", "Lamp"}
    assert lights["Sun"].data.type == "SUN"
    # A light of the game shines along its own +Y.
    _near(
        lights["Sun"].matrix_world.to_3x3() @ Vector((0.0, 0.0, -1.0)),
        (0.0, 1.0, 0.0),
    )
    assert lights["Lamp"].data.type == "POINT"
    area = next(
        obj
        for obj in root.all_objects
        if obj.get("killzone_path") == "light-area"
    )
    _near(area.matrix_world @ Vector((1.0, 1.0, 1.0)), (210.0, 20.0, 30.0))
    assert area["killzone_lights"].startswith("Lamp")

    # The part of the sky that follows the camera lies behind the scenery,
    # and shows its inside.
    sky = result.sky_object
    assert dome.parent == sky
    assert "killzone_sky" in result.static_instance_objects[1]
    assert sky["killzone_sky_scale"] > 1.0
    bpy.context.view_layer.update()
    reach = max(
        (obj.matrix_world @ Vector(corner)).length
        for obj in (pickup, crate, door)
        for corner in obj.bound_box
    )
    distance = min(
        (dome.matrix_world @ vertex.co).length
        for vertex in dome.data.vertices
    )
    assert distance > reach * 0.999, (distance, reach)
    assert all(
        polygon.normal.dot(polygon.center) <= 0.0
        for polygon in dome.data.polygons
    )

    # Fog comes from the place of the camera, and is off until then.
    fog = bpy.data.node_groups.get(NATIVE_FOG_GROUP)
    assert root in native_level_collections(bpy.context.scene)
    view, radius = show_native_level_from(root, Vector((20.0, 20.0, 5.0)))
    fog = bpy.data.node_groups[NATIVE_FOG_GROUP]
    values = {
        name: fog.nodes[name].outputs[0].default_value
        for name in ("Start", "End", "Strength")
    }
    assert values == {"Start": 5.0, "End": 60.0, "Strength": 1.0}
    _near(
        fog.nodes["Color"].outputs[0].default_value, (1.0, 0.0, 1.0, 1.0)
    )
    assert view.far_plane == 90.0
    assert radius >= distance * 0.999
    _near(sky.location, (20.0, 20.0, 5.0))
    show_native_level_from(root, Vector((-20.0, 0.0, 0.0)))
    assert fog.nodes["Strength"].outputs[0].default_value == 0.0
    show_native_level_from(root, Vector((20.0, 20.0, 5.0)))
    show_native_level_as_imported(root)
    assert fog.nodes["Strength"].outputs[0].default_value == 0.0
    assert sky.location.length == 0.0
    assert Matrix.Identity(4) == sky.matrix_parent_inverse
