# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
import hashlib
import math
from pathlib import Path
import struct
from typing import TYPE_CHECKING

from .archive_source import KillzoneArchiveSource
from .core_format import CoreHeader
from .errors import CoreFormatError
from .native_core_files import read_native_core_files
from .native_core_sections import (
    NativeCoreObject,
    NativeCoreSection,
    NativeObjectKey,
    parse_native_core_sections,
    validate_native_corestream,
)
from .native_grass import NativeGrass, parse_native_grass
from .native_mesh_settings import (
    NativeMeshSettings,
    parse_native_mesh_settings,
)
from .native_placement import NativePlacedModel, parse_native_placed_models
from .native_static_geometry import (
    NativeRegularStaticResource,
    parse_regular_static_resource,
)
from .native_level_material import (
    NativeAnimatedTexture,
    NativeLevelMaterialPlan,
    NativeLevelTexture,
    NativeMaterial,
    parse_selected_material_set,
)
from .native_zones import NativeZones, parse_native_zones

if TYPE_CHECKING:
    from .native_posed_model import NativePosedModel

_U32 = struct.Struct("<I")

_STATIC_RESOURCE_TYPES = {
    "RegularStaticMeshResource",
    "MultiStaticMeshResource",
    "LodStaticMeshResource",
}
_SKINNED_RESOURCE_TYPES = {
    "LinkedStaticMeshResource",
    "RegularSkinnedMeshResource",
    "MultiSkinnedMeshResource",
    "LodSkinnedMeshResource",
    "SkinnedBlendShapeResource",
}
_COLLISION_RESOURCE_TYPES = {
    "CollisionResourceBox",
    "CollisionResourcePolySoup",
    "CollisionMultiResource",
}

_IDENTITY_MATRIX = (
    1.0,
    0.0,
    0.0,
    0.0,
    0.0,
    1.0,
    0.0,
    0.0,
    0.0,
    0.0,
    1.0,
    0.0,
    0.0,
    0.0,
    0.0,
    1.0,
)


@dataclass(frozen=True, slots=True)
class NativeStaticResourceNode:
    key: NativeObjectKey
    object_id: int
    kind: str
    child_keys: tuple[NativeObjectKey, ...]
    child_tokens: tuple[int, ...]
    lod_thresholds: tuple[float, ...]
    regular: NativeRegularStaticResource | None


@dataclass(frozen=True, slots=True)
class NativeStaticInstance:
    key: NativeObjectKey
    object_id: int
    name: str
    name_index: int
    name_is_identifier: bool
    parent_token: int
    resource_token: int
    resource_key: NativeObjectKey | None
    matrix: tuple[float, ...]
    footer: int
    raw_blob: bytes


@dataclass(frozen=True, slots=True)
class NativeCollisionMeshInstance:
    key: NativeObjectKey
    object_id: int
    name: str
    name_index: int
    name_is_identifier: bool
    collision_group: int
    parent_token: int
    collision_enabled: bool
    collision_resource_token: int
    collision_resource_key: NativeObjectKey
    collision_resource_type: str
    resource_token: int
    resource_key: NativeObjectKey
    matrix: tuple[float, ...]
    footer: int
    raw_blob: bytes


@dataclass(frozen=True, slots=True)
class _SerializedCollisionMeshInstance:
    key: NativeObjectKey
    object_id: int
    name: str
    name_index: int
    name_is_identifier: bool
    collision_group: int
    parent_token: int
    collision_enabled: bool
    collision_resource_token: int
    resource_token: int
    matrix: tuple[float, ...]
    footer: int
    raw_blob: bytes


@dataclass(frozen=True, slots=True)
class NativeSimpleSkinnedInstance:
    key: NativeObjectKey
    object_id: int
    name: str
    name_index: int
    name_is_identifier: bool
    parent_token: int
    parent_key: NativeObjectKey | None
    resource_token: int
    resource_key: NativeObjectKey
    resource_type: str
    default_animation_token: int
    default_animation_key: NativeObjectKey
    blend_shape_animation_token: int
    matrix: tuple[float, ...]
    footer: int
    raw_blob: bytes


@dataclass(frozen=True, slots=True)
class _SerializedSimpleSkinnedInstance:
    key: NativeObjectKey
    object_id: int
    name: str
    name_index: int
    name_is_identifier: bool
    parent_token: int
    resource_token: int
    default_animation_token: int
    blend_shape_animation_token: int
    matrix: tuple[float, ...]
    footer: int
    raw_blob: bytes


@dataclass(frozen=True, slots=True)
class NativeStaticOccurrence:
    leaf_key: NativeObjectKey
    source_key: NativeObjectKey
    instance_key: NativeObjectKey | None
    matrix: tuple[float, ...]
    path: str
    # Which state of a placed object this shows; empty for its first one.
    state: str = ""


