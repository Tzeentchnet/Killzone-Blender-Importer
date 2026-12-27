# SPDX-License-Identifier: GPL-3.0-or-later
"""Numeric checks of composed material graphs.

The graphs are evaluated in Python and compared with the console's
equations. That needs neither a graphics card nor a render.
"""

from __future__ import annotations

import json
import math
from types import SimpleNamespace

import bpy

from io_scene_killzone.native_layer_nodes import (
    NATIVE_BLEND_WEIGHTS_ATTRIBUTE,
    NATIVE_LIGHT_NORMAL_PROPERTY,
    NATIVE_NORMAL_SHORTNESS_ATTRIBUTE,
    NATIVE_ZONE_LIGHT_PROPERTIES,
    native_fog_group,
    set_native_fog_distance_factor,
)
from io_scene_killzone.native_level_io import (
    NATIVE_DISPLAY_GAMMA,
    _connect_layer_coordinates,
    enable_bounded_native_material_previews,
)


_TOKEN = "0x00009000"
_WRITE, _MASKEDWRITE, _ALPHAADD, _ALPHASUB = 0, 8, 5, 6
_LMC, _LMC2X, _LMI, _DOT3 = 11, 12, 13, 18


class _Evaluator:
    """Evaluate the node types that the importer creates."""

    def __init__(
        self,
        images: dict[str, tuple[float, float, float, float]],
        color: tuple[float, float, float, float],
        weights: tuple[float, float, float, float],
        uv: tuple[float, float],
        backfacing: float,
        normal: tuple[float, float, float] = (0.0, 0.0, 1.0),
        properties: dict[str, tuple[float, ...]] | None = None,
        distance: float = 0.0,
        shortness: float = 0.0,
    ) -> None:
        self.images = images
        self.color = color
        self.weights = weights
        self.uv = uv
        self.backfacing = backfacing
        self.normal = normal
        self.properties = properties or {}
        self.distance = distance
        self.shortness = shortness
        self.group: bpy.types.Node | None = None

    def value(self, socket: bpy.types.NodeSocket) -> object:
        """The value that arrives at an input socket."""

        if socket.links:
            value = self.output(socket.links[0].from_socket)
        else:
            value = socket.default_value
        is_vector = socket.type in ("VECTOR", "RGBA")
        if is_vector and isinstance(value, (int, float)):
            return (value,) * 3
        if is_vector:
            return tuple(value)[:3]
        if not isinstance(value, (int, float)):
            return sum(tuple(value)[:3]) / 3.0
        return float(value)

    def output(self, socket: bpy.types.NodeSocket) -> object:
        node = socket.node
        kind = node.bl_idname
        inputs = node.inputs
        if kind == "ShaderNodeTexImage":
            pixel = self.images[node.name]
            return pixel[3] if socket.name == "Alpha" else pixel[:3]
        if kind == "ShaderNodeVertexColor":
            assert node.layer_name == "Native V4-8"
            return self.color[3] if socket.name == "Alpha" else self.color[:3]
        if kind == "ShaderNodeGroup":
            assert self.group is None
            result = next(
                entry
                for entry in node.node_tree.nodes
                if entry.bl_idname == "NodeGroupOutput"
            )
            self.group = node
            value = self.value(result.inputs[socket.name])
            self.group = None
            return value
        if kind == "NodeGroupInput":
            outer = self.group.inputs[socket.name]
            assert not outer.links
            return outer.default_value
        if kind in ("ShaderNodeValue", "ShaderNodeRGB"):
            return socket.default_value
        if kind == "ShaderNodeCameraData":
            assert socket.name == "View Distance"
            return self.distance
        if kind == "ShaderNodeAttribute" and node.attribute_type in (
            "OBJECT",
            "INSTANCER",
        ):
            # Blender reads 0 if an object does not have the property. For an
            # object that is not an instance, both types read the same.
            values = self.properties.get(node.attribute_name, (0.0,) * 4)
            return values[3] if socket.name == "Alpha" else values[:3]
        if (
            kind == "ShaderNodeAttribute"
            and node.attribute_name == NATIVE_NORMAL_SHORTNESS_ATTRIBUTE
        ):
            assert socket.name == "Factor"
            return self.shortness
        if kind == "ShaderNodeAttribute":
            assert node.attribute_name == NATIVE_BLEND_WEIGHTS_ATTRIBUTE
            if socket.name == "Alpha":
                return self.weights[3]
            return self.weights[:3]
        if kind == "ShaderNodeUVMap":
            return (*self.uv, 0.0)
        if kind == "ShaderNodeNewGeometry":
            if socket.name == "Normal":
                # Blender turns it to the side that is seen.
                side = 1.0 - 2.0 * self.backfacing
                return tuple(value * side for value in self.normal)
            assert socket.name == "Backfacing"
            return self.backfacing
        if kind == "ShaderNodeSeparateXYZ":
            index = list(node.outputs).index(socket)
            return self.value(inputs["Vector"])[index]
        if kind == "ShaderNodeSeparateColor":
            index = list(node.outputs).index(socket)
            return self.value(inputs["Color"])[index]
        if kind == "ShaderNodeCombineXYZ":
            return tuple(self.value(entry) for entry in inputs)
        if kind == "ShaderNodeGamma":
            exponent = self.value(inputs["Gamma"])
            return tuple(
                max(channel, 0.0) ** exponent
                for channel in self.value(inputs["Color"])
            )
        if kind == "ShaderNodeClamp":
            return min(max(self.value(inputs["Value"]), 0.0), 1.0)
        if kind == "ShaderNodeMix":
            sockets = {entry.identifier: entry for entry in inputs}
            factor = min(max(self.value(sockets["Factor_Float"]), 0.0), 1.0)
            return tuple(
                a + (b - a) * factor
                for a, b in zip(
                    self.value(sockets["A_Color"]),
                    self.value(sockets["B_Color"]),
                )
            )
        if kind == "ShaderNodeMath":
            left, right, third = (self.value(entry) for entry in inputs)
            return {
                "ADD": lambda: left + right,
                "SUBTRACT": lambda: left - right,
                "MULTIPLY": lambda: left * right,
                "MULTIPLY_ADD": lambda: left * right + third,
                "DIVIDE": lambda: left / right if right else 0.0,
                "FLOOR": lambda: float(math.floor(left)),
                "LESS_THAN": lambda: float(left < right),
                "GREATER_THAN": lambda: float(left > right),
                "COMPARE": lambda: float(abs(left - right) <= third),
            }[node.operation]()
        if kind == "ShaderNodeVectorMath":
            left, right = self.value(inputs[0]), self.value(inputs[1])
            if node.operation == "SCALE":
                factor = self.value(inputs["Scale"])
                return tuple(value * factor for value in left)
            if node.operation == "DOT_PRODUCT":
                return sum(a * b for a, b in zip(left, right))
            function = {
                "ADD": lambda a, b: a + b,
                "SUBTRACT": lambda a, b: a - b,
                "MULTIPLY": lambda a, b: a * b,
                "DIVIDE": lambda a, b: a / b if b else 0.0,
                "MINIMUM": min,
                "MAXIMUM": max,
            }[node.operation]
            return tuple(function(a, b) for a, b in zip(left, right))
        raise AssertionError(f"Unexpected node {kind}")


