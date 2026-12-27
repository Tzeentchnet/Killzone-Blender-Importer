# SPDX-License-Identifier: GPL-3.0-or-later
"""Build Blender meshes from decoded static and skinned models."""

from __future__ import annotations

import json

import bpy
from mathutils import Matrix, Vector

from .core.native_level import NativeStaticResourceNode
from .core.native_skinned_model import NativeSkinnedResourceNode
from .native_blender_data import build_native_mesh, set_attribute_values
from .native_layer_nodes import (
    NATIVE_BLEND_WEIGHTS_ATTRIBUTE,
    NATIVE_NORMAL_SHORTNESS_ATTRIBUTE,
)


def native_object_matrix(values: tuple[float, ...]) -> Matrix:
    return Matrix(
        (
            values[0:4],
            values[4:8],
            values[8:12],
            values[12:16],
        )
    ).transposed()


def native_inverse_bind_matrix(values: tuple[float, ...]) -> Matrix:
    source_row_matrix = Matrix(
        (
            (values[0], values[1], values[2], 0.0),
            (values[3], values[4], values[5], 0.0),
            (values[6], values[7], values[8], 0.0),
            (values[9], values[10], values[11], 1.0),
        )
    )
    return source_row_matrix.transposed()


def native_rest_matrix(values: tuple[float, ...]) -> Matrix:
    return native_inverse_bind_matrix(values).inverted()


def native_level_diagnostic_material() -> bpy.types.Material:
    name = "Killzone Native Level Diagnostic"
    material = bpy.data.materials.get(name)
    if material is not None:
        return material
    material = bpy.data.materials.new(name)
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    principled = nodes.new("ShaderNodeBsdfPrincipled")
    object_info = nodes.new("ShaderNodeObjectInfo")
    principled.inputs["Roughness"].default_value = 0.72
    principled.inputs["Metallic"].default_value = 0.08
    links.new(object_info.outputs["Color"], principled.inputs["Base Color"])
    links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    material["killzone_diagnostic_material"] = True
    return material


def build_static_mesh(
    node: NativeStaticResourceNode,
    materials_by_token: dict[int, bpy.types.Material],
    fallback_material: bpy.types.Material,
    *,
    transform: Matrix | None = None,
) -> tuple[bpy.types.Mesh, int]:
    """Build one static leaf mesh, optionally baking in ``transform``."""

    resource = node.regular
    if resource is None:
        raise ValueError("Only regular static leaves can create Blender meshes")

    positions: list[tuple[float, float, float]] = []
    normals: list[tuple[float, float, float]] = []
    shortness: list[float] = []
    colors: list[tuple[int, int, int, int] | None] = []
    coordinates: list[tuple[tuple[float, float], ...]] = []
    adc_values: list[bool] = []
    weights: list[bytes] = []
    material_weight_counts: dict[int, int] = {}
    triangles: list[tuple[int, int, int]] = []
    material_ids: list[int] = []
    material_v4_8_presence: dict[int, bool] = {}

    for packet in resource.packets:
        base = len(positions)
        for vertex in packet.vertices:
            positions.append(vertex.position)
            normals.append(vertex.normal)
            shortness.append(1.0 - vertex.normal_length)
            colors.append(vertex.color)
            coordinates.append(vertex.coordinates)
            adc_values.append(vertex.adc)
            weights.append(vertex.auxiliary or b"")
        material_id = resource.records[packet.mesh_record_index].material_id
        weight_count = min(
            (len(vertex.auxiliary or b"") for vertex in packet.vertices),
            default=0,
        )
        material_weight_counts[material_id] = min(
            material_weight_counts.get(material_id, weight_count),
            weight_count,
        )
        packet_colors = tuple(
            vertex.color
            for vertex in packet.vertices
            if vertex.color is not None
        )
        packet_has_v4_8 = len(packet_colors) == len(packet.vertices)
        if material_id in material_v4_8_presence:
            material_v4_8_presence[material_id] = (
                material_v4_8_presence[material_id]
                and packet_has_v4_8
            )
        else:
            material_v4_8_presence[material_id] = packet_has_v4_8
        triangles.extend(
            (base + first, base + second, base + third)
            for first, second, third in packet.triangles
        )
        material_ids.extend((material_id,) * len(packet.triangles))

    if transform is not None:
        normal_transform = transform.to_3x3()
        positions = [
            tuple(transform @ Vector(position)) for position in positions
        ]
        normals = [
            tuple((normal_transform @ Vector(normal)).normalized())
            for normal in normals
        ]

    mesh, winding_corrections, uv_count = build_native_mesh(
        f"Static 0x{node.object_id:08X} "
        f"[{node.key.section_offset:06X}:{node.key.object_index}]",
        positions=positions,
        normals=normals,
        triangles=triangles,
        material_ids=material_ids,
        materials_by_token=materials_by_token,
        fallback_material=fallback_material,
        coordinates=coordinates,
        colors=colors,
    )
    set_attribute_values(mesh, "killzone_adc", "BOOLEAN", "POINT", adc_values)
    set_attribute_values(
        mesh, NATIVE_NORMAL_SHORTNESS_ATTRIBUTE, "FLOAT", "POINT", shortness
    )
    if any(weights):
        # 128 is 1.0. Layers use these as alpha, one byte each.
        attribute = mesh.attributes.new(
            NATIVE_BLEND_WEIGHTS_ATTRIBUTE, "FLOAT_COLOR", "POINT"
        )
        attribute.data.foreach_set(
            "color",
            [
                value / 128.0
                for vertex_weights in weights
                for value in (*vertex_weights[:4], 0, 0, 0, 0)[:4]
            ],
        )
        mesh["killzone_material_blend_weight_count_json"] = json.dumps(
            {
                f"0x{material_id:08X}": count
                for material_id, count in sorted(
                    material_weight_counts.items()
                )
            },
            separators=(",", ":"),
        )
    mesh["killzone_material_v4_8_presence_json"] = json.dumps(
        {
            f"0x{material_id:08X}": present
            for material_id, present in sorted(
                material_v4_8_presence.items()
            )
        },
        separators=(",", ":"),
    )
    mesh["killzone_object_id"] = f"0x{node.object_id:08X}"
    mesh["killzone_section_offset"] = node.key.section_offset
    mesh["killzone_object_index"] = node.key.object_index
    mesh["killzone_packet_count"] = len(resource.packets)
    mesh["killzone_triangle_count"] = resource.triangle_count
    mesh["killzone_uv_layer_count"] = uv_count
    mesh["killzone_winding_corrections"] = winding_corrections
    mesh["killzone_packet_shapes"] = str(
        sorted({packet.tail_opcodes for packet in resource.packets})
    )
    return mesh, winding_corrections


