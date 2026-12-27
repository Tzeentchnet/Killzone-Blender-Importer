# SPDX-License-Identifier: GPL-3.0-or-later

"""Show grass as instances of one model, made by geometry nodes."""

from __future__ import annotations

import bpy
import numpy as np

from .core.native_grass import NativeGrass
from .native_layer_nodes import NATIVE_ZONE_LIGHT_PROPERTIES

NATIVE_GRASS_GROUP = "Killzone Grass"
_MATRIX_ATTRIBUTE = "killzone_clump_matrix"


def native_grass_group() -> bpy.types.NodeTree:
    """Puts a model on every point, as the matrix of the point says."""

    group = bpy.data.node_groups.get(NATIVE_GRASS_GROUP)
    if group is not None:
        return group
    group = bpy.data.node_groups.new(NATIVE_GRASS_GROUP, "GeometryNodeTree")
    group.is_modifier = True
    group.interface.new_socket(
        "Geometry", in_out="INPUT", socket_type="NodeSocketGeometry"
    )
    group.interface.new_socket(
        "Model", in_out="INPUT", socket_type="NodeSocketObject"
    )
    group.interface.new_socket(
        "Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry"
    )

    def add(kind: str, x: float, y: float = 0.0) -> bpy.types.Node:
        node = group.nodes.new(kind)
        node.location = (x, y)
        return node

    source = add("NodeGroupInput", -600.0)
    model = add("GeometryNodeObjectInfo", -400.0, -120.0)
    instances = add("GeometryNodeInstanceOnPoints", -200.0)
    matrix = add("GeometryNodeInputNamedAttribute", -200.0, -280.0)
    matrix.data_type = "FLOAT4X4"
    matrix.inputs["Name"].default_value = _MATRIX_ATTRIBUTE
    place = add("GeometryNodeSetInstanceTransform", 20.0)
    result = add("NodeGroupOutput", 220.0)
    for output, socket in (
        (source.outputs["Geometry"], instances.inputs["Points"]),
        (source.outputs["Model"], model.inputs["Object"]),
        (model.outputs["Geometry"], instances.inputs["Instance"]),
        (instances.outputs["Instances"], place.inputs["Instances"]),
        (matrix.outputs["Attribute"], place.inputs["Transform"]),
        (place.outputs["Instances"], result.inputs["Geometry"]),
    ):
        group.links.new(output, socket)
    return group


def build_grass_points(grass: NativeGrass, name: str) -> bpy.types.Mesh:
    """One vertex for each clump, with its transform and its light."""

    count = len(grass.clumps)
    matrices = np.array(
        [clump.matrix for clump in grass.clumps], dtype=np.float32
    )
    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(count)
    mesh.vertices.foreach_set("co", matrices[:, 12:15].ravel())
    # Blender stores a matrix column by column, and the game's row vectors
    # with the translation last are just that.
    mesh.attributes.new(
        _MATRIX_ATTRIBUTE, "FLOAT4X4", "POINT"
    ).data.foreach_set("value", matrices.ravel())
    # Materials that take the light of the whole object use its light from -X.
    # The other sides only matter for models that the game does not use here.
    colors = np.array(
        [clump.color for clump in grass.clumps], dtype=np.float32
    ).ravel()
    for attribute in NATIVE_ZONE_LIGHT_PROPERTIES:
        mesh.attributes.new(
            attribute, "FLOAT_VECTOR", "POINT"
        ).data.foreach_set("vector", colors)
    mesh.update()
    return mesh


def add_grass_modifier(
    obj: bpy.types.Object, model: bpy.types.Object
) -> None:
    group = native_grass_group()
    modifier = obj.modifiers.new("Grass", "NODES")
    modifier.node_group = group
    socket = next(
        item
        for item in group.interface.items_tree
        if item.item_type == "SOCKET" and item.name == "Model"
    )
    getattr(modifier.properties.inputs, socket.identifier).value = model