@dataclass(frozen=True, slots=True)
class NativeStaticRenderPlan:
    """What to draw, and where.

    ``direct_*`` is a standalone model, shown by itself. In a level, every
    model belongs to an object that says where it goes: ``instance_*`` has all
    of those. ``alternate_occurrences`` are models of other states, such as a
    destroyed crate, and ``unplaced_occurrences`` are models that no object of
    the level places. Neither is visible when the level starts, so the totals
    leave them out. So do the ``grass_occurrences``, one for each mesh of the
    model of a grass object, without the places of its clumps.
    """

    roots: tuple[NativeObjectKey, ...]
    direct_roots: tuple[NativeObjectKey, ...]
    direct_occurrences: tuple[NativeStaticOccurrence, ...]
    instance_occurrences: tuple[NativeStaticOccurrence, ...]
    direct_packet_count: int
    direct_triangle_count: int
    instance_packet_count: int
    instance_triangle_count: int
    alternate_occurrences: tuple[NativeStaticOccurrence, ...] = ()
    unplaced_roots: tuple[NativeObjectKey, ...] = ()
    unplaced_occurrences: tuple[NativeStaticOccurrence, ...] = ()
    grass_occurrences: tuple[NativeStaticOccurrence, ...] = ()


@dataclass(frozen=True, slots=True)
class NativeLevel:
    header: CoreHeader
    sections: tuple[NativeCoreSection, ...]
    resources: tuple[NativeStaticResourceNode, ...]
    instances: tuple[NativeStaticInstance, ...]
    collision_instances: tuple[NativeCollisionMeshInstance, ...]
    skinned_instances: tuple[NativeSimpleSkinnedInstance, ...]
    render_plan: NativeStaticRenderPlan
    textures: tuple[NativeLevelTexture, ...]
    logical_textures: tuple[NativeLevelTexture, ...]
    animated_textures: tuple[NativeAnimatedTexture, ...]
    materials: tuple[NativeMaterial, ...]
    material_plan: NativeLevelMaterialPlan
    packet_shapes: tuple[tuple[tuple[int, ...], int], ...]
    physical_packet_count: int
    physical_triangle_count: int
    source_core_sha256: str
    source_corestream_sha256: str
    # Everything with a place that is not plain scenery.
    placed_models: tuple[NativePlacedModel, ...] = ()
    # The skinned ones among them, by model and default clip.
    posed_models: tuple[NativePosedModel, ...] = ()
    # Fields of grass and bushes, each with one model.
    grass: tuple[NativeGrass, ...] = ()
    # Lights, light and fog areas, and the sky.
    zones: NativeZones = NativeZones()
    mesh_settings: Mapping[NativeObjectKey, NativeMeshSettings] = field(
        default_factory=dict
    )


@dataclass(frozen=True, slots=True)
class NativeLevelAsset:
    path: str
    corestream_path: str
    core_size: int
    corestream_size: int


def _require_range(data: bytes, offset: int, size: int, label: str) -> None:
    if offset < 0 or size < 0 or offset > len(data) or size > len(data) - offset:
        raise CoreFormatError(f"{label} is truncated")


def parse_native_level_sections(
    core_data: bytes,
    corestream_size: int,
) -> tuple[CoreHeader, tuple[NativeCoreSection, ...]]:
    header, sections = parse_native_core_sections(
        core_data, corestream_size
    )
    missing = sorted(
        type_name
        for type_name in (
            "RegularStaticMeshResource",
            "StaticMeshInstance",
        )
        if not any(section.type_name == type_name for section in sections)
    )
    if missing:
        raise CoreFormatError(
            "Native level is missing required section types: "
            + ", ".join(missing)
        )
    return header, sections


def collapse_equivalent_mesh_resources(
    objects: Iterable[NativeCoreObject],
    read_stream: Callable[[int, int], bytes],
) -> tuple[NativeCoreObject, ...]:
    """Keep the first copy of each byte-identical repeated mesh resource.

    ``allweapons.default.core`` repeats shared ammo and shell meshes once per
    weapon under one token. A copy is dropped only when its type, token,
    serialized blob, and owned CoreStream bytes all match, so conflicting
    definitions stay visible and still fail token resolution. Other object
    types pass through untouched.
    ``read_stream`` receives an absolute CoreStream offset and size.
    """

    kept: list[NativeCoreObject] = []
    by_identity: dict[tuple[str, int], list[NativeCoreObject]] = {}
    for obj in objects:
        if not obj.type_name.endswith("MeshResource"):
            kept.append(obj)
            continue
        candidates = by_identity.setdefault(
            (obj.type_name, obj.object_id), []
        )
        if any(
            obj.blob == other.blob
            and obj.stream_size == other.stream_size
            and read_stream(obj.stream_offset, obj.stream_size)
            == read_stream(other.stream_offset, other.stream_size)
            for other in candidates
        ):
            continue
        candidates.append(obj)
        kept.append(obj)
    return tuple(kept)


def _resolve_resource_token(
    token: int,
    nodes: tuple[NativeStaticResourceNode, ...],
) -> NativeStaticResourceNode:
    matches = tuple(node for node in nodes if node.object_id == token)
    if len(matches) != 1:
        raise CoreFormatError(
            f"Static resource token 0x{token:08X} resolves to "
            f"{len(matches)} graph nodes"
        )
    return matches[0]


