# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import bpy
from mathutils import Matrix

from .core.native_skinned_model import (
    NativeSkinnedModel,
    load_native_skinned_model,
)
from .native_level_io import (
    NativeMaterialPreviewOptions,
    create_native_materials,
    enable_bounded_native_material_previews,
    set_native_import_provenance,
)
from .native_model_meshes import (
    build_skinned_mesh,
    build_static_mesh,
    native_inverse_bind_matrix,
    native_object_matrix,
    native_rest_matrix,
)


@dataclass(frozen=True, slots=True)
class NativeSkinnedImportResult:
    model: NativeSkinnedModel
    root_collection: bpy.types.Collection
    mesh_collection: bpy.types.Collection
    armature_object: bpy.types.Object
    mesh_objects: tuple[bpy.types.Object, ...]
    bone_names: tuple[str, ...]
    winding_corrections: int
    native_material_count: int
    decoded_image_count: int
    preview_counts: dict[str, int]


def _bone_display_matrix(rest: Matrix) -> Matrix:
    basis = rest.to_3x3().normalized().to_4x4()
    basis.translation = rest.translation
    return basis


def _matrix_values(matrix: Matrix) -> list[float]:
    return [value for row in matrix for value in row]


def _diagnostic_material() -> bpy.types.Material:
    name = "Killzone Native Skinned Diagnostic"
    material = bpy.data.materials.get(name)
    if material is not None:
        return material
    material = bpy.data.materials.new(name)
    material.diffuse_color = (0.32, 0.05, 0.05, 1.0)
    principled = next(
        (
            node
            for node in material.node_tree.nodes
            if node.type == "BSDF_PRINCIPLED"
        ),
        None,
    )
    if principled is not None:
        principled.inputs["Base Color"].default_value = (
            0.32,
            0.05,
            0.05,
            1.0,
        )
        principled.inputs["Roughness"].default_value = 0.72
    material["killzone_diagnostic_material"] = True
    return material


def _create_armature(
    context: bpy.types.Context,
    model: NativeSkinnedModel,
    collection: bpy.types.Collection,
    display_name: str,
) -> tuple[bpy.types.Object, tuple[str, ...], tuple[Matrix, ...]]:
    skeleton = model.skeleton
    rest_matrices = tuple(
        native_rest_matrix(bone.temporary_transform)
        for bone in skeleton.bones
    )
    armature = bpy.data.armatures.new(f"{display_name} Skeleton")
    armature_object = bpy.data.objects.new(
        f"{display_name} Armature",
        armature,
    )
    collection.objects.link(armature_object)
    armature_object.show_in_front = True
    armature_object["killzone_object_id"] = (
        f"0x{skeleton.object_id:08X}"
    )
    armature_object["killzone_bone_count"] = skeleton.bone_count
    armature_object["killzone_attachment_count"] = len(
        skeleton.attachments
    )
    armature_object["killzone_bind_interpretation"] = (
        "serialized row-vector global inverse-bind; transposed for Blender"
    )
    armature_object["killzone_skinning_model"] = (
        "one source-order bone influence per target at weight 1.0"
    )

    previous_active = context.view_layer.objects.active
    previously_selected = tuple(context.selected_objects)
    for obj in previously_selected:
        obj.select_set(False)
    armature_object.select_set(True)
    context.view_layer.objects.active = armature_object
    bpy.ops.object.mode_set(mode="EDIT")

    children: dict[int, list[int]] = defaultdict(list)
    for bone in skeleton.bones:
        if bone.parent_index is not None:
            children[bone.parent_index].append(bone.index)

    edit_bones: list[bpy.types.EditBone] = []
    bone_names: list[str] = []
    for bone in skeleton.bones:
        edit_bone = armature.edit_bones.new(bone.name)
        edit_bone.matrix = _bone_display_matrix(rest_matrices[bone.index])
        child_distances = tuple(
            (
                rest_matrices[child_index].translation
                - rest_matrices[bone.index].translation
            ).length
            for child_index in children.get(bone.index, ())
        )
        if child_distances:
            display_length = min(child_distances)
        elif bone.parent_index is not None:
            display_length = (
                rest_matrices[bone.index].translation
                - rest_matrices[bone.parent_index].translation
            ).length * 0.35
        else:
            display_length = 0.1
        edit_bone.length = min(max(display_length, 0.02), 0.25)
        edit_bones.append(edit_bone)
        bone_names.append(edit_bone.name)
    for bone, edit_bone in zip(skeleton.bones, edit_bones):
        if bone.parent_index is not None:
            edit_bone.parent = edit_bones[bone.parent_index]
            edit_bone.use_connect = False
    bpy.ops.object.mode_set(mode="OBJECT")

    for bone, bone_name, rest in zip(
        skeleton.bones,
        bone_names,
        rest_matrices,
    ):
        blender_bone = armature.bones[bone_name]
        blender_bone["killzone_source_index"] = bone.index
        blender_bone["killzone_source_name"] = bone.name
        blender_bone["killzone_category"] = bone.category
        blender_bone["killzone_category_flags"] = (
            f"0x{bone.category_flags:08X}"
        )
        blender_bone["killzone_hull_slot"] = (
            -1 if bone.hull_slot is None else bone.hull_slot
        )
        blender_bone["killzone_hull_name"] = bone.hull_name
        blender_bone["killzone_parent_index"] = (
            -1 if bone.parent_index is None else bone.parent_index
        )
        blender_bone["killzone_temporary_transform_f32"] = list(
            bone.temporary_transform
        )
        blender_bone["killzone_inverse_bind_global_matrix"] = (
            _matrix_values(
                native_inverse_bind_matrix(bone.temporary_transform)
            )
        )
        blender_bone["killzone_rest_global_matrix"] = _matrix_values(rest)
        blender_bone["killzone_candidate_rest_matrix"] = _matrix_values(
            rest
        )

    armature_object.select_set(False)
    for obj in previously_selected:
        if obj.name in bpy.data.objects:
            obj.select_set(True)
    context.view_layer.objects.active = (
        previous_active
        if previous_active is not None
        and previous_active.name in bpy.data.objects
        else None
    )
    return armature_object, tuple(bone_names), rest_matrices