def _layer(index: int, operation: int, **changes: object) -> dict[str, object]:
    document: dict[str, object] = {
        "index": index,
        "kind": "texture",
        "operation": operation,
        "culling_mode": 0,
        "z_write": 1,
        "framebuffer_selector": 0 if operation in (_DOT3, _LMC2X) else 1,
        "alpha_test": 7,
        "alpha_reference": 0,
        "texture_enabled": 1,
        "color_source_mode": 0,
        "alpha_source_mode": 0,
        "coordinate_selector": 0,
        "alpha_scalar": 255,
        "fade_mode": 0,
        "pixel_format": "INDEX_8",
    }
    document.update(changes)
    return document


def _compose(
    layers: list[dict[str, object]],
    pixels: list[tuple[int, int]],
    *,
    vertex: tuple[int, int] | None = None,
    weights: tuple[int, int, int] = (0, 0, 0),
    backfacing: float = 0.0,
    zone_light: tuple[float, ...] | None = None,
    normal: tuple[float, float, float] = (0.0, 0.0, 1.0),
    normal_correction: tuple[float, ...] = (0.0, 0.0, 0.0, 1.0),
    shortness: float = 0.0,
    distance: float = 0.0,
) -> tuple[bpy.types.Material, float, float, float]:
    """Return the material, display color, opacity and filter.

    ``pixels`` holds each layer's gray and alpha byte, ``vertex`` the gray
    and alpha byte of the vertex color, and ``zone_light`` the gray light on
    the six sides of the object.
    """

    material = bpy.data.materials.new("Composition Check")
    nodes = material.node_tree.nodes
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    principled = nodes.new("ShaderNodeBsdfPrincipled")
    material.node_tree.links.new(
        principled.outputs["BSDF"], output.inputs["Surface"]
    )
    images = {}
    for layer, (gray, alpha) in zip(layers, pixels, strict=True):
        node = nodes.new("ShaderNodeTexImage")
        node.name = f"Native Texture Layer {layer['index']}"
        node.image = bpy.data.images.new("Composition Check", 1, 1)
        node["killzone_layer_index"] = layer["index"]
        linear = (gray / 255.0) ** NATIVE_DISPLAY_GAMMA
        images[node.name] = (linear, linear, linear, alpha / 255.0)
    material["killzone_core_local_token"] = _TOKEN
    material["killzone_layers_json"] = json.dumps(layers)
    mesh = bpy.data.meshes.new("Composition Check")
    mesh.materials.append(material)
    mesh["killzone_material_v4_8_presence_json"] = json.dumps(
        {_TOKEN: vertex is not None}
    )
    mesh["killzone_material_blend_weight_count_json"] = json.dumps(
        {_TOKEN: 3}
    )
    counts = enable_bounded_native_material_previews(
        (material,),
        (bpy.data.objects.new("Composition Check", mesh),),
        include_write=True,
        compose_layers=True,
        has_zone_light=zone_light is not None,
    )
    assert counts.get("composed") == 1, counts

    gray, alpha = vertex or (0, 0)
    evaluator = _Evaluator(
        images,
        (gray / 255.0,) * 3 + (alpha / 255.0,),
        tuple(weight / 128.0 for weight in weights) + (0.0,),
        (0.0, 0.0),
        backfacing,
        normal,
        {
            name: (value,) * 3 + (1.0,)
            for name, value in zip(
                NATIVE_ZONE_LIGHT_PROPERTIES, zone_light or ()
            )
        }
        | {NATIVE_LIGHT_NORMAL_PROPERTY: normal_correction},
        distance,
        shortness,
    )
    def encoded(value: float) -> float:
        return value ** (1.0 / NATIVE_DISPLAY_GAMMA)

    emission = nodes["Killzone Preview Emission"].inputs["Color"]
    color = encoded(evaluator.value(emission)[0])
    surface = output.inputs["Surface"].links[0].from_node
    opacity, through = 1.0, 0.0
    if surface.name == "Killzone Preview Surface Mix":
        opacity = evaluator.value(surface.inputs[0])
        through = 1.0 - opacity
    elif surface.name == "Killzone Preview Surface Add":
        assert material.surface_render_method == "BLENDED"
        opacity = 0.0
        # What a gray of 0.5 behind the surface adds to its light is the part
        # that shows through.
        filter_input = nodes["Killzone Preview Transparent"].inputs["Color"]
        shown = encoded(
            evaluator.value(filter_input)[0] * 0.5**NATIVE_DISPLAY_GAMMA
            + color**NATIVE_DISPLAY_GAMMA
        )
        through = (shown - color) / 0.5
    return material, color, opacity, through


