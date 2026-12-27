# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
import hashlib
import math
from pathlib import Path
import struct

from .core_format import CoreHeader
from .errors import CoreFormatError
from .native_character import discover_native_characters
from .native_core_files import read_native_core_files
from .native_core_sections import validate_native_corestream
from .native_level import (
    NativeCoreObject,
    NativeCoreSection,
    NativeObjectKey,
    NativeStaticResourceNode,
    _parse_affine_matrix,
    collapse_equivalent_mesh_resources,
    expand_native_static_token,
    parse_native_core_sections,
    parse_native_static_resources,
)
from .native_level_material import (
    NativeAnimatedTexture,
    NativeLevelMaterialPlan,
    NativeLevelTexture,
    NativeMaterial,
    parse_selected_material_set,
)
from .native_skeleton import NativeSkeleton, parse_native_skeleton
from .native_skinned_geometry import (
    NativeRegularSkinnedResource,
    parse_regular_skinned_resource,
)

_U32 = struct.Struct("<I")
_SKINNED_RESOURCE_TYPES = {
    "LinkedStaticMeshResource",
    "RegularSkinnedMeshResource",
    "MultiSkinnedMeshResource",
    "LodSkinnedMeshResource",
    "SkinnedBlendShapeResource",
}


@dataclass(frozen=True, slots=True)
class NativeLinkedStaticMesh:
    """Serialized ``Linked Object`` fields of a LinkedStaticMeshResource."""

    static_token: int
    local_matrix: tuple[float, ...]
    bone_name_index: int
    opaque_word_70: int
    hierarchical_visibility: bool


@dataclass(frozen=True, slots=True)
class NativeLinkedStaticPart:
    """A static mesh rigidly carried by one Skeleton bone."""

    link_key: NativeObjectKey
    object_id: int
    static_token: int
    bone_index: int
    bone_name: str
    local_matrix: tuple[float, ...]
    leaves: tuple[NativeStaticResourceNode, ...]


@dataclass(frozen=True, slots=True)
class NativeSkinnedResourceNode:
    key: NativeObjectKey
    object_id: int
    kind: str
    skeleton_id: int
    child_keys: tuple[NativeObjectKey, ...]
    child_tokens: tuple[int, ...]
    lod_thresholds: tuple[float, ...]
    regular: NativeRegularSkinnedResource | None
    link: NativeLinkedStaticMesh | None = None


@dataclass(frozen=True, slots=True)
class NativeSkinnedModelRoot:
    key: NativeObjectKey
    object_id: int
    kind: str
    skeleton_token: int
    selected_leaf_keys: tuple[NativeObjectKey, ...]
    linked_keys: tuple[NativeObjectKey, ...] = ()
    linked_static_tokens: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class NativeSkinnedModel:
    header: CoreHeader
    sections: tuple[NativeCoreSection, ...]
    resources: tuple[NativeSkinnedResourceNode, ...]
    root_key: NativeObjectKey
    root_token: int
    selected_leaf_keys: tuple[NativeObjectKey, ...]
    skeleton: NativeSkeleton
    textures: tuple[NativeLevelTexture, ...]
    logical_textures: tuple[NativeLevelTexture, ...]
    animated_textures: tuple[NativeAnimatedTexture, ...]
    materials: tuple[NativeMaterial, ...]
    material_plan: NativeLevelMaterialPlan
    packet_shapes: tuple[tuple[tuple[int, ...], int], ...]
    packet_count: int
    triangle_count: int
    vertex_count: int
    source_core_sha256: str
    source_corestream_sha256: str
    linked_parts: tuple[NativeLinkedStaticPart, ...] = ()
    # The leaves and linked parts that are a character's head, which the game
    # keeps as a model of its own.
    head_leaf_keys: tuple[NativeObjectKey, ...] = ()


def _require_range(data: bytes, offset: int, size: int, label: str) -> None:
    if offset < 0 or size < 0 or offset > len(data) or size > len(data) - offset:
        raise CoreFormatError(f"{label} is truncated")