def parse_native_static_resources(
    objects: tuple[NativeCoreObject, ...],
    corestream_data: bytes | None = None,
    *,
    decode_keys: set[NativeObjectKey] | None = None,
) -> tuple[NativeStaticResourceNode, ...]:
    resource_objects = tuple(
        obj for obj in objects if obj.type_name in _STATIC_RESOURCE_TYPES
    )
    preliminary: list[NativeStaticResourceNode] = []
    for obj in resource_objects:
        if obj.type_name == "RegularStaticMeshResource":
            regular = (
                parse_regular_static_resource(
                    obj.blob,
                    corestream_data,
                    object_id=obj.object_id,
                    stream_offset=obj.stream_offset,
                    stream_size=obj.stream_size,
                )
                if corestream_data is not None
                and (decode_keys is None or obj.key in decode_keys)
                else None
            )
            preliminary.append(
                NativeStaticResourceNode(
                    key=obj.key,
                    object_id=obj.object_id,
                    kind="regular",
                    child_keys=(),
                    child_tokens=(),
                    lod_thresholds=(),
                    regular=regular,
                )
            )
        elif obj.type_name == "MultiStaticMeshResource":
            preliminary.append(
                NativeStaticResourceNode(
                    key=obj.key,
                    object_id=obj.object_id,
                    kind="multi",
                    child_keys=(),
                    child_tokens=_parse_multi_tokens(obj.blob),
                    lod_thresholds=(),
                    regular=None,
                )
            )
        elif obj.type_name == "LodStaticMeshResource":
            child_tokens, thresholds = _parse_lod(obj.blob)
            preliminary.append(
                NativeStaticResourceNode(
                    key=obj.key,
                    object_id=obj.object_id,
                    kind="lod",
                    child_keys=(),
                    child_tokens=child_tokens,
                    lod_thresholds=thresholds,
                    regular=None,
                )
            )

    preliminary_tuple = tuple(preliminary)
    return tuple(
        NativeStaticResourceNode(
            key=node.key,
            object_id=node.object_id,
            kind=node.kind,
            child_keys=tuple(
                _resolve_resource_token(token, preliminary_tuple).key
                for token in node.child_tokens
            ),
            child_tokens=node.child_tokens,
            lod_thresholds=node.lod_thresholds,
            regular=node.regular,
        )
        for node in preliminary_tuple
    )


def _parse_multi_tokens(blob: bytes) -> tuple[int, ...]:
    _require_range(blob, 0, 0x28, "Multi-static resource")
    count = _U32.unpack_from(blob, 0)[0]
    if count == 0:
        raise CoreFormatError("Multi-static resource has no parts")
    required = 0x28 + count * 4
    _require_range(blob, 0, required, "Multi-static part array")
    if any(blob[required:]):
        raise CoreFormatError("Multi-static resource has a non-zero tail")
    return struct.unpack_from(f"<{count}I", blob, 0x28)


def _parse_lod(
    blob: bytes,
) -> tuple[tuple[int, ...], tuple[float, ...]]:
    _require_range(blob, 0, 0x2C, "LOD-static resource")
    mesh_count, threshold_count = struct.unpack_from("<2I", blob, 0)
    if mesh_count == 0 or mesh_count != threshold_count:
        raise CoreFormatError("LOD-static resource has invalid array counts")
    mesh_end = 0x2C + mesh_count * 4
    required = mesh_end + threshold_count * 4
    _require_range(blob, 0, required, "LOD-static arrays")
    if any(blob[required:]):
        raise CoreFormatError("LOD-static resource has a non-zero tail")
    child_tokens = struct.unpack_from(f"<{mesh_count}I", blob, 0x2C)
    thresholds = struct.unpack_from(f"<{threshold_count}f", blob, mesh_end)
    if thresholds[0] != 0.0:
        raise CoreFormatError("LOD-static baseline threshold is not zero")
    if any(
        not math.isfinite(value) or value <= 0.0
        for value in thresholds[1:]
    ):
        raise CoreFormatError("LOD-static threshold is invalid")
    if any(
        thresholds[index] > thresholds[index + 1]
        for index in range(len(thresholds) - 1)
    ):
        raise CoreFormatError("LOD-static thresholds are not monotonic")
    return child_tokens, thresholds


def _parse_affine_matrix(
    blob: bytes,
    *,
    offset: int,
    type_name: str,
) -> tuple[float, ...]:
    matrix = struct.unpack_from("<16f", blob, offset)
    if not all(math.isfinite(value) for value in matrix):
        raise CoreFormatError(f"{type_name} matrix is not finite")
    if (
        matrix[3] != 0.0
        or matrix[7] != 0.0
        or matrix[11] != 0.0
        or matrix[15] != 1.0
    ):
        raise CoreFormatError(f"{type_name} matrix is not row-vector affine")
    return matrix