def _near(actual: float, expected: float) -> None:
    assert abs(actual - expected) < 2.0e-3, (actual, expected)


def check_native_layer_composition() -> None:
    # Baked light multiplies by its alpha, where 128 is 1.0. Nothing is
    # added to it, and vertex colors tint the base.
    _, color, opacity, _ = _compose(
        [
            _layer(0, _WRITE, color_source_mode=1),
            _layer(1, _DOT3, color_source_mode=3, pixel_format="ALPHA_8"),
        ],
        [(200, 255), (255, 64)],
        vertex=(100, 128),
    )
    _near(color, 200 / 255 * 100 / 128 * 64 / 128)
    assert opacity == 1.0

    # Bright baked light is limited to 255.
    _, color, _, _ = _compose(
        [_layer(0, _WRITE), _layer(1, _DOT3)], [(200, 255), (255, 255)]
    )
    _near(color, 1.0)

    # Terrain: each layer covers by its weight times its texture's alpha.
    material, color, _, _ = _compose(
        [
            _layer(0, _WRITE),
            _layer(1, _ALPHAADD, alpha_source_mode=4),
            _layer(2, _ALPHAADD, alpha_source_mode=5),
            _layer(3, _DOT3),
        ],
        [(100, 255), (200, 255), (40, 128), (255, 96)],
        weights=(64, 32, 0),
    )
    expected = 100 / 255
    expected += (200 / 255 - expected) * 64 / 128
    expected += (40 / 255 - expected) * 32 / 128 * 128 / 255
    _near(color, expected * 96 / 128)
    assert material["killzone_shader_profile"] == "composed-native-layers"

    # Stored alpha: LIGHTMAPCOLOR2X mixes by what LIGHTMAPCOLOR left.
    _, color, _, _ = _compose(
        [
            _layer(0, _WRITE),
            _layer(1, _LMC),
            _layer(2, _LMC2X),
        ],
        [(100, 255), (0, 51), (250, 255)],
    )
    _near(color, (100 + (250 - 100) * 51 / 255) / 255)

    # ALPHASUB darkens where its texture is transparent.
    _, color, _, _ = _compose(
        [_layer(0, _WRITE), _layer(1, _ALPHASUB)], [(200, 255), (255, 102)]
    )
    _near(color, 200 / 255 * 102 / 255)

    # A layer that needs reflection coordinates is left out and named.
    material, color, _, _ = _compose(
        [
            _layer(0, _WRITE),
            _layer(1, _LMI, coordinate_selector=10),
            _layer(2, _DOT3),
        ],
        [(128, 255), (255, 255), (255, 128)],
    )
    _near(color, 128 / 255)
    assert material["killzone_shader_profile"] == (
        "composed-native-layers-incomplete"
    )
    assert json.loads(material["killzone_preview_skipped_layers_json"]) == [
        [1, "generated-coordinates"]
    ]

    # Single transparent layer; vertex alpha counts only if it is asked for.
    for source, expected in ((0, 128 / 255), (1, 128 / 255 * 0.5)):
        material, color, opacity, _ = _compose(
            [_layer(0, _ALPHAADD, z_write=0, alpha_source_mode=source)],
            [(90, 128)],
            vertex=(128, 64),
        )
        _near(color, 90 / 255)
        _near(opacity, expected)
        assert material.surface_render_method == "BLENDED"

    # Alpha test: 204 is the cut-off in the texture's own scale.
    for alpha, expected in ((190, 0.0), (205, 0.0), (206, 1.0), (255, 1.0)):
        _, _, opacity, _ = _compose(
            [_layer(0, _WRITE, alpha_test=4, alpha_reference=204)],
            [(90, alpha)],
        )
        assert opacity == expected, (alpha, opacity)

    # Foliage: the first layer only writes depth and alpha.
    material, color, opacity, _ = _compose(
        [
            _layer(0, _LMC, alpha_test=4, alpha_reference=204),
            _layer(1, _ALPHAADD, z_write=0),
        ],
        [(90, 230), (90, 230)],
    )
    _near(color, 90 / 255)
    _near(opacity, 230 / 255)
    assert material.surface_render_method == "DITHERED"

    # Baked light on see-through paint also dims what is behind it.
    _, color, opacity, _ = _compose(
        [_layer(0, _ALPHAADD), _layer(1, _DOT3)], [(200, 51), (255, 64)]
    )
    _near(opacity, 1.0 - 0.8 * 0.5)
    _near(color * opacity, 200 / 255 * 0.2 * 0.5)

    # Layers that only add light or only filter.
    _, color, opacity, through = _compose(
        [_layer(0, _MASKEDWRITE, z_write=0)], [(200, 128)]
    )
    _near(color, 200 / 255 * 128 / 255)
    assert opacity == 0.0
    _near(through, 1.0)
    _, color, _, through = _compose([_layer(0, _DOT3)], [(255, 32)])
    _near(color, 0.0)
    _near(through, 32 / 128)

    # A surface that only reflects is clear, as reflections are left out.
    material, color, opacity, through = _compose(
        [
            _layer(0, _LMC),
            _layer(1, _LMI, coordinate_selector=8, z_write=0),
        ],
        [(200, 128), (200, 128)],
    )
    _near(color, 0.0)
    assert opacity == 0.0
    _near(through, 1.0)
    assert material["killzone_preview_skipped_layers_json"] == (
        '[[1,"generated-coordinates"]]'
    )
    material, _, opacity, through = _compose(
        [_layer(0, _ALPHAADD, coordinate_selector=9)], [(200, 128)]
    )
    assert opacity == 0.0
    _near(through, 1.0)
    assert material["killzone_preview_layer_indices_json"] == "[]"

    # One layer for each side of a triangle.
    two_sided = [
        _layer(0, _WRITE, culling_mode=1),
        _layer(1, _WRITE, culling_mode=2),
    ]
    for backfacing, expected in ((0.0, 50), (1.0, 220)):
        material, color, opacity, _ = _compose(
            two_sided, [(50, 255), (220, 255)], backfacing=backfacing
        )
        _near(color, expected / 255)
        assert opacity == 1.0
        assert not material.use_backface_culling

    # Blender's own culling where only front sides are drawn.
    material, *_ = _compose(
        [_layer(0, _ALPHAADD, culling_mode=1)], [(90, 128)]
    )
    assert material.use_backface_culling