def build_skinned_mesh(
    node: NativeSkinnedResourceNode,
    rest_matrices: tuple[Matrix, ...],
    materials_by_token: dict[int, bpy.types.Material],
    fallback_material: bpy.types.Material,
) -> tuple[bpy.types.Mesh, tuple[int, ...], int]:
    resource = node.regular
    if resource is None:
        raise ValueError("Only selected regular skinned leaves can create meshes")

    positions: list[tuple[float, float, float]] = []
    normals: list[tuple[float, float, float]] = []
    bone_indices: list[int] = []
    controls: list[int] = []
    adc_values: list[bool] = []
    colors: list[tuple[int, int, int, int] | None] = []
    coordinates: list[tuple[tuple[float, float], ...]] = []
    triangles: list[tuple[int, int, int]] = []
    material_ids: list[int] = []

    for packet in resource.packets:
        base = len(positions)
        for vertex in packet.vertices:
            rest = rest_matrices[vertex.bone_index]
            position = rest @ Vector(vertex.local_position)
            normal = rest.to_3x3() @ Vector(vertex.local_normal)
            if normal.length_squared == 0.0:
                raise ValueError("Decoded skinned vertex has a zero rest normal")
            normal.normalize()
            positions.append(tuple(position))
            normals.append(tuple(normal))
            bone_indices.append(vertex.bone_index)
            controls.append(vertex.source_control)
            adc_values.append(vertex.adc)
            colors.append(vertex.color)
            coordinates.append(vertex.coordinates)
        material_id = resource.records[
            packet.mesh_record_index
        ].material_id
        triangles.extend(
            (base + first, base + second, base + third)
            for first, second, third in packet.triangles
        )
        material_ids.extend((material_id,) * len(packet.triangles))

    if len(triangles) != resource.triangle_count:
        raise ValueError(
            "Blender skinned mesh triangle count disagrees with source"
        )
    mesh, winding_corrections, uv_count = build_native_mesh(
        f"Skinned 0x{node.object_id:08X} "
        f"[{node.key.section_offset:06X}:{node.key.object_index}]",
        positions=positions,
        normals=normals,
        triangles=triangles,
        material_ids=material_ids,
        materials_by_token=materials_by_token,
        fallback_material=fallback_material,
        coordinates=coordinates,
        colors=colors,
    )
    set_attribute_values(
        mesh, "killzone_bone_index", "INT", "POINT", bone_indices
    )
    set_attribute_values(
        mesh, "killzone_source_control", "INT", "POINT", controls
    )
    set_attribute_values(mesh, "killzone_adc", "BOOLEAN", "POINT", adc_values)

    mesh["killzone_object_id"] = f"0x{node.object_id:08X}"
    mesh["killzone_section_offset"] = node.key.section_offset
    mesh["killzone_object_index"] = node.key.object_index
    mesh["killzone_packet_count"] = len(resource.packets)
    mesh["killzone_triangle_count"] = resource.triangle_count
    mesh["killzone_vertex_count"] = len(positions)
    mesh["killzone_uv_layer_count"] = uv_count
    mesh["killzone_winding_corrections"] = winding_corrections
    mesh["killzone_weight_model"] = "single rigid influence, weight 1.0"
    mesh["killzone_unweighted_vertex_count"] = 0
    mesh["killzone_out_of_range_bone_count"] = 0
    mesh["killzone_packet_shapes"] = str(
        sorted({packet.tail_opcodes for packet in resource.packets})
    )
    return mesh, tuple(bone_indices), winding_corrections