def _resolve_resource_token(
    token: int,
    nodes: tuple[NativeSkinnedResourceNode, ...],
) -> NativeSkinnedResourceNode:
    matches = tuple(node for node in nodes if node.object_id == token)
    if len(matches) != 1:
        raise CoreFormatError(
            f"Skinned resource token 0x{token:08X} resolves to "
            f"{len(matches)} supported graph nodes"
        )
    return matches[0]


def _parse_multi(
    blob: bytes,
) -> tuple[int, tuple[int, ...]]:
    _require_range(blob, 0, 0x2C, "Multi-skinned resource")
    part_count = _U32.unpack_from(blob, 0)[0]
    if part_count == 0:
        raise CoreFormatError("Multi-skinned resource has no parts")
    skeleton_id = _U32.unpack_from(blob, 0x28)[0]
    if skeleton_id == 0:
        raise CoreFormatError("Multi-skinned resource has a null Skeleton")
    required = 0x2C + part_count * 4
    _require_range(blob, 0, required, "Multi-skinned part array")
    if any(blob[required:]):
        raise CoreFormatError("Multi-skinned resource has a non-zero tail")
    return (
        skeleton_id,
        struct.unpack_from(f"<{part_count}I", blob, 0x2C),
    )


def _parse_lod(
    blob: bytes,
) -> tuple[int, tuple[int, ...], tuple[float, ...]]:
    _require_range(blob, 0, 0x30, "LOD-skinned resource")
    mesh_count, lod_count = struct.unpack_from("<2I", blob, 0)
    if mesh_count == 0 or mesh_count != lod_count:
        raise CoreFormatError("LOD-skinned resource counts are inconsistent")
    skeleton_id = _U32.unpack_from(blob, 0x2C)[0]
    mesh_offset = 0x30
    threshold_offset = mesh_offset + mesh_count * 4
    required = threshold_offset + lod_count * 4
    _require_range(blob, 0, required, "LOD-skinned arrays")
    child_tokens = struct.unpack_from(
        f"<{mesh_count}I", blob, mesh_offset
    )
    thresholds = struct.unpack_from(
        f"<{lod_count}f", blob, threshold_offset
    )
    if not all(math.isfinite(value) for value in thresholds):
        raise CoreFormatError("LOD-skinned thresholds are not finite")
    if any(blob[required:]):
        raise CoreFormatError("LOD-skinned resource has a non-zero tail")
    return skeleton_id, child_tokens, thresholds


def _parse_linked_static(blob: bytes) -> tuple[int, NativeLinkedStaticMesh]:
    _require_range(blob, 0, 0x78, "Linked-static resource")
    skeleton_id, static_token = struct.unpack_from("<2I", blob, 0x24)
    if skeleton_id == 0 or static_token == 0:
        raise CoreFormatError(
            "Linked-static resource has a null Skeleton or static mesh"
        )
    bone_name_index, opaque_word = struct.unpack_from("<2I", blob, 0x6C)
    visibility = blob[0x74]
    if visibility not in (0, 1) or any(blob[0x75:]):
        raise CoreFormatError("Linked-static resource tail is invalid")
    return skeleton_id, NativeLinkedStaticMesh(
        static_token=static_token,
        local_matrix=_parse_affine_matrix(
            blob,
            offset=0x2C,
            type_name="LinkedStaticMeshResource",
        ),
        bone_name_index=bone_name_index,
        opaque_word_70=opaque_word,
        hierarchical_visibility=bool(visibility),
    )


def _resolve_linked_bone(
    link: NativeLinkedStaticMesh,
    header: CoreHeader,
    skeleton: NativeSkeleton,
) -> tuple[int, str]:
    if link.bone_name_index >= len(header.strings):
        raise CoreFormatError("Linked-static bone name index is out of range")
    bone_name = header.strings[link.bone_name_index].utf8
    matches = tuple(
        bone.index for bone in skeleton.bones if bone.name == bone_name
    )
    if bone_name is None or len(matches) != 1:
        raise CoreFormatError(
            f"Linked-static bone {bone_name!r} resolves to "
            f"{len(matches)} Skeleton bones"
        )
    return matches[0], bone_name