def _parse_static_instance(
    obj: NativeCoreObject,
    header: CoreHeader,
) -> NativeStaticInstance:
    blob = obj.blob
    if len(blob) != 0x60:
        raise CoreFormatError(
            f"StaticMeshInstance blob size is 0x{len(blob):X}, expected 0x60"
        )
    name_flag, name_index, parent = struct.unpack_from("<3I", blob, 0)
    if name_flag not in (0, 1):
        raise CoreFormatError("StaticMeshInstance name flag is not boolean")
    if name_index >= len(header.strings):
        raise CoreFormatError("StaticMeshInstance name index is invalid")
    if parent != 0:
        raise CoreFormatError("StaticMeshInstance parent token is not null")
    matrix = _parse_affine_matrix(
        blob,
        offset=0x0C,
        type_name="StaticMeshInstance",
    )
    resource_token = _U32.unpack_from(blob, 0x4C)[0]
    footer = _U32.unpack_from(blob, 0x50)[0]
    if any(blob[0x54:0x60]):
        raise CoreFormatError("StaticMeshInstance trailer is non-zero")
    name = header.strings[name_index].utf8
    if name is None:
        raise CoreFormatError("StaticMeshInstance name is not UTF-8")
    return NativeStaticInstance(
        key=obj.key,
        object_id=obj.object_id,
        name=name,
        name_index=name_index,
        name_is_identifier=bool(name_flag),
        parent_token=parent,
        resource_token=resource_token,
        resource_key=None,
        matrix=matrix,
        footer=footer,
        raw_blob=blob,
    )


def _parse_collision_mesh_instance(
    obj: NativeCoreObject,
    header: CoreHeader,
) -> _SerializedCollisionMeshInstance:
    blob = obj.blob
    if len(blob) != 0x70:
        raise CoreFormatError(
            f"CollisionMeshInstance blob size is 0x{len(blob):X}, "
            "expected 0x70"
        )
    (
        name_index,
        collision_group,
        parent_token,
        collision_resource_token,
    ) = struct.unpack_from("<4I", blob, 0)
    collision_enabled = blob[0x10]
    name_flag = blob[0x11]
    if name_index >= len(header.strings):
        raise CoreFormatError("CollisionMeshInstance name index is invalid")
    if collision_enabled not in (0, 1):
        raise CoreFormatError(
            "CollisionMeshInstance enabled flag is not boolean"
        )
    if name_flag not in (0, 1):
        raise CoreFormatError(
            "CollisionMeshInstance name flag is not boolean"
        )
    if any(blob[0x12:0x14]):
        raise CoreFormatError(
            "CollisionMeshInstance flag padding is non-zero"
        )
    if parent_token != 0:
        raise CoreFormatError(
            "CollisionMeshInstance parent token is not null"
        )
    if collision_resource_token == 0:
        raise CoreFormatError(
            "CollisionMeshInstance collision resource token is null"
        )
    matrix = _parse_affine_matrix(
        blob,
        offset=0x14,
        type_name="CollisionMeshInstance",
    )
    resource_token, zero_a, zero_b, footer = struct.unpack_from(
        "<4I", blob, 0x54
    )
    if resource_token == 0:
        raise CoreFormatError(
            "CollisionMeshInstance mesh resource token is null"
        )
    if zero_a != 0 or zero_b != 0 or any(blob[0x64:0x70]):
        raise CoreFormatError(
            "CollisionMeshInstance trailer is non-zero"
        )
    name = header.strings[name_index].utf8
    if name is None:
        raise CoreFormatError(
            "CollisionMeshInstance name is not UTF-8"
        )
    return _SerializedCollisionMeshInstance(
        key=obj.key,
        object_id=obj.object_id,
        name=name,
        name_index=name_index,
        name_is_identifier=bool(name_flag),
        collision_group=collision_group,
        parent_token=parent_token,
        collision_enabled=bool(collision_enabled),
        collision_resource_token=collision_resource_token,
        resource_token=resource_token,
        matrix=matrix,
        footer=footer,
        raw_blob=blob,
    )


def _parse_simple_skinned_instance(
    obj: NativeCoreObject,
    header: CoreHeader,
) -> _SerializedSimpleSkinnedInstance:
    blob = obj.blob
    if len(blob) != 0x70:
        raise CoreFormatError(
            "SimpleAnimatingSkinnedMeshInstance blob size is "
            f"0x{len(blob):X}, expected 0x70"
        )
    name_index, name_flag, parent_token = struct.unpack_from("<3I", blob, 0)
    if name_index >= len(header.strings):
        raise CoreFormatError(
            "SimpleAnimatingSkinnedMeshInstance name index is invalid"
        )
    if name_flag not in (0, 1):
        raise CoreFormatError(
            "SimpleAnimatingSkinnedMeshInstance name flag is not boolean"
        )
    matrix = _parse_affine_matrix(
        blob,
        offset=0x0C,
        type_name="SimpleAnimatingSkinnedMeshInstance",
    )
    (
        resource_token,
        default_animation_token,
        blend_shape_animation_token,
        zero_a,
        zero_b,
        footer,
    ) = struct.unpack_from("<6I", blob, 0x4C)
    if blend_shape_animation_token != 0:
        raise CoreFormatError(
            "SimpleAnimatingSkinnedMeshInstance blend-shape animation "
            "token is not null"
        )
    if zero_a != 0 or zero_b != 0 or any(blob[0x64:0x70]):
        raise CoreFormatError(
            "SimpleAnimatingSkinnedMeshInstance trailer is non-zero"
        )
    name = header.strings[name_index].utf8
    if name is None:
        raise CoreFormatError(
            "SimpleAnimatingSkinnedMeshInstance name is not UTF-8"
        )
    return _SerializedSimpleSkinnedInstance(
        key=obj.key,
        object_id=obj.object_id,
        name=name,
        name_index=name_index,
        name_is_identifier=bool(name_flag),
        parent_token=parent_token,
        resource_token=resource_token,
        default_animation_token=default_animation_token,
        blend_shape_animation_token=blend_shape_animation_token,
        matrix=matrix,
        footer=footer,
        raw_blob=blob,
    )


