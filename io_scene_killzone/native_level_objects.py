# SPDX-License-Identifier: GPL-3.0-or-later
"""Create the Blender objects of a level, each where the game puts it.

An object with one mesh is that mesh. One with several is an empty with the
meshes as its children, so that it can still be moved as a whole.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
import math
import struct

import bpy
from mathutils import Matrix, Vector
import numpy as np

from .core.native_level import (
    NativeCollisionMeshInstance,
    NativeLevel,
    NativeObjectKey,
    NativeSimpleSkinnedInstance,
    NativeStaticInstance,
    NativeStaticOccurrence,
)
from .core.native_placement import NativePlacedModel
from .core.native_posed_model import NativePosedModel
from .core.native_zones import native_light_at
from .native_grass_nodes import add_grass_modifier, build_grass_points
from .native_layer_nodes import (
    NATIVE_LIGHT_NORMAL_PROPERTY,
    NATIVE_ZONE_LIGHT_PROPERTIES,
    set_native_fog_distance_factor,
)
from .native_level_view import SKY_PATH, store_native_render_zones
from .native_model_meshes import (
    build_skinned_mesh,
    build_static_mesh,
    native_object_matrix,
    native_rest_matrix,
)


# Collections by the role of a placed model.
ROLE_COLLECTIONS = {
    "pickup": "Pickups",
    "destructible": "Destructible Objects",
    "physics": "Physics Objects",
    "flag": "Flags",
    "control-point": "Control Points",
    "sensor": "Sensors",
    "animated": "Animated Objects",
    "toggle": "Toggle Objects",
}
SORT_MODES = ("off", "front-to-back", "back-to-front")

# The game reads the parts of a static mesh's normal, 0 to 31, as if their
# middle were 15.5. It is 15, so its normals are these times 30/31, less 1/31.
# The mesh has how long each one is on the disc, which counts, too.
_NORMAL_SCALE = 30.0 / 31.0
_NORMAL_OFFSET = Vector((-1.0 / 31.0,) * 3)
_NEUTRAL_LIGHT = ((1.0, 1.0, 1.0),) * 6


@dataclass(frozen=True, slots=True)
class _Part:
    """One mesh of an object."""

    mesh: bpy.types.Mesh
    leaf_key: NativeObjectKey
    leaf_object_id: int
    source_key: NativeObjectKey | None
    occurrence_index: int | None
    # Turns the normals that the disc has for it into the object's own axes.
    # None for skinned meshes, whose normals the game reads correctly.
    normal_axes: Matrix | None


def _set_reference_key_properties(
    obj: bpy.types.Object,
    prefix: str,
    key: NativeObjectKey,
) -> None:
    obj[f"{prefix}_section_offset"] = key.section_offset
    obj[f"{prefix}_object_index"] = key.object_index


def _set_source_properties(
    obj: bpy.types.Object,
    instance: (
        NativeStaticInstance
        | NativeCollisionMeshInstance
        | NativeSimpleSkinnedInstance
        | NativePlacedModel
    ),
    serialized_type: str,
) -> None:
    obj["killzone_serialized_type"] = serialized_type
    obj["killzone_occurrence_kind"] = f"explicit-{serialized_type}"
    obj["killzone_explicit_instance"] = True
    obj["killzone_source_name"] = instance.name
    obj["killzone_object_id"] = f"0x{instance.object_id:08X}"
    _set_reference_key_properties(obj, "killzone_instance", instance.key)
    obj["killzone_instance_directory_key"] = (
        f"{instance.key.section_offset:08X}:{instance.key.object_index}"
    )
    obj["killzone_parent_token"] = f"0x{instance.parent_token:08X}"
    obj["killzone_source_matrix_f32"] = list(instance.matrix)
    obj["killzone_source_matrix_f32_hex"] = struct.pack(
        "<16f", *instance.matrix
    ).hex()
    obj["killzone_transform_conversion"] = (
        "source-row-vector-matrix-transposed-once"
    )
    if not isinstance(instance, NativePlacedModel):
        obj["killzone_name_string_index"] = instance.name_index
        obj["killzone_name_is_identifier"] = instance.name_is_identifier
        obj["killzone_resource_token"] = f"0x{instance.resource_token:08X}"
        obj["killzone_footer"] = f"0x{instance.footer:08X}"


def _set_collision_properties(
    obj: bpy.types.Object,
    instance: NativeCollisionMeshInstance,
) -> None:
    obj["killzone_collision_group"] = f"0x{instance.collision_group:08X}"
    obj["killzone_collision_enabled"] = instance.collision_enabled
    obj["killzone_collision_resource_token"] = (
        f"0x{instance.collision_resource_token:08X}"
    )
    obj["killzone_collision_resource_type"] = instance.collision_resource_type
    _set_reference_key_properties(
        obj,
        "killzone_collision_resource",
        instance.collision_resource_key,
    )


def _object_color(path: str, object_id: int) -> tuple[float, ...]:
    """Color of a part without textures: blue if the level shows it."""

    variation = ((object_id >> 4) & 0xFF) / 255.0
    if path in ("unplaced", "alternate"):
        return (0.72 + 0.2 * variation, 0.24 + 0.18 * variation, 0.06, 1.0)
    return (0.04, 0.32 + 0.22 * variation, 0.72 + 0.2 * variation, 1.0)


class NativeLevelObjects:
    """Creates objects for one level and keeps count of them."""

    def __init__(
        self,
        level: NativeLevel,
        *,
        sky_collection: bpy.types.Collection | None,
        materials_by_token: dict[int, bpy.types.Material],
        fallback_material: bpy.types.Material,
        report: Callable[[float], None],
    ) -> None:
        self.level = level
        self.sky_collection = sky_collection
        self.materials_by_token = materials_by_token
        self.fallback_material = fallback_material
        self.report = report
        self.winding_corrections = 0
        self.grass_triangle_count = 0
        # Every object with a mesh.
        self.objects: list[bpy.types.Object] = []
        self._collections: dict[str, bpy.types.Collection] = {}
        self._resources = {node.key: node for node in level.resources}
        self._static_meshes: dict[NativeObjectKey, bpy.types.Mesh] = {}
        self._posed_parts: dict[tuple[int, int], list[_Part]] = {}
        self._posed_models = {
            (model.model_token, model.animation_token): model
            for model in level.posed_models
        }
        self._bounds: dict[bpy.types.Mesh, tuple[Vector, ...]] = {}
        # Objects of the sky that the game moves along with the camera.
        self._moving_sky: list[bpy.types.Object] = []
        # How far the scenery reaches from the middle of the coordinates.
        self._reach = 0.0
        # Without lights there is nothing to copy.
        self._zones = level.zones if level.zones.lights else None
        self._sky = {}
        if level.zones.sky is not None:
            sky = level.zones.sky
            self._sky = {
                token: "in-level" for token in sky.in_level_tokens
            } | {
                token: "around-camera" for token in sky.around_camera_tokens
            }
        self._expected = max(
            1,
            len(level.render_plan.instance_occurrences)
            + len(level.render_plan.alternate_occurrences)
            + len(level.render_plan.unplaced_occurrences)
            + len(level.placed_models),
        )

    @property
    def unique_mesh_count(self) -> int:
        return len(self._static_meshes) + sum(
            len(parts) for parts in self._posed_parts.values()
        )

    def collection(
        self,
        name: str,
        parent: bpy.types.Collection,
    ) -> bpy.types.Collection:
        collection = self._collections.get(name)
        if collection is None:
            collection = bpy.data.collections.new(name)
            parent.children.link(collection)
            self._collections[name] = collection
        return collection

    # Meshes.

    def _static_mesh(self, key: NativeObjectKey) -> bpy.types.Mesh:
        mesh = self._static_meshes.get(key)
        if mesh is None:
            mesh, corrections = build_static_mesh(
                self._resources[key],
                self.materials_by_token,
                self.fallback_material,
            )
            self.winding_corrections += corrections
            self._set_mesh_settings(mesh, key)
            self._static_meshes[key] = mesh
        return mesh

    def _set_mesh_settings(
        self, mesh: bpy.types.Mesh, key: NativeObjectKey
    ) -> None:
        settings = self.level.mesh_settings.get(key)
        if settings is None:
            return
        mesh["killzone_sort_order"] = settings.sort_order
        mesh["killzone_sort_mode"] = SORT_MODES[settings.sort_mode]
        mesh["killzone_prelit"] = settings.prelit
        mesh["killzone_receives_dynamic_shadows"] = (
            settings.receives_dynamic_shadows
        )
        mesh["killzone_casts_static_shadows"] = settings.casts_static_shadows
        mesh["killzone_casts_dynamic_shadows"] = settings.casts_dynamic_shadows
        mesh["killzone_maximum_visible_distance"] = (
            settings.maximum_visible_distance
        )

    def _static_parts(
        self,
        occurrences: Iterable[tuple[int, NativeStaticOccurrence]],
    ) -> list[_Part]:
        axes = Matrix.Identity(3)
        return [
            _Part(
                mesh=self._static_mesh(occurrence.leaf_key),
                leaf_key=occurrence.leaf_key,
                leaf_object_id=self._resources[occurrence.leaf_key].object_id,
                source_key=occurrence.source_key,
                occurrence_index=index,
                normal_axes=axes,
            )
            for index, occurrence in occurrences
        ]

    def _parts_in_pose(self, model: NativePosedModel) -> list[_Part]:
        token = (model.model_token, model.animation_token)
        parts = self._posed_parts.get(token)
        if parts is not None:
            return parts
        if model.bone_matrices is None:
            bones = tuple(
                native_rest_matrix(bone.temporary_transform)
                for bone in model.skeleton.bones
            )
        else:
            bones = tuple(
                Matrix(tuple(values[row : row + 4] for row in range(0, 16, 4)))
                for values in model.bone_matrices
            )
        parts = []
        for leaf in model.leaves:
            mesh, _, corrections = build_skinned_mesh(
                leaf,
                bones,
                self.materials_by_token,
                self.fallback_material,
            )
            self.winding_corrections += corrections
            self._set_mesh_settings(mesh, leaf.key)
            parts.append(
                _Part(
                    mesh=mesh,
                    leaf_key=leaf.key,
                    leaf_object_id=leaf.object_id,
                    source_key=None,
                    occurrence_index=None,
                    normal_axes=None,
                )
            )
        for linked in model.linked_parts:
            place = bones[linked.bone_index] @ native_object_matrix(
                linked.local_matrix
            )
            for leaf in linked.leaves:
                mesh, corrections = build_static_mesh(
                    leaf,
                    self.materials_by_token,
                    self.fallback_material,
                    transform=place,
                )
                self.winding_corrections += corrections
                self._set_mesh_settings(mesh, leaf.key)
                parts.append(
                    _Part(
                        mesh=mesh,
                        leaf_key=leaf.key,
                        leaf_object_id=leaf.object_id,
                        source_key=None,
                        occurrence_index=None,
                        normal_axes=place.to_3x3().normalized(),
                    )
                )
        for part in parts:
            part.mesh["killzone_pose_animation_token"] = (
                f"0x{model.animation_token:08X}"
            )
            part.mesh["killzone_pose_seconds"] = model.pose_time
        parts.sort(key=lambda part: self._draw_order((part.leaf_key,)))
        self._posed_parts[token] = parts
        return parts

    # Light.

    def _corners(self, mesh: bpy.types.Mesh) -> tuple[Vector, ...]:
        corners = self._bounds.get(mesh)
        if corners is None:
            points = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
            mesh.vertices.foreach_get("co", points)
            points = points.reshape(-1, 3)
            low, high = points.min(axis=0), points.max(axis=0)
            corners = tuple(
                Vector((x, y, z))
                for x in (low[0], high[0])
                for y in (low[1], high[1])
                for z in (low[2], high[2])
            )
            self._bounds[mesh] = corners
        return corners

    def _light_among(
        self, points: Sequence[Vector]
    ) -> tuple[tuple[float, float, float], ...]:
        """The light in the middle of the upright box around the points."""

        if self._zones is None or not points:
            return _NEUTRAL_LIGHT
        middle = tuple(
            (
                min(point[axis] for point in points)
                + max(point[axis] for point in points)
            )
            / 2.0
            for axis in range(3)
        )
        return native_light_at(self._zones, middle)

    @staticmethod
    def _set_light(
        obj: bpy.types.Object,
        matrix: Matrix,
        part: _Part,
        light: tuple[tuple[float, float, float], ...],
    ) -> None:
        for name, color in zip(NATIVE_ZONE_LIGHT_PROPERTIES, light):
            obj[name] = color
        correction = (0.0, 0.0, 0.0, 1.0)
        if part.normal_axes is not None:
            axes = matrix.to_3x3().normalized() @ part.normal_axes
            correction = (*(axes @ _NORMAL_OFFSET), _NORMAL_SCALE)
        obj[NATIVE_LIGHT_NORMAL_PROPERTY] = correction

    # Objects.

    def _new(
        self,
        name: str,
        mesh: bpy.types.Mesh | None,
        collection: bpy.types.Collection,
    ) -> bpy.types.Object:
        obj = bpy.data.objects.new(name, mesh)
        collection.objects.link(obj)
        if mesh is not None:
            if len(self.objects) % 64 == 0:
                self.report(min(1.0, len(self.objects) / self._expected))
            self.objects.append(obj)
        return obj

    @staticmethod
    def _set_part_properties(obj: bpy.types.Object, part: _Part) -> None:
        obj["killzone_leaf_object_id"] = f"0x{part.leaf_object_id:08X}"
        _set_reference_key_properties(obj, "killzone_leaf", part.leaf_key)
        if part.source_key is not None:
            _set_reference_key_properties(
                obj, "killzone_source", part.source_key
            )

    def add(
        self,
        *,
        name: str,
        matrix: tuple[float, ...],
        parts: Sequence[_Part],
        collection: bpy.types.Collection,
        path: str,
        kind: str,
        properties: Callable[[bpy.types.Object], None],
        sky: str | None = None,
    ) -> bpy.types.Object:
        """Create one object of the level from its parts."""

        world = native_object_matrix(matrix)
        light = _NEUTRAL_LIGHT
        if path != "unplaced":
            corners = [
                world @ corner
                for part in parts
                if len(part.mesh.vertices)
                for corner in self._corners(part.mesh)
            ]
            light = self._light_among(corners)
            if sky is None and path != "alternate":
                self._reach = max(
                    self._reach, *(corner.length for corner in corners), 0.0
                )
        if len(parts) == 1:
            part = parts[0]
            owner = self._new(name, part.mesh, collection)
            owner["killzone_path"] = path
            owner["killzone_render_role"] = (
                f"authored-single-leaf-{kind}-occurrence"
            )
            owner.color = _object_color(path, part.leaf_object_id)
            self._set_part_properties(owner, part)
            if part.occurrence_index is not None:
                owner["killzone_render_occurrence_index"] = (
                    part.occurrence_index
                )
            self._set_light(owner, world, part, light)
        else:
            owner = self._new(name, None, collection)
            owner.empty_display_type = "PLAIN_AXES"
            owner["killzone_path"] = f"{path}-owner"
        owner.matrix_world = world
        owner["killzone_selected_leaf_count"] = len(parts)
        properties(owner)
        if sky is not None:
            owner["killzone_sky"] = sky
            if sky == "around-camera":
                self._moving_sky.append(owner)
        if len(parts) == 1:
            return owner

        for number, part in enumerate(parts):
            obj = self._new(
                f"{name} {number:02d} 0x{part.leaf_object_id:08X}",
                part.mesh,
                collection,
            )
            obj.parent = owner
            obj.matrix_parent_inverse = Matrix.Identity(4)
            obj.matrix_world = owner.matrix_world.copy()
            obj.color = _object_color(path, part.leaf_object_id)
            obj["killzone_path"] = path
            obj["killzone_occurrence_kind"] = f"{kind}-instance-leaf"
            obj["killzone_explicit_instance"] = True
            self._set_part_properties(obj, part)
            for entry in (
                "killzone_instance_section_offset",
                "killzone_instance_object_index",
            ):
                if entry in owner:
                    obj[entry] = owner[entry]
            self._set_light(obj, world, part, light)
        return owner

    def _draw_order(self, leaf_keys: Iterable[NativeObjectKey]) -> int:
        """When the game draws a mesh, from 0 to 15.

        Blender draws surfaces without depth from the farthest object to the
        nearest. Those at the same place, which most of the scenery and all of
        the sky are, come in the order in which they were linked.
        """

        settings = (
            self.level.mesh_settings.get(key) for key in leaf_keys
        )
        return min(
            (entry.sort_order for entry in settings if entry is not None),
            default=0,
        )

    def add_scenery(
        self,
        instances: Sequence[
            NativeStaticInstance | NativeCollisionMeshInstance
        ],
        occurrences_by_instance: Mapping[
            NativeObjectKey, list[tuple[int, NativeStaticOccurrence]]
        ],
        collection: bpy.types.Collection,
    ) -> list[bpy.types.Object]:
        """Plain scenery, and scenery with a collision shape of its own."""

        owners = {}
        for instance in sorted(
            instances,
            key=lambda instance: self._draw_order(
                occurrence.leaf_key
                for _, occurrence in occurrences_by_instance.get(
                    instance.key, ()
                )
            ),
        ):
            is_collision = isinstance(instance, NativeCollisionMeshInstance)
            resource = (
                None
                if instance.resource_key is None
                else self._resources[instance.resource_key]
            )
            sky = self._sky.get(instance.object_id)

            def properties(owner: bpy.types.Object) -> None:
                _set_source_properties(
                    owner,
                    instance,
                    "CollisionMeshInstance"
                    if is_collision
                    else "StaticMeshInstance",
                )
                if is_collision:
                    _set_collision_properties(owner, instance)
                if resource is None:
                    owner["killzone_resource_status"] = "null"
                    return
                owner["killzone_resource_status"] = "resolved"
                owner["killzone_resource_kind"] = resource.kind
                _set_reference_key_properties(
                    owner, "killzone_resource", resource.key
                )

            owners[instance.key] = self.add(
                name=instance.name
                or ("Collision" if is_collision else "Static")
                + f" Prop 0x{instance.object_id:08X}",
                matrix=instance.matrix,
                parts=self._static_parts(
                    occurrences_by_instance.get(instance.key, ())
                ),
                collection=collection if sky is None else self.sky_collection,
                path="collision-instance" if is_collision else "instance",
                kind="collision-mesh" if is_collision else "static",
                properties=properties,
                sky=sky,
            )
        return [owners[instance.key] for instance in instances]

    def add_placed_models(
        self,
        props_collection: bpy.types.Collection,
        states_collection: bpy.types.Collection,
        occurrences: Mapping[
            tuple[NativeObjectKey, str],
            list[tuple[int, NativeStaticOccurrence]],
        ],
    ) -> tuple[list[bpy.types.Object], list[bpy.types.Object]]:
        """Pickups, doors and the like, and their models for other states."""

        skinned = {
            instance.key: instance for instance in self.level.skinned_instances
        }
        placed_owners = []
        state_owners = []
        for placed in self.level.placed_models:
            sky = None if placed.state else self._sky.get(placed.object_id)
            if placed.state:
                collection = states_collection
            elif sky is not None:
                collection = self.sky_collection
            else:
                collection = self.collection(
                    ROLE_COLLECTIONS[placed.role], props_collection
                )
            posed = self._posed_models.get(
                (placed.model_token, placed.default_animation_token)
            )
            parts = (
                self._parts_in_pose(posed)
                if posed is not None
                else self._static_parts(
                    occurrences.get((placed.key, placed.state), ())
                )
            )
            instance = skinned.get(placed.key)

            def properties(owner: bpy.types.Object) -> None:
                _set_source_properties(owner, placed, placed.type_name)
                owner["killzone_role"] = placed.role
                owner["killzone_state"] = placed.state or "initial"
                owner["killzone_model_token"] = f"0x{placed.model_token:08X}"
                if placed.parent_token:
                    owner["killzone_parenting_status"] = (
                        "parent-transform-included"
                    )
                if posed is not None:
                    owner["killzone_geometry_status"] = (
                        "resting-pose"
                        if posed.bone_matrices is None
                        else "first-pose-of-repeating-clip"
                        if posed.repeats
                        else "last-pose-of-clip"
                    )
                    owner["killzone_skeleton_token"] = (
                        f"0x{posed.skeleton.object_id:08X}"
                    )
                    owner["killzone_default_animation_token"] = (
                        f"0x{placed.default_animation_token:08X}"
                    )
                if isinstance(instance, NativeSimpleSkinnedInstance):
                    owner["killzone_resource_type"] = instance.resource_type
                    owner["killzone_footer"] = f"0x{instance.footer:08X}"
                    owner["killzone_blend_shape_animation_token"] = (
                        f"0x{instance.blend_shape_animation_token:08X}"
                    )

            name = placed.name or f"{placed.type_name} 0x{placed.object_id:08X}"
            owner = self.add(
                name=f"{name} ({placed.state})" if placed.state else name,
                matrix=placed.matrix,
                parts=parts,
                collection=collection,
                path="alternate" if placed.state else "placed",
                kind="placed-model",
                properties=properties,
                sky=sky,
            )
            (state_owners if placed.state else placed_owners).append(owner)
        return placed_owners, state_owners

    def add_unplaced(
        self, collection: bpy.types.Collection
    ) -> list[bpy.types.Object]:
        """Models that no object of the level says a place for."""

        owners = []
        for index, occurrence in enumerate(
            self.level.render_plan.unplaced_occurrences
        ):
            part = self._static_parts(((index, occurrence),))[0]

            def properties(owner: bpy.types.Object) -> None:
                owner["killzone_occurrence_kind"] = "model-without-a-place"
                owner["killzone_explicit_instance"] = False

            owners.append(
                self.add(
                    name=f"Unplaced {index:04d} 0x{part.leaf_object_id:08X}",
                    matrix=occurrence.matrix,
                    parts=(part,),
                    collection=collection,
                    path="unplaced",
                    kind="unplaced",
                    properties=properties,
                )
            )
        return owners

    def add_grass(
        self,
        collection_parent: bpy.types.Collection,
        states_collection: bpy.types.Collection,
        models_collection: bpy.types.Collection,
    ) -> list[bpy.types.Object]:
        """Grass and bushes, which are many copies of one small model.

        Unlike the game, all copies are shown, at their first level of detail.
        """

        occurrences: dict[NativeObjectKey, list[NativeStaticOccurrence]] = {}
        for occurrence in self.level.render_plan.grass_occurrences:
            occurrences.setdefault(occurrence.instance_key, []).append(
                occurrence
            )
        models: dict[bpy.types.Mesh, bpy.types.Object] = {}
        result = []
        for grass in self.level.grass:
            name = grass.name or f"Grass 0x{grass.object_id:08X}"
            points = build_grass_points(grass, f"{name} Clumps")
            points["killzone_sort_order"] = grass.sort_order
            points["killzone_sort_mode"] = SORT_MODES[grass.sort_mode]
            points["killzone_maximum_visible_distance"] = (
                grass.maximum_visible_distance
            )
            collection = (
                self.collection("Grass", collection_parent)
                if grass.is_drawn
                else states_collection
            )
            for part in self._static_parts(
                enumerate(occurrences[grass.key])
            ):
                model = models.get(part.mesh)
                if model is None:
                    model = self._new(
                        f"Grass Model 0x{part.leaf_object_id:08X}",
                        part.mesh,
                        models_collection,
                    )
                    model["killzone_path"] = "grass-model"
                    model.color = _object_color("grass", part.leaf_object_id)
                    self._set_part_properties(model, part)
                    self._set_light(
                        model, Matrix.Identity(4), part, _NEUTRAL_LIGHT
                    )
                    models[part.mesh] = model
                obj = bpy.data.objects.new(name, points)
                collection.objects.link(obj)
                add_grass_modifier(obj, model)
                obj.color = model.color
                self._set_part_properties(obj, part)
                self._set_light(
                    obj, Matrix.Identity(4), part, _NEUTRAL_LIGHT
                )
                obj["killzone_path"] = "grass"
                obj["killzone_object_id"] = f"0x{grass.object_id:08X}"
                obj["killzone_clump_count"] = len(grass.clumps)
                obj["killzone_is_drawn"] = grass.is_drawn
                obj["killzone_wind_distance"] = grass.wind_distance
                obj["killzone_wind_angle_degrees"] = math.degrees(
                    grass.wind_angle
                )
                result.append(obj)
                if grass.is_drawn:
                    self.grass_triangle_count += len(grass.clumps) * len(
                        part.mesh.polygons
                    )
        return result

    def finish_sky(self) -> bpy.types.Object | None:
        """Put the moving part of the sky around the whole level.

        The game moves it along with the camera and draws it before the
        level, so that it can be as small as 8 metres. Here it is made larger
        instead, until all of it lies behind the scenery.
        """

        collection = self.sky_collection
        if collection is None:
            return None

        def order(obj: bpy.types.Object) -> int:
            mesh = obj.data
            return -1 if mesh is None else mesh.get("killzone_sort_order", 0)

        objects = sorted(collection.objects, key=order)
        for obj in objects:
            collection.objects.unlink(obj)
        carrier = None
        if self._moving_sky:
            carrier = self._new("Sky Around Camera", None, collection)
            carrier["killzone_path"] = SKY_PATH
        for obj in objects:
            collection.objects.link(obj)
        if carrier is None:
            return None

        nearest, farthest = math.inf, 0.0
        for owner in self._moving_sky:
            matrix = owner.matrix_world.copy()
            for obj in (owner, *owner.children):
                if obj.data is None:
                    continue
                low, high = _turn_inwards(obj.data, matrix)
                nearest = min(nearest, low)
                farthest = max(farthest, high)
            owner.parent = carrier
            owner.matrix_parent_inverse = Matrix.Identity(4)
            owner.matrix_basis = matrix
        scale = (
            max(1.0, self._reach / nearest)
            if 0.0 < nearest < math.inf
            else 1.0
        )
        carrier.empty_display_size = 1.0
        carrier.scale = (scale,) * 3
        carrier["killzone_sky_scale"] = scale
        carrier["killzone_sky_radius"] = scale * farthest
        return carrier

    def finish_sky_materials(self, scale: float) -> None:
        """Let a camera outside of the moving sky look through it."""

        for owner in self._moving_sky:
            for obj in (owner, *owner.children):
                if obj.data is not None:
                    for material in obj.data.materials:
                        material.use_backface_culling = True
                        set_native_fog_distance_factor(material, 1.0 / scale)


def _turn_inwards(
    mesh: bpy.types.Mesh, matrix: Matrix
) -> tuple[float, float]:
    """Make all faces look at the middle of the coordinates.

    Returns how far the nearest and the farthest point are from it.
    """

    distances = [
        (matrix @ vertex.co).length for vertex in mesh.vertices
    ]
    axes = matrix.to_3x3().inverted().transposed()
    for polygon in mesh.polygons:
        center = matrix @ polygon.center
        distances.append(center.length)
        if (axes @ polygon.normal).dot(center) > 0.0:
            polygon.flip()
    mesh.update()
    return min(distances, default=math.inf), max(distances, default=0.0)


def exclude_collections(
    context: bpy.types.Context,
    collections: Iterable[bpy.types.Collection],
) -> None:
    """Turn collections off in the current view layer."""

    names = {collection.name for collection in collections}

    def visit(layer: bpy.types.LayerCollection) -> None:
        for child in layer.children:
            if child.name in names:
                child.exclude = True
            else:
                visit(child)

    visit(context.view_layer.layer_collection)
    # Otherwise the view layer still lists their objects for a while.
    context.view_layer.update()


def _light_matrix(matrix: tuple[float, ...]) -> Matrix:
    # A light of the game shines along its own +Y, one of Blender along -Z.
    return native_object_matrix(matrix) @ Matrix.Rotation(
        math.radians(90.0), 4, "X"
    )


def add_native_zones(
    level: NativeLevel,
    root_collection: bpy.types.Collection,
    collection: bpy.types.Collection,
) -> dict[str, int]:
    """Show the lights, light areas and fog areas, with their settings.

    The materials do not need any of it: they show the light that
    ``NativeLevelObjects`` stored on each object.
    """

    zones = level.zones
    store_native_render_zones(root_collection, zones.render_zones)
    counts = {}

    def new_collection(name: str, count: int) -> bpy.types.Collection | None:
        counts[name] = count
        if not count:
            return None
        child = bpy.data.collections.new(name)
        collection.children.link(child)
        return child

    lights = new_collection("Lights", len(zones.lights))
    light_names = []
    for light in zones.lights:
        is_sun = light.kind == "directional"
        data = bpy.data.lights.new(
            light.name or f"Light 0x{light.object_id:08X}",
            "SUN" if is_sun else "POINT",
        )
        color = light.diffuse if is_sun else light.ambient
        data.color = tuple((channel / 255.0) ** 2.2 for channel in color[:3])
        data.energy = light.intensity
        obj = bpy.data.objects.new(data.name, data)
        lights.objects.link(obj)
        obj.matrix_world = _light_matrix(light.matrix)
        light_names.append(obj.name)
        obj["killzone_path"] = "light"
        obj["killzone_object_id"] = f"0x{light.object_id:08X}"
        obj["killzone_light_kind"] = light.kind
        obj["killzone_light_diffuse_rgba8"] = list(light.diffuse)
        obj["killzone_light_ambient_rgba8"] = list(light.ambient)
        obj["killzone_light_intensity"] = light.intensity
        obj["killzone_light_falloff"] = light.falloff

    areas = new_collection("Light Areas", len(zones.light_zones))
    for area in zones.light_zones:
        name = area.name or f"Light Area 0x{area.object_id:08X}"
        for box in area.boxes:
            obj = bpy.data.objects.new(name, None)
            areas.objects.link(obj)
            obj.empty_display_type = "CUBE"
            matrix = Matrix(
                [
                    [value * extent for value in axis]
                    for axis, extent in zip(box.axes, box.half_extents)
                ]
            ).transposed().to_4x4()
            matrix.translation = box.center
            obj.matrix_world = matrix
            obj["killzone_path"] = "light-area"
            obj["killzone_object_id"] = f"0x{area.object_id:08X}"
            obj["killzone_priority"] = area.priority
            obj["killzone_fade_distance"] = area.fade_distance
            obj["killzone_lights"] = ", ".join(
                light_names[number] for number in area.lights
            )

    fogs = new_collection("Fog Areas", len(zones.render_zones))
    for area in zones.render_zones:
        name = area.name or f"Fog Area 0x{area.object_id:08X}"
        count = len(area.outline)
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(
            [
                (x, y, z)
                for z in (0.0, area.height)
                for x, y in area.outline
            ],
            [],
            [
                tuple(range(count))[::-1],
                tuple(range(count, count * 2)),
                *(
                    (
                        index,
                        (index + 1) % count,
                        (index + 1) % count + count,
                        index + count,
                    )
                    for index in range(count)
                ),
            ],
        )
        obj = bpy.data.objects.new(name, mesh)
        fogs.objects.link(obj)
        obj.display_type = "WIRE"
        obj.hide_render = True
        obj.matrix_world = native_object_matrix(area.matrix)
        obj["killzone_path"] = "fog-area"
        obj["killzone_object_id"] = f"0x{area.object_id:08X}"
        obj["killzone_priority"] = area.priority
        obj["killzone_fade_distance"] = area.fade_distance
        obj["killzone_far_plane"] = area.far_plane
        obj["killzone_fog_enabled"] = area.fog_enabled
        obj["killzone_fog_start"] = area.fog_start
        obj["killzone_fog_end"] = area.fog_end
        obj["killzone_fog_start_density"] = area.fog_start_density
        obj["killzone_fog_end_density"] = area.fog_end_density
        obj["killzone_fog_color_rgba8"] = list(area.fog_color)
        obj["killzone_filter_name"] = area.filter_name
    return counts