def _select_leaves(
    root: NativeSkinnedResourceNode,
    resources: tuple[NativeSkinnedResourceNode, ...],
) -> tuple[tuple[NativeObjectKey, ...], tuple[NativeObjectKey, ...], int]:
    """Return the regular leaves, linked-static leaves, and Skeleton token.

    The whole model hangs on the outermost Skeleton. Parts can name another
    one: a character's head and body, which were made separately, do.
    """

    nodes_by_key = {node.key: node for node in resources}
    selected: list[NativeObjectKey] = []
    linked: list[NativeObjectKey] = []
    selected_skeletons: set[int] = set()

    def visit(
        key: NativeObjectKey,
        inherited_skeleton: int,
        active: set[NativeObjectKey],
    ) -> None:
        if key in active:
            raise CoreFormatError("Skinned resource graph contains a cycle")
        node = nodes_by_key[key]
        skeleton_id = inherited_skeleton or node.skeleton_id
        if node.kind == "linked-static":
            linked.append(key)
            selected_skeletons.add(skeleton_id)
            return
        if node.kind == "regular":
            if skeleton_id == 0:
                raise CoreFormatError(
                    "Selected skinned leaf has no Skeleton context"
                )
            selected.append(key)
            selected_skeletons.add(skeleton_id)
            return
        next_active = active | {key}
        child_keys = (
            node.child_keys[:1]
            if node.kind == "lod"
            else node.child_keys
        )
        for child_key in child_keys:
            visit(child_key, skeleton_id, next_active)

    visit(root.key, root.skeleton_id, set())
    if len(selected_skeletons) != 1:
        raise CoreFormatError(
            "Selected skinned graph does not resolve to one Skeleton"
        )
    return tuple(selected), tuple(linked), next(iter(selected_skeletons))


def parse_native_skinned_resources(
    objects: tuple[NativeCoreObject, ...],
) -> tuple[
    tuple[NativeSkinnedResourceNode, ...],
    dict[NativeObjectKey, NativeCoreObject],
]:
    resource_objects = tuple(
        obj
        for obj in objects
        if obj.type_name in _SKINNED_RESOURCE_TYPES
    )
    preliminary: list[NativeSkinnedResourceNode] = []
    objects_by_key: dict[NativeObjectKey, NativeCoreObject] = {}
    for obj in resource_objects:
        objects_by_key[obj.key] = obj
        if obj.type_name == "RegularSkinnedMeshResource":
            _require_range(obj.blob, 0x24, 4, "Regular-skinned Skeleton")
            preliminary.append(
                NativeSkinnedResourceNode(
                    key=obj.key,
                    object_id=obj.object_id,
                    kind="regular",
                    skeleton_id=_U32.unpack_from(obj.blob, 0x24)[0],
                    child_keys=(),
                    child_tokens=(),
                    lod_thresholds=(),
                    regular=None,
                )
            )
        elif obj.type_name == "MultiSkinnedMeshResource":
            skeleton_id, child_tokens = _parse_multi(obj.blob)
            preliminary.append(
                NativeSkinnedResourceNode(
                    key=obj.key,
                    object_id=obj.object_id,
                    kind="multi",
                    skeleton_id=skeleton_id,
                    child_keys=(),
                    child_tokens=child_tokens,
                    lod_thresholds=(),
                    regular=None,
                )
            )
        elif obj.type_name == "LodSkinnedMeshResource":
            skeleton_id, child_tokens, thresholds = _parse_lod(obj.blob)
            preliminary.append(
                NativeSkinnedResourceNode(
                    key=obj.key,
                    object_id=obj.object_id,
                    kind="lod",
                    skeleton_id=skeleton_id,
                    child_keys=(),
                    child_tokens=child_tokens,
                    lod_thresholds=thresholds,
                    regular=None,
                )
            )
        elif obj.type_name == "LinkedStaticMeshResource":
            skeleton_id, link = _parse_linked_static(obj.blob)
            preliminary.append(
                NativeSkinnedResourceNode(
                    key=obj.key,
                    object_id=obj.object_id,
                    kind="linked-static",
                    skeleton_id=skeleton_id,
                    child_keys=(),
                    child_tokens=(),
                    lod_thresholds=(),
                    regular=None,
                    link=link,
                )
            )
        else:
            # A face that can change its expression. The shapes are not read,
            # only the plain mesh that the face names as its fallback.
            _require_range(obj.blob, 0x24, 8, "Face resource")
            skeleton_id, plain_token = struct.unpack_from(
                "<2I", obj.blob, 0x24
            )
            preliminary.append(
                NativeSkinnedResourceNode(
                    key=obj.key,
                    object_id=obj.object_id,
                    kind="face",
                    skeleton_id=skeleton_id,
                    child_keys=(),
                    child_tokens=(plain_token,),
                    lod_thresholds=(),
                    regular=None,
                )
            )

    preliminary_tuple = tuple(preliminary)
    resolved = tuple(
        NativeSkinnedResourceNode(
            key=node.key,
            object_id=node.object_id,
            kind=node.kind,
            skeleton_id=node.skeleton_id,
            child_keys=tuple(
                _resolve_resource_token(token, preliminary_tuple).key
                for token in node.child_tokens
            ),
            child_tokens=node.child_tokens,
            lod_thresholds=node.lod_thresholds,
            regular=None,
            link=node.link,
        )
        for node in preliminary_tuple
    )
    return resolved, objects_by_key