def _resolve_core_object_token(
    token: int,
    objects: tuple[NativeCoreObject, ...],
    expected_types: set[str],
    label: str,
) -> NativeCoreObject:
    matches = tuple(
        obj
        for obj in objects
        if obj.object_id == token and obj.type_name in expected_types
    )
    if len(matches) != 1:
        expected = ", ".join(sorted(expected_types))
        raise CoreFormatError(
            f"{label} token 0x{token:08X} resolves to {len(matches)} "
            f"objects of expected type {expected}"
        )
    return matches[0]


def parse_native_collision_mesh_instances(
    header: CoreHeader,
    objects: tuple[NativeCoreObject, ...],
    resources: tuple[NativeStaticResourceNode, ...],
) -> tuple[NativeCollisionMeshInstance, ...]:
    parsed = tuple(
        _parse_collision_mesh_instance(obj, header)
        for obj in objects
        if obj.type_name == "CollisionMeshInstance"
    )
    instances: list[NativeCollisionMeshInstance] = []
    for instance in parsed:
        collision_resource = _resolve_core_object_token(
            instance.collision_resource_token,
            objects,
            _COLLISION_RESOURCE_TYPES,
            "CollisionMeshInstance collision resource",
        )
        mesh_resource = _resolve_resource_token(
            instance.resource_token,
            resources,
        )
        instances.append(
            NativeCollisionMeshInstance(
                key=instance.key,
                object_id=instance.object_id,
                name=instance.name,
                name_index=instance.name_index,
                name_is_identifier=instance.name_is_identifier,
                collision_group=instance.collision_group,
                parent_token=instance.parent_token,
                collision_enabled=instance.collision_enabled,
                collision_resource_token=(
                    instance.collision_resource_token
                ),
                collision_resource_key=collision_resource.key,
                collision_resource_type=collision_resource.type_name,
                resource_token=instance.resource_token,
                resource_key=mesh_resource.key,
                matrix=instance.matrix,
                footer=instance.footer,
                raw_blob=instance.raw_blob,
            )
        )
    return tuple(instances)


def parse_native_level_instances(
    header: CoreHeader,
    objects: tuple[NativeCoreObject, ...],
    resources: tuple[NativeStaticResourceNode, ...],
) -> tuple[
    tuple[NativeStaticInstance, ...],
    tuple[NativeSimpleSkinnedInstance, ...],
]:
    parsed_static = tuple(
        _parse_static_instance(obj, header)
        for obj in objects
        if obj.type_name == "StaticMeshInstance"
    )
    static_instances = tuple(
        NativeStaticInstance(
            key=instance.key,
            object_id=instance.object_id,
            name=instance.name,
            name_index=instance.name_index,
            name_is_identifier=instance.name_is_identifier,
            parent_token=instance.parent_token,
            resource_token=instance.resource_token,
            resource_key=(
                None
                if instance.resource_token == 0
                else _resolve_resource_token(
                    instance.resource_token, resources
                ).key
            ),
            matrix=instance.matrix,
            footer=instance.footer,
            raw_blob=instance.raw_blob,
        )
        for instance in parsed_static
    )

    parsed_skinned = tuple(
        _parse_simple_skinned_instance(obj, header)
        for obj in objects
        if obj.type_name == "SimpleAnimatingSkinnedMeshInstance"
    )
    skinned_instances: list[NativeSimpleSkinnedInstance] = []
    for instance in parsed_skinned:
        resource = _resolve_core_object_token(
            instance.resource_token,
            objects,
            _SKINNED_RESOURCE_TYPES,
            "SimpleAnimatingSkinnedMeshInstance resource",
        )
        animation = _resolve_core_object_token(
            instance.default_animation_token,
            objects,
            {"SkeletonAnimationResource"},
            "SimpleAnimatingSkinnedMeshInstance default animation",
        )
        parent = (
            None
            if instance.parent_token == 0
            else _resolve_core_object_token(
                instance.parent_token,
                objects,
                {"ProximitySensorInstance"},
                "SimpleAnimatingSkinnedMeshInstance parent",
            )
        )
        skinned_instances.append(
            NativeSimpleSkinnedInstance(
                key=instance.key,
                object_id=instance.object_id,
                name=instance.name,
                name_index=instance.name_index,
                name_is_identifier=instance.name_is_identifier,
                parent_token=instance.parent_token,
                parent_key=None if parent is None else parent.key,
                resource_token=instance.resource_token,
                resource_key=resource.key,
                resource_type=resource.type_name,
                default_animation_token=instance.default_animation_token,
                default_animation_key=animation.key,
                blend_shape_animation_token=(
                    instance.blend_shape_animation_token
                ),
                matrix=instance.matrix,
                footer=instance.footer,
                raw_blob=instance.raw_blob,
            )
        )
    return static_instances, tuple(skinned_instances)