def check_native_zone_light() -> None:
    sides = (0.1, 0.2, 0.3, 0.4, 0.5, 0.9)
    # A surface that faces halfway between -X and +Y.
    normal = (-math.sqrt(0.5), math.sqrt(0.5), 0.0)
    facing = (0.1 + 0.4) / 2
    vertex = (192, 128)
    for source, features, backfacing, vertices, light in (
        (2, (False, False), 0.0, None, facing),
        # Both sides of a wall have the light of its front.
        (2, (False, False), 1.0, None, facing),
        # Light reaches this one from behind, too.
        (2, (False, True), 0.0, None, (0.3 + 0.7) / 2),
        (3, (False, False), 0.0, None, facing),
        (3, (False, False), 0.0, vertex, 1.5),
        (4, (False, False), 0.0, None, facing),
        (4, (False, False), 0.0, vertex, facing * 1.5),
        (5, (False, False), 0.0, None, 0.1),
        (0, (False, False), 0.0, vertex, 1.0),
    ):
        _, color, _, _ = _compose(
            [_layer(0, _WRITE, color_source_mode=source, vu_features=features)],
            [(150, 255)],
            vertex=vertices,
            backfacing=backfacing,
            zone_light=sides,
            normal=normal,
        )
        _near(color, 150 / 255 * light)

    # The game does not make the normals of static meshes one unit long, so
    # even the same light from all sides is darker than that. Here, the parts of
    # the normal are 24, 5, and 21.
    parts = (24, 5, 21)
    length = math.hypot(*(part - 15 for part in parts))
    _, color, _, _ = _compose(
        [_layer(0, _WRITE, color_source_mode=2)],
        [(150, 255)],
        zone_light=(0.8,) * 6,
        normal=tuple((part - 15) / length for part in parts),
        normal_correction=(-1 / 31, -1 / 31, -1 / 31, 30 / 31),
        shortness=1.0 - length / 15.0,
    )
    game = sum(((part - 15.5) / 15.5) ** 2 for part in parts)
    assert game < 0.95
    _near(color, 150 / 255 * 0.8 * game)

    # Standalone models have no place, so their light is 1.
    material, color, _, _ = _compose(
        [_layer(0, _WRITE, color_source_mode=2)], [(150, 255)]
    )
    _near(color, 150 / 255)
    assert "light-zone-brightness-shown-as-1" in json.loads(
        material["killzone_shader_unimplemented_state_json"]
    )

    # The light also colors a layer without a texture, where 128 is white.
    _, color, _, _ = _compose(
        [_layer(0, _WRITE, color_source_mode=5, texture_enabled=0)],
        [(0, 255)],
        zone_light=(0.8,) * 6,
    )
    _near(color, 0.8 * 128 / 255)