def discover_native_skinned_model_roots(
    sections: tuple[NativeCoreSection, ...],
    *,
    read_stream: Callable[[int, int], bytes] | None = None,
) -> tuple[NativeSkinnedModelRoot, ...]:
    """Find selectable skinned roots.

    ``read_stream`` lets byte-identical repeated definitions share a token;
    without it every repeated token remains ambiguous.
    """

    objects = tuple(obj for section in sections for obj in section.objects)
    if read_stream is not None:
        objects = collapse_equivalent_mesh_resources(objects, read_stream)
    return _discover_roots(objects)


def describe_native_skinned_root(
    node: NativeSkinnedResourceNode,
    resources: tuple[NativeSkinnedResourceNode, ...],
) -> NativeSkinnedModelRoot:
    """Say what a resource of the graph draws at its first level of detail."""

    selected_leaf_keys, linked_keys, skeleton_token = _select_leaves(
        node, resources
    )
    return NativeSkinnedModelRoot(
        key=node.key,
        object_id=node.object_id,
        kind=node.kind,
        skeleton_token=skeleton_token,
        selected_leaf_keys=selected_leaf_keys,
        linked_keys=linked_keys,
        linked_static_tokens=tuple(
            item.link.static_token
            for item in resources
            if item.link is not None and item.key in linked_keys
        ),
    )


def _discover_roots(
    objects: tuple[NativeCoreObject, ...],
) -> tuple[NativeSkinnedModelRoot, ...]:
    resources, _ = parse_native_skinned_resources(objects)
    incoming = {
        child_key
        for node in resources
        for child_key in node.child_keys
    }
    roots = tuple(node for node in resources if node.key not in incoming)
    discovered: list[NativeSkinnedModelRoot] = []
    for root in roots:
        if root.kind not in ("regular", "multi", "lod"):
            continue
        try:
            info = describe_native_skinned_root(root, resources)
        except CoreFormatError:
            continue
        skeleton_count = sum(
            obj.type_name == "Skeleton" and obj.object_id == info.skeleton_token
            for obj in objects
        )
        if skeleton_count == 1:
            discovered.append(info)
    token_counts = Counter(root.object_id for root in discovered)
    return tuple(
        root for root in discovered if token_counts[root.object_id] == 1
    )