def _expand_resource(
    key: NativeObjectKey,
    nodes_by_key: dict[NativeObjectKey, NativeStaticResourceNode],
    memo: dict[NativeObjectKey, tuple[NativeObjectKey, ...]],
    stack: set[NativeObjectKey],
) -> tuple[NativeObjectKey, ...]:
    cached = memo.get(key)
    if cached is not None:
        return cached
    if key in stack:
        raise CoreFormatError("Static resource graph contains a cycle")
    node = nodes_by_key.get(key)
    if node is None:
        raise CoreFormatError("Static resource graph references a missing node")
    stack.add(key)
    try:
        if node.kind == "regular":
            leaves = (key,)
        elif node.kind == "multi":
            leaves = tuple(
                leaf
                for child in node.child_keys
                for leaf in _expand_resource(
                    child, nodes_by_key, memo, stack
                )
            )
        elif node.kind == "lod":
            if not node.child_keys:
                raise CoreFormatError("LOD-static resource has no children")
            leaves = _expand_resource(
                node.child_keys[0], nodes_by_key, memo, stack
            )
        else:
            raise CoreFormatError(
                f"Unsupported static resource node kind {node.kind!r}"
            )
    finally:
        stack.remove(key)
    memo[key] = leaves
    return leaves


def native_static_resource_roots(
    resources: tuple[NativeStaticResourceNode, ...],
) -> tuple[NativeObjectKey, ...]:
    incoming = {node.key: 0 for node in resources}
    if len(incoming) != len(resources):
        raise CoreFormatError("Static resource graph has duplicate keys")
    for node in resources:
        for child_key in node.child_keys:
            if child_key not in incoming:
                raise CoreFormatError(
                    "Static resource wrapper references a missing child"
                )
            incoming[child_key] += 1
    return tuple(sorted(key for key, count in incoming.items() if count == 0))


def expand_native_static_resource(
    root_key: NativeObjectKey,
    resources: tuple[NativeStaticResourceNode, ...],
) -> tuple[NativeObjectKey, ...]:
    nodes_by_key = {node.key: node for node in resources}
    if len(nodes_by_key) != len(resources):
        raise CoreFormatError("Static resource graph has duplicate keys")
    if root_key not in native_static_resource_roots(resources):
        raise CoreFormatError("Selected static resource is not a graph root")
    return _expand_resource(root_key, nodes_by_key, {}, set())


def expand_native_static_token(
    token: int,
    resources: tuple[NativeStaticResourceNode, ...],
) -> tuple[NativeObjectKey, ...]:
    """Expand the default-LOD leaves of a referenced static resource."""

    return _expand_resource(
        _resolve_resource_token(token, resources).key,
        {node.key: node for node in resources},
        {},
        set(),
    )