def import_native_skinned_model_data(
    context: bpy.types.Context,
    model: NativeSkinnedModel,
    *,
    model_path: str,
    source_path: str | Path | None = None,
    material_options: NativeMaterialPreviewOptions | None = None,
) -> NativeSkinnedImportResult:
    display_name = Path(model_path).name.removesuffix(".core")
    root_collection = bpy.data.collections.new(
        f"Killzone {display_name}"
    )
    mesh_collection = bpy.data.collections.new("Skinned Meshes (LOD0)")
    context.scene.collection.children.link(root_collection)
    root_collection.children.link(mesh_collection)
    set_native_import_provenance(
        root_collection,
        product="standalone-skinned-model",
        operator="kz.import_model",
        level_placement_context_loaded=False,
    )
    root_collection["killzone_source_path"] = model_path
    root_collection["killzone_core_sha256"] = (
        model.source_core_sha256
    )
    root_collection["killzone_corestream_sha256"] = (
        model.source_corestream_sha256
    )
    root_collection["killzone_root_token"] = (
        f"0x{model.root_token:08X}"
    )
    root_collection["killzone_skeleton_token"] = (
        f"0x{model.skeleton.object_id:08X}"
    )
    root_collection["killzone_bone_count"] = model.skeleton.bone_count
    root_collection["killzone_mesh_part_count"] = len(
        model.selected_leaf_keys
    ) + sum(len(part.leaves) for part in model.linked_parts)
    root_collection["killzone_packet_count"] = model.packet_count
    root_collection["killzone_triangle_count"] = model.triangle_count
    root_collection["killzone_vertex_count"] = model.vertex_count
    root_collection["killzone_packet_shapes"] = str(model.packet_shapes)
    root_collection["killzone_lod_policy"] = "LOD child zero"
    root_collection["killzone_bind_interpretation"] = (
        "RestGlobal = inverse(InverseBindGlobal)"
    )

    armature_object, bone_names, rest_matrices = _create_armature(
        context,
        model,
        root_collection,
        display_name,
    )
    selected_texture_tokens = (
        set(model.material_plan.direct_texture_tokens)
        | set(model.material_plan.instance_texture_tokens)
    )
    materials_by_token, images_by_token = create_native_materials(
        model.logical_textures,
        model.animated_textures,
        model.materials,
        selected_texture_tokens=selected_texture_tokens,
        asset_path=model_path,
        source_path=source_path,
    )
    fallback_material = _diagnostic_material()
    resources_by_key = {node.key: node for node in model.resources}
    mesh_objects: list[bpy.types.Object] = []
    winding_corrections = 0
    for part_index, key in enumerate(model.selected_leaf_keys):
        node = resources_by_key[key]
        mesh, bone_indices, corrections = build_skinned_mesh(
            node,
            rest_matrices,
            materials_by_token,
            fallback_material,
        )
        winding_corrections += corrections
        is_head = key in model.head_leaf_keys
        obj = bpy.data.objects.new(
            f"{'Head' if is_head else 'Part'} {part_index:02d} "
            f"0x{node.object_id:08X}",
            mesh,
        )
        mesh_collection.objects.link(obj)
        obj["killzone_is_head"] = is_head
        obj["killzone_part_index"] = part_index
        obj["killzone_resource_token"] = f"0x{node.object_id:08X}"
        obj["killzone_skeleton_token"] = (
            f"0x{model.skeleton.object_id:08X}"
        )
        obj["killzone_vertex_count"] = len(mesh.vertices)
        obj["killzone_triangle_count"] = len(mesh.polygons)
        obj["killzone_weight_sum_min"] = 1.0
        obj["killzone_weight_sum_max"] = 1.0
        obj["killzone_unweighted_vertex_count"] = 0

        indices_by_bone: dict[int, list[int]] = defaultdict(list)
        for vertex_index, bone_index in enumerate(bone_indices):
            if not 0 <= bone_index < len(bone_names):
                raise ValueError("Skinned mesh has an out-of-range bone index")
            indices_by_bone[bone_index].append(vertex_index)
        for bone_index, vertex_indices in indices_by_bone.items():
            group = obj.vertex_groups.new(name=bone_names[bone_index])
            group.add(vertex_indices, 1.0, "REPLACE")
        modifier = obj.modifiers.new(
            name="Killzone Armature",
            type="ARMATURE",
        )
        modifier.object = armature_object
        modifier.use_vertex_groups = True
        mesh_objects.append(obj)

    for part in model.linked_parts:
        is_head = part.link_key in model.head_leaf_keys
        # The link's row-vector local matrix places the static mesh in its
        # bone's space; one full-weight group then keeps it rigid, exactly
        # like the regular skinned parts.
        rest = rest_matrices[part.bone_index]
        placement = rest @ native_object_matrix(part.local_matrix)
        # Retail world Skeletons store gun_bone with a 1/20 inverse-bind
        # scale, but live bone matrices are unit scale. Start from that unit
        # scale so an unanimated weapon has the size its Actions give it.
        rest_scale = rest.to_scale()
        pose_bone = armature_object.pose.bones[bone_names[part.bone_index]]
        pose_bone.scale = tuple(1.0 / value for value in rest_scale)
        for leaf in part.leaves:
            mesh, corrections = build_static_mesh(
                leaf,
                materials_by_token,
                fallback_material,
                transform=placement,
            )
            winding_corrections += corrections
            part_index = len(mesh_objects)
            obj = bpy.data.objects.new(
                f"{'Head' if is_head else 'Part'} {part_index:02d} "
                f"0x{leaf.object_id:08X}",
                mesh,
            )
            mesh_collection.objects.link(obj)
            obj["killzone_is_head"] = is_head
            obj["killzone_part_index"] = part_index
            obj["killzone_resource_token"] = f"0x{leaf.object_id:08X}"
            obj["killzone_skeleton_token"] = (
                f"0x{model.skeleton.object_id:08X}"
            )
            obj["killzone_linked_static_token"] = f"0x{part.object_id:08X}"
            obj["killzone_linked_bone"] = part.bone_name
            obj["killzone_linked_local_matrix_f32"] = list(part.local_matrix)
            obj["killzone_linked_bone_rest_scale"] = list(rest_scale)
            obj["killzone_vertex_count"] = len(mesh.vertices)
            obj["killzone_triangle_count"] = len(mesh.polygons)
            group = obj.vertex_groups.new(name=bone_names[part.bone_index])
            group.add(range(len(mesh.vertices)), 1.0, "REPLACE")
            modifier = obj.modifiers.new(
                name="Killzone Armature",
                type="ARMATURE",
            )
            modifier.object = armature_object
            modifier.use_vertex_groups = True
            mesh_objects.append(obj)

    options = material_options or NativeMaterialPreviewOptions()
    preview_counts = enable_bounded_native_material_previews(
        materials_by_token.values(),
        mesh_objects,
        include_write=True,
        include_color_diagnostics=True,
        compose_layers=options.compose_layers,
        artist_fallback=options.artist_fallback,
    )
    root_collection["killzone_native_material_count"] = len(
        materials_by_token
    )
    root_collection["killzone_decoded_image_count"] = len(images_by_token)
    root_collection["killzone_material_preview_counts"] = str(
        preview_counts
    )
    root_collection["killzone_winding_corrections"] = winding_corrections
    return NativeSkinnedImportResult(
        model=model,
        root_collection=root_collection,
        mesh_collection=mesh_collection,
        armature_object=armature_object,
        mesh_objects=tuple(mesh_objects),
        bone_names=bone_names,
        winding_corrections=winding_corrections,
        native_material_count=len(materials_by_token),
        decoded_image_count=len(images_by_token),
        preview_counts=preview_counts,
    )


def import_native_skinned_model(
    context: bpy.types.Context,
    source_path: str | Path,
    model_path: str,
    *,
    root_token: int | None = None,
    material_options: NativeMaterialPreviewOptions | None = None,
) -> NativeSkinnedImportResult:
    model = load_native_skinned_model(
        source_path,
        model_path,
        root_token=root_token,
    )
    return import_native_skinned_model_data(
        context,
        model,
        model_path=model_path,
        source_path=source_path,
        material_options=material_options,
    )