def _load_linked_parts(
    nodes: tuple[NativeSkinnedResourceNode, ...],
    objects: tuple[NativeCoreObject, ...],
    corestream_data: bytes,
    header: CoreHeader,
    skeleton: NativeSkeleton,
) -> tuple[NativeLinkedStaticPart, ...]:
    if not nodes:
        return ()
    graph = parse_native_static_resources(objects)
    leaf_keys_by_link: dict[NativeObjectKey, tuple[NativeObjectKey, ...]] = {
        node.key: expand_native_static_token(node.link.static_token, graph)
        for node in nodes
        if node.link is not None
    }
    decoded = {
        node.key: node
        for node in parse_native_static_resources(
            objects,
            corestream_data,
            decode_keys={
                key for keys in leaf_keys_by_link.values() for key in keys
            },
        )
    }
    parts: list[NativeLinkedStaticPart] = []
    for node in nodes:
        if node.link is None:
            raise AssertionError("Linked-static leaf was not parsed")
        bone_index, bone_name = _resolve_linked_bone(
            node.link, header, skeleton
        )
        parts.append(
            NativeLinkedStaticPart(
                link_key=node.key,
                object_id=node.object_id,
                static_token=node.link.static_token,
                bone_index=bone_index,
                bone_name=bone_name,
                local_matrix=node.link.local_matrix,
                leaves=tuple(
                    decoded[key] for key in leaf_keys_by_link[node.key]
                ),
            )
        )
    return tuple(parts)


def decode_native_skinned_root(
    root: NativeSkinnedModelRoot,
    resources: tuple[NativeSkinnedResourceNode, ...],
    objects_by_key: dict[NativeObjectKey, NativeCoreObject],
    objects: tuple[NativeCoreObject, ...],
    corestream_data: bytes,
    header: CoreHeader,
) -> tuple[
    NativeSkeleton,
    tuple[NativeSkinnedResourceNode, ...],
    tuple[NativeLinkedStaticPart, ...],
]:
    """Decode a root's Skeleton, and the meshes that it selects.

    ``resources`` and ``objects_by_key`` describe the whole graph. In the
    returned graph, only the selected leaves have a decoded mesh.
    """

    def skeleton_of(token: int) -> NativeSkeleton:
        matches = tuple(
            obj
            for obj in objects
            if obj.type_name == "Skeleton" and obj.object_id == token
        )
        if len(matches) != 1:
            raise CoreFormatError(
                f"Skeleton token 0x{token:08X} resolves to "
                f"{len(matches)} objects"
            )
        return parse_native_skeleton(
            matches[0].blob,
            object_id=token,
            core_string_count=len(header.strings),
        )

    skeleton = skeleton_of(root.skeleton_token)
    # Vertices name bones by number, so every part needs the same bones.
    bones = [(bone.name, bone.parent_index) for bone in skeleton.bones]
    drawn = {*root.selected_leaf_keys, *root.linked_keys}
    for token in {
        node.skeleton_id for node in resources if node.key in drawn
    } - {0, root.skeleton_token}:
        if bones != [
            (bone.name, bone.parent_index)
            for bone in skeleton_of(token).bones
        ]:
            raise CoreFormatError(
                f"Skinned model 0x{root.object_id:08X} has parts for "
                "Skeletons with different bones"
            )

    def decode(node: NativeSkinnedResourceNode) -> NativeSkinnedResourceNode:
        if node.key not in root.selected_leaf_keys:
            return node
        obj = objects_by_key[node.key]
        return replace(
            node,
            regular=parse_regular_skinned_resource(
                obj.blob,
                corestream_data,
                object_id=obj.object_id,
                stream_offset=obj.stream_offset,
                stream_size=obj.stream_size,
                skeleton_bone_count=skeleton.bone_count,
            ),
        )

    return (
        skeleton,
        tuple(decode(node) for node in resources),
        _load_linked_parts(
            tuple(node for node in resources if node.key in root.linked_keys),
            objects,
            corestream_data,
            header,
            skeleton,
        ),
    )