def build_static_render_plan(
    resources: tuple[NativeStaticResourceNode, ...],
    instances: tuple[NativeStaticInstance, ...],
    collision_instances: tuple[NativeCollisionMeshInstance, ...] = (),
    placed_models: tuple[NativePlacedModel, ...] = (),
    grass: tuple[NativeGrass, ...] = (),
) -> NativeStaticRenderPlan:
    """Expand everything that a level places into static meshes.

    Skinned models in ``placed_models`` are skipped.
    """

    nodes_by_key = {node.key: node for node in resources}
    if len(nodes_by_key) != len(resources):
        raise CoreFormatError("Static resource graph has duplicate keys")

    roots = native_static_resource_roots(resources)

    memo: dict[NativeObjectKey, tuple[NativeObjectKey, ...]] = {}
    instance_occurrences: list[NativeStaticOccurrence] = []
    instance_target_keys: set[NativeObjectKey] = set()
    for instance in instances:
        if instance.resource_key is None:
            continue
        instance_target_keys.add(instance.resource_key)
        for leaf_key in _expand_resource(
            instance.resource_key, nodes_by_key, memo, set()
        ):
            instance_occurrences.append(
                NativeStaticOccurrence(
                    leaf_key=leaf_key,
                    source_key=instance.resource_key,
                    instance_key=instance.key,
                    matrix=instance.matrix,
                    path="instance",
                )
            )
    for instance in collision_instances:
        instance_target_keys.add(instance.resource_key)
        for leaf_key in _expand_resource(
            instance.resource_key, nodes_by_key, memo, set()
        ):
            instance_occurrences.append(
                NativeStaticOccurrence(
                    leaf_key=leaf_key,
                    source_key=instance.resource_key,
                    instance_key=instance.key,
                    matrix=instance.matrix,
                    path="collision-instance",
                )
            )

    alternate_occurrences: list[NativeStaticOccurrence] = []
    tokens = {node.object_id for node in resources}
    for placed in placed_models:
        if placed.model_token not in tokens:
            continue
        source_key = _resolve_resource_token(placed.model_token, resources).key
        instance_target_keys.add(source_key)
        (alternate_occurrences if placed.state else instance_occurrences).extend(
            NativeStaticOccurrence(
                leaf_key=leaf_key,
                source_key=source_key,
                instance_key=placed.key,
                matrix=placed.matrix,
                path="alternate" if placed.state else "placed",
                state=placed.state,
            )
            for leaf_key in _expand_resource(
                source_key, nodes_by_key, memo, set()
            )
        )

    grass_occurrences: list[NativeStaticOccurrence] = []
    for item in grass:
        source_key = _resolve_resource_token(item.model_token, resources).key
        instance_target_keys.add(source_key)
        grass_occurrences.extend(
            NativeStaticOccurrence(
                leaf_key=leaf_key,
                source_key=source_key,
                instance_key=item.key,
                matrix=_IDENTITY_MATRIX,
                path="grass",
            )
            for leaf_key in _expand_resource(
                source_key, nodes_by_key, memo, set()
            )
        )

    unplaced_roots = tuple(
        key for key in roots if key not in instance_target_keys
    )
    unplaced_occurrences = tuple(
        NativeStaticOccurrence(
            leaf_key=leaf_key,
            source_key=root_key,
            instance_key=None,
            matrix=_IDENTITY_MATRIX,
            path="unplaced",
        )
        for root_key in unplaced_roots
        for leaf_key in _expand_resource(root_key, nodes_by_key, memo, set())
    )

    def totals(
        occurrences: tuple[NativeStaticOccurrence, ...],
    ) -> tuple[int, int]:
        packet_count = 0
        triangle_count = 0
        for occurrence in occurrences:
            node = nodes_by_key[occurrence.leaf_key]
            if node.regular is None:
                raise CoreFormatError(
                    "Static render plan leaf is not a regular resource"
                )
            packet_count += len(node.regular.packets)
            triangle_count += node.regular.triangle_count
        return packet_count, triangle_count

    instance_tuple = tuple(instance_occurrences)
    instance_packets, instance_triangles = totals(instance_tuple)
    return NativeStaticRenderPlan(
        roots=roots,
        direct_roots=(),
        direct_occurrences=(),
        instance_occurrences=instance_tuple,
        direct_packet_count=0,
        direct_triangle_count=0,
        instance_packet_count=instance_packets,
        instance_triangle_count=instance_triangles,
        alternate_occurrences=tuple(alternate_occurrences),
        unplaced_roots=unplaced_roots,
        unplaced_occurrences=unplaced_occurrences,
        grass_occurrences=tuple(grass_occurrences),
    )


def build_static_model_render_plan(
    resources: tuple[NativeStaticResourceNode, ...],
    root_key: NativeObjectKey,
) -> NativeStaticRenderPlan:
    roots = native_static_resource_roots(resources)
    if root_key not in roots:
        raise CoreFormatError("Selected static model resource is not a root")
    nodes_by_key = {node.key: node for node in resources}
    occurrences = tuple(
        NativeStaticOccurrence(
            leaf_key=leaf_key,
            source_key=root_key,
            instance_key=None,
            matrix=_IDENTITY_MATRIX,
            path="direct",
        )
        for leaf_key in _expand_resource(
            root_key,
            nodes_by_key,
            {},
            set(),
        )
    )
    packet_count = 0
    triangle_count = 0
    for occurrence in occurrences:
        regular = nodes_by_key[occurrence.leaf_key].regular
        if regular is None:
            raise CoreFormatError(
                "Static model render-plan leaf was not decoded"
            )
        packet_count += len(regular.packets)
        triangle_count += regular.triangle_count
    return NativeStaticRenderPlan(
        roots=roots,
        direct_roots=(root_key,),
        direct_occurrences=occurrences,
        instance_occurrences=(),
        direct_packet_count=packet_count,
        direct_triangle_count=triangle_count,
        instance_packet_count=0,
        instance_triangle_count=0,
    )


def _occurrence_material_tokens(
    occurrences: tuple[NativeStaticOccurrence, ...],
    resources: tuple[NativeStaticResourceNode, ...],
) -> tuple[int, ...]:
    nodes_by_key = {node.key: node for node in resources}
    tokens: set[int] = set()
    for occurrence in occurrences:
        node = nodes_by_key[occurrence.leaf_key]
        if node.regular is None:
            raise CoreFormatError(
                "Static material selection reached a non-regular leaf"
            )
        tokens.update(
            record.material_id for record in node.regular.records
        )
    return tuple(sorted(tokens))