def check_native_fog() -> None:
    fog = native_fog_group()
    for name, value in (("Start", 10.0), ("End", 50.0), ("Strength", 1.0)):
        fog.nodes[name].outputs[0].default_value = value
    fog.nodes["Color"].outputs[0].default_value = (
        *((0.2**NATIVE_DISPLAY_GAMMA,) * 3),
        1.0,
    )
    paint = _layer(0, _WRITE)
    glass = _layer(0, _ALPHAADD, z_write=0)
    light = _layer(0, _MASKEDWRITE, z_write=0)
    shade = _layer(0, _DOT3)
    for distance, share in ((0.0, 0.0), (20.0, 0.25), (90.0, 1.0)):
        _, color, _, _ = _compose([paint], [(200, 255)], distance=distance)
        _near(color, 200 / 255 * (1 - share) + 0.2 * share)
        # Glass keeps its opacity: what is behind it has its own fog.
        _, color, opacity, _ = _compose(
            [glass], [(200, 51)], distance=distance
        )
        _near(color, 200 / 255 * (1 - share) + 0.2 * share)
        _near(opacity, 0.2)
        # Light and shade fade away in it.
        _, color, _, through = _compose(
            [light], [(200, 255)], distance=distance
        )
        _near(color, 200 / 255 * (1 - share))
        _near(through, 1.0)
        _, _, _, through = _compose([shade], [(255, 64)], distance=distance)
        _near(through, 1 - 0.5 * (1 - share))
        # Some layers are not affected.
        _, color, _, _ = _compose(
            [_layer(0, _WRITE, vu_features=(True, False))],
            [(200, 255)],
            distance=distance,
        )
        _near(color, 200 / 255)

    # A part of the sky that is ten times as large as in the game.
    material, *_ = _compose([paint], [(200, 255)])
    set_native_fog_distance_factor(material, 0.1)
    evaluator = _Evaluator(
        {}, (0,) * 4, (0,) * 4, (0.0, 0.0), 0.0, distance=200.0
    )
    node = next(
        node for node in material.node_tree.nodes if node.type == "GROUP"
    )
    _near(evaluator.output(node.outputs["Amount"]), 0.25)
    fog.nodes["Strength"].outputs[0].default_value = 0.0
    _near(evaluator.output(node.outputs["Amount"]), 0.0)


def check_affine_uv_transform() -> None:
    transform = (0.9, -0.2, 0.3, 1.1, -0.08, 0.05)
    material = bpy.data.materials.new("Affine UV Check")
    nodes = material.node_tree.nodes
    nodes.clear()
    image = nodes.new("ShaderNodeTexImage")
    route = _connect_layer_coordinates(
        nodes=nodes,
        links=material.node_tree.links,
        image_node=image,
        layer=SimpleNamespace(
            index=0,
            wrap_s=0,
            wrap_t=0,
            matrix_4x4=None,
            transform_6f=transform,
            coordinate_selector=0,
        ),
        node_y=0.0,
    )
    assert route == "connected-native-uv0-affine-transform6f"
    u, v = 0.3, 0.7
    evaluator = _Evaluator({}, (0,) * 4, (0,) * 4, (u, 1.0 - v), 0.0)
    x, y, _ = evaluator.value(image.inputs["Vector"])
    _near(x, 0.9 * u + 0.3 * v - 0.08)
    _near(1.0 - y, -0.2 * u + 1.1 * v + 0.05)