def parse_native_skinned_model(
    core_data: bytes,
    corestream_data: bytes,
    *,
    root_token: int | None = None,
    glow_palette: bytes = b"",
) -> NativeSkinnedModel:
    header, sections = parse_native_core_sections(
        core_data, len(corestream_data)
    )
    validate_native_corestream(header, corestream_data)
    objects = tuple(obj for section in sections for obj in section.objects)
    mesh_objects = collapse_equivalent_mesh_resources(
        objects,
        lambda offset, size: corestream_data[offset : offset + size],
    )
    resolved, objects_by_key = parse_native_skinned_resources(mesh_objects)
    if not resolved:
        raise CoreFormatError("Native model has no supported skinned resources")
    roots = _discover_roots(mesh_objects)
    if not roots:
        raise CoreFormatError(
            "Native model has no uniquely selectable skinned roots"
        )
    if root_token is None:
        if len(roots) != 1:
            raise CoreFormatError(
                "Native model has multiple skinned roots; select a root token"
            )
        root_info = roots[0]
    else:
        matches = tuple(
            root for root in roots if root.object_id == root_token
        )
        if len(matches) != 1:
            raise CoreFormatError(
                f"Skinned root token 0x{root_token:08X} resolves to "
                f"{len(matches)} graph roots"
            )
        root_info = matches[0]
    # The head has a Skeleton of its own with the same bones, and those that it
    # uses rest at the same places.
    head_leaf_keys: tuple[NativeObjectKey, ...] = ()
    head_tokens = {
        character.head_token
        for character in discover_native_characters(header, sections)
        if character.model_token == root_info.object_id
    }
    if len(head_tokens) == 1:
        for head in roots:
            if head.object_id in head_tokens:
                head_leaf_keys = head.selected_leaf_keys + head.linked_keys
                root_info = replace(
                    root_info,
                    selected_leaf_keys=(
                        root_info.selected_leaf_keys + head.selected_leaf_keys
                    ),
                    linked_keys=root_info.linked_keys + head.linked_keys,
                )
    skeleton, resource_tuple, linked_parts = decode_native_skinned_root(
        root_info,
        resolved,
        objects_by_key,
        mesh_objects,
        corestream_data,
        header,
    )
    resources_by_key = {node.key: node for node in resource_tuple}
    selected_resource_list: list[NativeRegularSkinnedResource] = []
    for key in root_info.selected_leaf_keys:
        regular = resources_by_key[key].regular
        if regular is None:
            raise AssertionError("Selected skinned leaf was not decoded")
        selected_resource_list.append(regular)
    selected_resources = tuple(selected_resource_list) + tuple(
        leaf.regular
        for part in linked_parts
        for leaf in part.leaves
        if leaf.regular is not None
    )
    material_tokens = tuple(
        sorted(
            {
                record.material_id
                for resource in selected_resources
                for record in resource.records
            }
        )
    )
    material_set = parse_selected_material_set(
        objects,
        corestream_data,
        material_tokens,
        glow_palette=glow_palette,
    )
    textures = material_set.textures
    logical_textures = material_set.logical_textures
    animated_textures = material_set.animated_textures
    materials = material_set.materials
    material_plan = material_set.material_plan
    shape_counts = Counter(
        packet.tail_opcodes
        for resource in selected_resources
        for packet in resource.packets
    )
    return NativeSkinnedModel(
        header=header,
        sections=sections,
        resources=resource_tuple,
        root_key=root_info.key,
        root_token=root_info.object_id,
        selected_leaf_keys=root_info.selected_leaf_keys,
        skeleton=skeleton,
        textures=textures,
        logical_textures=logical_textures,
        animated_textures=animated_textures,
        materials=materials,
        material_plan=material_plan,
        packet_shapes=tuple(sorted(shape_counts.items())),
        packet_count=sum(
            len(resource.packets) for resource in selected_resources
        ),
        triangle_count=sum(
            resource.triangle_count for resource in selected_resources
        ),
        vertex_count=sum(
            len(packet.vertices)
            for resource in selected_resources
            for packet in resource.packets
        ),
        source_core_sha256=hashlib.sha256(core_data).hexdigest(),
        source_corestream_sha256=hashlib.sha256(
            corestream_data
        ).hexdigest(),
        linked_parts=linked_parts,
        head_leaf_keys=head_leaf_keys,
    )


def load_native_skinned_model(
    source_path: str | Path,
    model_path: str,
    *,
    root_token: int | None = None,
) -> NativeSkinnedModel:
    files = read_native_core_files(source_path, model_path)
    try:
        return parse_native_skinned_model(
            files.core,
            files.corestream,
            root_token=root_token,
            glow_palette=files.glow_palette,
        )
    except CoreFormatError as exc:
        raise CoreFormatError(f"{model_path}: {exc}") from exc