def parse_native_level(
    core_data: bytes,
    corestream_data: bytes,
    *,
    include_textures: bool = True,
    glow_palette: bytes = b"",
) -> NativeLevel:
    # Skinned models build on the static resources of this module.
    from .native_posed_model import parse_native_posed_models

    header, sections = parse_native_level_sections(
        core_data, len(corestream_data)
    )
    validate_native_corestream(header, corestream_data)
    objects = tuple(obj for section in sections for obj in section.objects)
    resources = parse_native_static_resources(
        objects,
        corestream_data,
    )

    instances, skinned_instances = parse_native_level_instances(
        header,
        objects,
        resources,
    )
    collision_instances = parse_native_collision_mesh_instances(
        header,
        objects,
        resources,
    )

    placed_models = parse_native_placed_models(header, sections)
    grass = parse_native_grass(header, sections)
    render_plan = build_static_render_plan(
        resources,
        instances,
        collision_instances,
        placed_models,
        grass,
    )
    static_tokens = {node.object_id for node in resources}
    posed_models = parse_native_posed_models(
        header,
        sections,
        corestream_data,
        (
            (placed.model_token, placed.default_animation_token)
            for placed in placed_models
            if placed.model_token not in static_tokens
        ),
    )
    # The material plan calls these direct: nothing visible uses them.
    direct_material_tokens = _occurrence_material_tokens(
        render_plan.alternate_occurrences + render_plan.unplaced_occurrences,
        resources,
    )
    instance_material_tokens = tuple(
        sorted(
            set(
                _occurrence_material_tokens(
                    render_plan.instance_occurrences
                    + render_plan.grass_occurrences,
                    resources,
                )
            ).union(*(model.material_tokens for model in posed_models))
        )
    )
    if include_textures:
        material_set = parse_selected_material_set(
            objects,
            corestream_data,
            direct_material_tokens,
            instance_material_tokens,
            glow_palette=glow_palette,
        )
        textures = material_set.textures
        logical_textures = material_set.logical_textures
        animated_textures = material_set.animated_textures
        materials = material_set.materials
        material_plan = material_set.material_plan
    else:
        textures = ()
        logical_textures = ()
        animated_textures = ()
        materials = ()
        material_plan = NativeLevelMaterialPlan(
            direct_material_tokens=direct_material_tokens,
            instance_material_tokens=instance_material_tokens,
            direct_texture_tokens=(),
            instance_texture_tokens=(),
        )
    regular_resources = tuple(
        node.regular for node in resources if node.regular is not None
    )
    shape_counts = Counter(
        packet.tail_opcodes
        for resource in regular_resources
        for packet in resource.packets
    )
    return NativeLevel(
        header=header,
        sections=sections,
        resources=resources,
        instances=instances,
        collision_instances=collision_instances,
        skinned_instances=skinned_instances,
        render_plan=render_plan,
        textures=textures,
        logical_textures=logical_textures,
        animated_textures=animated_textures,
        materials=materials,
        material_plan=material_plan,
        packet_shapes=tuple(sorted(shape_counts.items())),
        physical_packet_count=sum(
            len(resource.packets) for resource in regular_resources
        ),
        physical_triangle_count=sum(
            resource.triangle_count for resource in regular_resources
        ),
        source_core_sha256=hashlib.sha256(core_data).hexdigest(),
        source_corestream_sha256=hashlib.sha256(
            corestream_data
        ).hexdigest(),
        placed_models=placed_models,
        posed_models=posed_models,
        grass=grass,
        zones=parse_native_zones(header, sections),
        mesh_settings=parse_native_mesh_settings(header, sections),
    )


def scan_native_levels(
    source_path: str | Path,
) -> tuple[NativeLevelAsset, ...]:
    assets: list[NativeLevelAsset] = []
    with KillzoneArchiveSource(source_path) as source:
        catalog = source.load_catalog()
        entries_by_path = {
            entry.path.as_posix().casefold(): entry
            for entry in catalog.entries
        }
        for entry in sorted(
            catalog.entries,
            key=lambda candidate: candidate.path.as_posix(),
        ):
            name = entry.path.name.casefold()
            if (
                entry.path.suffix.casefold() != ".core"
                or not name.startswith("level.")
                or name.endswith(".missionscript.core")
            ):
                continue
            stream_path = entry.path.with_suffix(
                ".corestream"
            ).as_posix()
            stream_entry = entries_by_path.get(stream_path.casefold())
            if stream_entry is None:
                raise CoreFormatError(
                    f"{entry.path.as_posix()}: paired CoreStream is missing"
                )
            assets.append(
                NativeLevelAsset(
                    path=entry.path.as_posix(),
                    corestream_path=stream_path,
                    core_size=entry.size,
                    corestream_size=stream_entry.size,
                )
            )
    return tuple(assets)


def load_native_level(
    source_path: str | Path,
    level_path: str,
    *,
    include_textures: bool = True,
) -> NativeLevel:
    files = read_native_core_files(source_path, level_path)
    try:
        return parse_native_level(
            files.core,
            files.corestream,
            include_textures=include_textures,
            glow_palette=files.glow_palette,
        )
    except CoreFormatError as exc:
        raise CoreFormatError(f"{level_path}: {exc}") from exc
