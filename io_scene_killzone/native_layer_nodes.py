# SPDX-License-Identifier: GPL-3.0-or-later
"""Build Blender nodes for the layer steps of a native Material.

The console blends display-encoded bytes, so colors are taken back to that
encoding first, combined, and made linear again at the end. See
``core/native_layer_stack.py`` for where the equations come from.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import bpy

from .core.native_layer_stack import NativeLayerPlan, NativeLayerStep


NATIVE_BLEND_WEIGHTS_ATTRIBUTE = "Native Blend Weights"
NATIVE_COLOR_ATTRIBUTE = "Native V4-8"

# Custom properties of an object with the light at its place: a color for
# surfaces that face each way along the axes. 1.0 leaves a texture as it is.
NATIVE_ZONE_LIGHT_PROPERTIES = (
    "killzone_zone_light_neg_x",
    "killzone_zone_light_pos_x",
    "killzone_zone_light_neg_y",
    "killzone_zone_light_pos_y",
    "killzone_zone_light_neg_z",
    "killzone_zone_light_pos_z",
)
# The game's normals of static meshes are a little off. They are the right ones
# in the length that the disc has, times the last number, plus the first three.
NATIVE_LIGHT_NORMAL_PROPERTY = "killzone_zone_light_normal"
# How much shorter than 1 the disc's normal of a vertex is. Blender reads 0 on
# meshes that do not have it, such as skinned ones, whose normals are not.
NATIVE_NORMAL_SHORTNESS_ATTRIBUTE = "Native Normal Shortness"
NATIVE_ZONE_LIGHT_GROUP = "Killzone Zone Light"

NATIVE_FOG_GROUP = "Killzone Fog"

# A node output, or a number that is the same everywhere.
Value = bpy.types.NodeSocket | float

_ONE_BYTE = 128.0
# How bright, display-encoded, it is behind a surface that adds light, where the
# result is exact. Over the skies of eight levels, this gives the least error.
_FITTED_BACKGROUND = 0.5
_X_SHIFT = 900.0
_NODE_MARK = "killzone_composition"


@dataclass(frozen=True, slots=True)
class NativeComposition:
    """What the material output needs.

    ``color`` is linear. ``opacity`` is None if nothing shows through.
    ``filter_color`` is set instead for materials that only change what is
    behind them: that is multiplied by it, and ``color`` is added.
    """

    color: bpy.types.NodeSocket
    opacity: bpy.types.NodeSocket | None
    filter_color: bpy.types.NodeSocket | None


class _Graph:
    """Small arithmetic layer that leaves out nodes for constants."""

    def __init__(
        self,
        nodes: bpy.types.Nodes,
        links: bpy.types.NodeLinks,
    ) -> None:
        self.nodes = nodes
        self.links = links
        self.prefix = "Native Composition"
        self.x = 0.0
        self.y = 0.0
        self._shared: dict[str, bpy.types.NodeSocket] = {}

    def begin(self, prefix: str, x: float, y: float) -> None:
        self.prefix = prefix
        self.x = x
        self.y = y

    def _new(self, node_type: str, name: str) -> bpy.types.Node:
        node = self.nodes.new(node_type)
        node[_NODE_MARK] = True
        node.name = f"{self.prefix} {name}"
        node.label = name
        node.location = (self.x, self.y)
        node.hide = True
        self.x += 170.0
        return node

    def _set(self, socket: bpy.types.NodeSocket, value: Value) -> None:
        if isinstance(value, bpy.types.NodeSocket):
            self.links.new(value, socket)
        else:
            socket.default_value = value

    def shared(
        self,
        key: str,
        build: Callable[[], bpy.types.NodeSocket],
    ) -> bpy.types.NodeSocket:
        if key not in self._shared:
            self._shared[key] = build()
        return self._shared[key]

    def add(
        self,
        node_type: str,
        name: str,
        location: tuple[float, float],
    ) -> bpy.types.Node:
        """Create a node that several layers share."""

        node = self.nodes.new(node_type)
        node[_NODE_MARK] = True
        node.name = node.label = name
        node.location = location
        return node

    def group(
        self, name: str, group: bpy.types.NodeTree, location: tuple[float, float]
    ) -> bpy.types.Node:
        node = self.add("ShaderNodeGroup", name, location)
        node.node_tree = group
        return node

    # Numbers.

    def math(self, operation: str, name: str, *values: Value) -> Value:
        node = self._new("ShaderNodeMath", name)
        node.operation = operation
        for socket, value in zip(node.inputs, values):
            self._set(socket, value)
        return node.outputs["Value"]

    def multiply(self, left: Value, right: Value, name: str) -> Value:
        numbers = [v for v in (left, right) if isinstance(v, float)]
        if len(numbers) == 2:
            return numbers[0] * numbers[1]
        if 0.0 in numbers:
            return 0.0
        if numbers == [1.0]:
            return right if isinstance(left, float) else left
        return self.math("MULTIPLY", name, left, right)

    def invert(self, value: Value, name: str) -> Value:
        if isinstance(value, float):
            return 1.0 - value
        return self.math("SUBTRACT", name, 1.0, value)

    def limit(self, value: Value, name: str) -> Value:
        if isinstance(value, float):
            return min(max(value, 0.0), 1.0)
        node = self._new("ShaderNodeClamp", name)
        self.links.new(value, node.inputs["Value"])
        return node.outputs["Result"]

    # Colors.

    def gray(self, value: Value) -> bpy.types.NodeSocket:
        node = self._new("ShaderNodeCombineXYZ", "Gray")
        for socket in node.inputs:
            self._set(socket, value)
        return node.outputs["Vector"]

    def vector(
        self,
        operation: str,
        name: str,
        left: bpy.types.NodeSocket,
        right: bpy.types.NodeSocket | tuple[float, float, float],
    ) -> bpy.types.NodeSocket:
        node = self._new("ShaderNodeVectorMath", name)
        node.operation = operation
        self.links.new(left, node.inputs[0])
        if isinstance(right, tuple):
            node.inputs[1].default_value = right
        else:
            self.links.new(right, node.inputs[1])
        return node.outputs["Vector"]

    def scale(
        self,
        color: bpy.types.NodeSocket,
        factor: Value,
        name: str,
    ) -> bpy.types.NodeSocket:
        if factor == 1.0:
            return color
        node = self._new("ShaderNodeVectorMath", name)
        node.operation = "SCALE"
        self.links.new(color, node.inputs[0])
        self._set(node.inputs["Scale"], factor)
        return node.outputs["Vector"]

    def at_most_one(
        self,
        color: bpy.types.NodeSocket,
    ) -> bpy.types.NodeSocket:
        return self.vector("MINIMUM", "Limit To 255", color, (1.0, 1.0, 1.0))

    def at_least_zero(
        self,
        color: bpy.types.NodeSocket,
    ) -> bpy.types.NodeSocket:
        return self.vector("MAXIMUM", "Limit To 0", color, (0.0, 0.0, 0.0))

    def gamma(
        self,
        color: bpy.types.NodeSocket,
        exponent: float,
        name: str,
    ) -> bpy.types.NodeSocket:
        node = self._new("ShaderNodeGamma", name)
        self.links.new(color, node.inputs["Color"])
        node.inputs["Gamma"].default_value = exponent
        return node.outputs["Color"]

    def mix(
        self,
        below: bpy.types.NodeSocket,
        above: bpy.types.NodeSocket,
        amount: Value,
        name: str,
    ) -> bpy.types.NodeSocket:
        if amount == 1.0:
            return above
        node = self._new("ShaderNodeMix", name)
        node.data_type = "RGBA"
        node.blend_type = "MIX"
        node.clamp_factor = True
        sockets = {socket.identifier: socket for socket in node.inputs}
        self._set(sockets["Factor_Float"], amount)
        self.links.new(below, sockets["A_Color"])
        self.links.new(above, sockets["B_Color"])
        return next(
            socket
            for socket in node.outputs
            if socket.identifier == "Result_Color"
        )


@dataclass(slots=True)
class _State:
    """The picture so far: ``color + behind * through``."""

    color: bpy.types.NodeSocket | None = None
    through: Value = 1.0
    stored: Value = 1.0
    painted: bool = False
    # Color and alpha of the only layer so far, before they were multiplied.
    single: tuple[bpy.types.NodeSocket, Value] | None = None


def _vertex_color(graph: _Graph) -> bpy.types.Node:
    def build() -> bpy.types.NodeSocket:
        node = graph.add(
            "ShaderNodeVertexColor", "Native Vertex Color", (-820.0, 320.0)
        )
        node.layer_name = NATIVE_COLOR_ATTRIBUTE
        return node.outputs["Color"]

    return graph.shared("vertex", build).node


def _light(graph: _Graph) -> bpy.types.NodeSocket:
    def build() -> bpy.types.NodeSocket:
        node = graph.add(
            "ShaderNodeVectorMath", "Native Vertex Light", (-620.0, 320.0)
        )
        node.operation = "SCALE"
        node.inputs["Scale"].default_value = 255.0 / _ONE_BYTE
        graph.links.new(
            _vertex_color(graph).outputs["Color"], node.inputs[0]
        )
        return node.outputs["Vector"]

    return graph.shared("light", build)


def _new_group(name: str, outputs: Mapping[str, str]) -> bpy.types.NodeTree:
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    for output, socket_type in outputs.items():
        group.interface.new_socket(
            output, in_out="OUTPUT", socket_type=socket_type
        )
    return group


def _group_output(
    graph: _Graph, values: Sequence[bpy.types.NodeSocket]
) -> None:
    node = graph.add("NodeGroupOutput", "Output", (graph.x, 0.0))
    for socket, value in zip(node.inputs, values):
        graph.links.new(value, socket)


def native_zone_light_group() -> bpy.types.NodeTree:
    """The light on a surface from the custom properties of its object.

    Each axis counts by the square of that part of the normal, with the color
    of the side that the surface faces.
    """

    group = bpy.data.node_groups.get(NATIVE_ZONE_LIGHT_GROUP)
    if group is not None:
        return group
    group = _new_group(
        NATIVE_ZONE_LIGHT_GROUP,
        {
            "Light": "NodeSocketVector",
            "Light From Both Sides": "NodeSocketVector",
            "Light From -X": "NodeSocketVector",
        },
    )
    graph = _Graph(group.nodes, group.links)

    def property_node(name: str, label: str, y: float) -> bpy.types.Node:
        node = graph.add("ShaderNodeAttribute", label, (-1000.0, y))
        # From the instance if it has it, as each clump of grass does.
        # Otherwise, Blender takes the property of the object.
        node.attribute_type = "INSTANCER"
        node.attribute_name = name
        return node

    sides = [
        property_node(name, label, -160.0 * index).outputs["Vector"]
        for index, (name, label) in enumerate(
            zip(
                NATIVE_ZONE_LIGHT_PROPERTIES,
                (
                    "Facing -X",
                    "Facing +X",
                    "Facing -Y",
                    "Facing +Y",
                    "Facing -Z",
                    "Facing +Z",
                ),
            )
        )
    ]

    graph.begin("Zone Light", -1000.0, 300.0)
    geometry = graph.add(
        "ShaderNodeNewGeometry", "Geometry", (-1200.0, 300.0)
    )
    offset = property_node(
        NATIVE_LIGHT_NORMAL_PROPERTY, "Normal Correction", 460.0
    )
    # Blender turns the normal of a back side around, and the game does not.
    turned = graph.scale(
        geometry.outputs["Normal"],
        graph.math(
            "MULTIPLY_ADD",
            "Side",
            geometry.outputs["Backfacing"],
            -2.0,
            1.0,
        ),
        "Front Normal",
    )
    shortness = graph.add(
        "ShaderNodeAttribute", "Normal Shortness", (-1000.0, 640.0)
    )
    shortness.attribute_type = "GEOMETRY"
    shortness.attribute_name = NATIVE_NORMAL_SHORTNESS_ATTRIBUTE
    length = graph.multiply(
        offset.outputs["Alpha"],
        graph.invert(shortness.outputs["Factor"], "Stored Length"),
        "Length In The Game",
    )
    normal = graph.vector(
        "ADD",
        "Game Normal",
        graph.scale(turned, length, "Shorter Normal"),
        offset.outputs["Vector"],
    )

    graph.begin("Zone Light", -300.0, 300.0)
    positive = graph.at_least_zero(normal)
    negative = graph.vector(
        "MINIMUM", "Negative Part", normal, (0.0, 0.0, 0.0)
    )
    parts = []
    for name, value in (("Negative", negative), ("Positive", positive)):
        square = graph.vector("MULTIPLY", f"{name} Square", value, value)
        node = graph._new("ShaderNodeSeparateXYZ", f"{name} Parts")
        graph.links.new(square, node.inputs["Vector"])
        parts.append(node.outputs)

    def mixed(colors_and_parts, y: float) -> bpy.types.NodeSocket:
        graph.begin("Zone Light", 600.0, y)
        total = None
        for color, part in colors_and_parts:
            share = graph.scale(color, part, "Share")
            total = (
                share
                if total is None
                else graph.vector("ADD", "Sum", total, share)
            )
        return total

    light = mixed(
        [
            (sides[axis * 2 + side], parts[side][axis])
            for axis in range(3)
            for side in range(2)
        ],
        0.0,
    )
    pairs = []
    for axis in range(3):
        graph.begin("Zone Light", 0.0, -300.0 - 60.0 * axis)
        pairs.append(
            (
                graph.at_most_one(
                    graph.vector(
                        "ADD",
                        "Both Sides",
                        sides[axis * 2],
                        sides[axis * 2 + 1],
                    )
                ),
                graph.math(
                    "ADD",
                    "Either Part",
                    parts[0][axis],
                    parts[1][axis],
                ),
            )
        )
    both = mixed(pairs, -300.0)
    _group_output(graph, (light, both, sides[0]))
    return group


def native_fog_group() -> bpy.types.NodeTree:
    """How much fog is in front of a surface, and its color.

    All materials share this group, so that one change reaches them all.
    ``Strength`` is 0 at first: the fog of a level hides most of it from a
    camera that looks at the whole. ``Distance Factor`` is for what an import
    made larger than it is in the game.
    """

    group = bpy.data.node_groups.get(NATIVE_FOG_GROUP)
    if group is not None:
        return group
    group = _new_group(
        NATIVE_FOG_GROUP,
        {"Amount": "NodeSocketFloat", "Color": "NodeSocketColor"},
    )
    group.interface.new_socket(
        "Distance Factor", in_out="INPUT", socket_type="NodeSocketFloat"
    ).default_value = 1.0
    graph = _Graph(group.nodes, group.links)
    values = {}
    for index, (name, value) in enumerate(
        (("Start", 0.0), ("End", 80.0), ("Strength", 0.0))
    ):
        node = graph.add("ShaderNodeValue", name, (-400.0, -120.0 * index))
        node.outputs[0].default_value = value
        values[name] = node.outputs[0]
    color = graph.add("ShaderNodeRGB", "Color", (-400.0, -400.0))
    color.outputs[0].default_value = (0.5, 0.5, 0.5, 1.0)
    camera = graph.add("ShaderNodeCameraData", "Camera", (-600.0, 200.0))
    factor = graph.add("NodeGroupInput", "Input", (-600.0, 60.0))
    graph.begin("Fog", -400.0, 200.0)
    distance = graph.math(
        "MULTIPLY",
        "Distance In The Game",
        camera.outputs["View Distance"],
        factor.outputs["Distance Factor"],
    )
    amount = graph.limit(
        graph.math(
            "DIVIDE",
            "Part Of The Way",
            graph.math(
                "SUBTRACT",
                "Behind Start",
                distance,
                values["Start"],
            ),
            graph.math("SUBTRACT", "Length", values["End"], values["Start"]),
        ),
        "Limit",
    )
    _group_output(
        graph,
        (
            graph.multiply(amount, values["Strength"], "Amount"),
            color.outputs[0],
        ),
    )
    return group


def set_native_fog_distance_factor(
    material: bpy.types.Material, factor: float
) -> None:
    """Say how much nearer a surface is in the game than in Blender."""

    for node in material.node_tree.nodes:
        if node.type == "GROUP" and node.node_tree is not None:
            socket = node.inputs.get("Distance Factor")
            if socket is not None:
                socket.default_value = factor


def _zone_light(graph: _Graph, kind: str) -> bpy.types.NodeSocket:
    def build() -> bpy.types.NodeSocket:
        return graph.group(
            NATIVE_ZONE_LIGHT_GROUP,
            native_zone_light_group(),
            (-620.0, 440.0),
        ).outputs[0]

    outputs = graph.shared("zone light", build).node.outputs
    return outputs[("facing", "both-sides", "single").index(kind)]


def _facing(graph: _Graph) -> bpy.types.NodeSocket:
    """1 where the surface faces the camera, 0 at its edges."""

    def build() -> bpy.types.NodeSocket:
        geometry = graph.add(
            "ShaderNodeNewGeometry", "Native Facing Geometry", (-820.0, 520.0)
        )
        dot = graph.add(
            "ShaderNodeVectorMath", "Native Facing Dot", (-620.0, 520.0)
        )
        dot.operation = "DOT_PRODUCT"
        graph.links.new(geometry.outputs["Incoming"], dot.inputs[0])
        graph.links.new(geometry.outputs["Normal"], dot.inputs[1])
        absolute = graph.add(
            "ShaderNodeMath", "Native Facing", (-450.0, 520.0)
        )
        absolute.operation = "ABSOLUTE"
        graph.links.new(dot.outputs["Value"], absolute.inputs[0])
        return absolute.outputs["Value"]

    return graph.shared("facing", build)


def _backfacing(graph: _Graph) -> bpy.types.NodeSocket:
    def build() -> bpy.types.NodeSocket:
        geometry = graph.add(
            "ShaderNodeNewGeometry", "Native Side Geometry", (-820.0, 660.0)
        )
        return geometry.outputs["Backfacing"]

    return graph.shared("backfacing", build)


def _weight(graph: _Graph, index: int) -> bpy.types.NodeSocket:
    def build_attribute() -> bpy.types.NodeSocket:
        node = graph.add(
            "ShaderNodeAttribute", "Native Blend Weights", (-820.0, 820.0)
        )
        node.attribute_type = "GEOMETRY"
        node.attribute_name = NATIVE_BLEND_WEIGHTS_ATTRIBUTE
        return node.outputs["Color"]

    color = graph.shared("weights", build_attribute)
    if index == 3:
        return color.node.outputs["Alpha"]

    def build_channels() -> bpy.types.NodeSocket:
        node = graph.add(
            "ShaderNodeSeparateColor",
            "Native Blend Weight Channels",
            (-620.0, 820.0),
        )
        graph.links.new(color, node.inputs["Color"])
        return node.outputs[0]

    return graph.shared("weight channels", build_channels).node.outputs[index]


def _alpha_source(graph: _Graph, step: NativeLayerStep) -> Value:
    source = step.alpha_source
    if source == "one":
        return 1.0
    if source == "vertex":
        return graph.multiply(
            _vertex_color(graph).outputs["Alpha"],
            255.0 / _ONE_BYTE,
            "Vertex Alpha",
        )
    if source == "facing":
        return _facing(graph)
    if source == "edge":
        return graph.invert(_facing(graph), "Edge")
    return _weight(graph, int(source.removeprefix("weight")))


def _alpha(
    graph: _Graph,
    step: NativeLayerStep,
    image: bpy.types.Node | None,
    inverted_image: bool,
) -> tuple[Value, Value]:
    """Return the layer's alpha with and without that of its texture."""

    alpha = graph.multiply(
        _alpha_source(graph, step), step.alpha_scale, "Layer Alpha"
    )
    own = alpha
    if step.texture_alpha == "none" or image is None:
        return alpha, own
    if step.texture_alpha == "zero":
        return 0.0, own
    texture: Value = image.outputs["Alpha"]
    if step.texture_alpha == "inverted" and not inverted_image:
        texture = graph.invert(texture, "Inverted Texture Alpha")
    alpha = graph.multiply(alpha, texture, "Alpha")
    if step.texture_alpha == "double":
        alpha = graph.multiply(alpha, 255.0 / _ONE_BYTE, "Alpha Scale")
    return alpha, own


def _alpha_test(
    graph: _Graph,
    step: NativeLayerStep,
    alpha: Value,
) -> Value:
    """1 where the layer's pixel is kept.

    The console compares bytes, in which an opaque texel is 127, with half
    of the stored reference.
    """

    if step.alpha_test == 7:
        return 1.0
    if step.alpha_test == 0:
        return 0.0
    reference = float(step.alpha_reference >> 1)
    byte = graph.math(
        "FLOOR",
        "Alpha Byte",
        graph.multiply(
            alpha,
            127.5 if step.texture_alpha == "full" else _ONE_BYTE,
            "Alpha To Byte",
        ),
    )
    if step.alpha_test == 1:
        return graph.math("LESS_THAN", "Alpha Test <", byte, reference)
    if step.alpha_test == 3:
        return graph.math(
            "LESS_THAN", "Alpha Test <=", byte, reference + 0.5
        )
    if step.alpha_test == 4:
        return graph.math(
            "GREATER_THAN", "Alpha Test >", byte, reference + 0.5
        )
    if step.alpha_test == 6:
        return graph.math(
            "GREATER_THAN", "Alpha Test >=", byte, reference - 0.5
        )
    equal = graph.math("COMPARE", "Alpha Test =", byte, reference, 0.1)
    if step.alpha_test == 5:
        return graph.invert(equal, "Alpha Test Not Equal")
    return equal


def _step_color(
    graph: _Graph,
    step: NativeLayerStep,
    image: bpy.types.Node | None,
    display_gamma: float,
) -> bpy.types.NodeSocket:
    """Texture times light, at most 1, in display encoding."""

    light = None
    if step.zone_light:
        light = _zone_light(graph, step.zone_light)
        if step.uses_vertex_color:
            light = graph.vector(
                "MULTIPLY", "Vertex Zone Light", light, _light(graph)
            )
    elif image is None and step.uses_vertex_color:
        return _vertex_color(graph).outputs["Color"]
    elif step.uses_vertex_color:
        light = _light(graph)

    if image is None:
        if light is None:
            return graph.gray(_ONE_BYTE / 255.0)
        return graph.at_most_one(
            graph.scale(light, _ONE_BYTE / 255.0, "Light As Color")
        )
    color = graph.gamma(
        image.outputs["Color"], 1.0 / display_gamma, "Display Encoding"
    )
    if light is not None:
        color = graph.at_most_one(
            graph.vector("MULTIPLY", "Light", color, light)
        )
    return color


def _fog(
    graph: _Graph,
) -> tuple[bpy.types.NodeSocket, bpy.types.NodeSocket]:
    node = graph.group(NATIVE_FOG_GROUP, native_fog_group(), (graph.x, 300.0))
    return node.outputs["Amount"], node.outputs["Color"]


def _apply(
    graph: _Graph,
    state: _State,
    step: NativeLayerStep,
    image: bpy.types.Node | None,
    *,
    inverted_image: bool,
    display_gamma: float,
) -> None:
    alpha: Value = 1.0
    own_alpha: Value = 1.0
    if step.reads_alpha or step.dims_color:
        alpha, own_alpha = _alpha(graph, step, image, inverted_image)
    kept = _alpha_test(graph, step, alpha)
    if step.side != "both":
        back = _backfacing(graph)
        side = (
            back if step.side == "back" else graph.invert(back, "Front Side")
        )
        kept = graph.multiply(kept, side, "Side")

    amount: Value = 1.0
    if step.amount == "stored":
        amount = state.stored
    elif step.amount == "alpha":
        amount = alpha

    if step.action in ("paint", "add", "subtract"):
        color = _step_color(graph, step, image, display_gamma)
        if step.dims_color:
            color = graph.scale(color, own_alpha, "Dimmed Color")
        strength = graph.multiply(amount, kept, "Strength")
        if step.action == "paint":
            if step.alpha_source == "vertex":
                # The only source of alpha that can go above 1.
                strength = graph.limit(strength, "Limit Strength")
            _paint(graph, state, color, strength)
        else:
            added = graph.scale(color, strength, "Layer Light")
            _add(graph, state, added, subtract=step.action == "subtract")
    elif step.action in ("multiply", "fade"):
        factor = (
            graph.invert(amount, "Remaining")
            if step.action == "fade"
            else amount
        )
        if kept != 1.0:
            # Where the layer draws nothing, the factor is 1.
            factor = graph.invert(
                graph.multiply(
                    graph.invert(factor, "Change"), kept, "Kept Change"
                ),
                "Kept Factor",
            )
        _multiply(graph, state, factor)

    if step.stores_alpha:
        state.stored = (
            alpha
            if kept == 1.0
            else graph.math(
                "ADD",
                "Stored Alpha",
                graph.multiply(alpha, kept, "New Stored Alpha"),
                graph.multiply(
                    state.stored,
                    graph.invert(kept, "Not Kept"),
                    "Old Stored Alpha",
                ),
            )
        )


def _premultiplied(graph: _Graph, state: _State) -> None:
    """Give up the separate color and alpha of a single layer."""

    if state.single is not None:
        color, alpha = state.single
        state.color = graph.scale(color, alpha, "Covered Color")
        state.single = None


def _paint(
    graph: _Graph,
    state: _State,
    color: bpy.types.NodeSocket,
    alpha: Value,
) -> None:
    if alpha == 0.0:
        return
    state.painted = True
    if alpha == 1.0:
        state.color, state.through, state.single = color, 0.0, None
        return
    if state.color is None and state.single is None and state.through == 1.0:
        state.single = (color, alpha)
        state.through = graph.invert(alpha, "Transparency")
        return
    if state.through == 0.0:
        state.color = graph.mix(state.color, color, alpha, "Layer Mix")
        return
    _premultiplied(graph, state)
    remaining = graph.invert(alpha, "Remaining")
    above = graph.scale(color, alpha, "Covered Color")
    state.color = (
        above
        if state.color is None
        else graph.vector(
            "ADD",
            "Layer Over",
            graph.scale(state.color, remaining, "Color Below"),
            above,
        )
    )
    state.through = graph.multiply(state.through, remaining, "Transparency")


def _add(
    graph: _Graph,
    state: _State,
    color: bpy.types.NodeSocket,
    *,
    subtract: bool,
) -> None:
    _premultiplied(graph, state)
    if state.color is None:
        # Taking light away from what is behind cannot be shown.
        state.color = None if subtract else color
        return
    if subtract:
        state.color = graph.at_least_zero(
            graph.vector("SUBTRACT", "Taken Light", state.color, color)
        )
    else:
        state.color = graph.at_most_one(
            graph.vector("ADD", "Added Light", state.color, color)
        )


def _multiply(graph: _Graph, state: _State, factor: Value) -> None:
    if factor == 1.0:
        return
    _premultiplied(graph, state)
    if state.color is not None:
        state.color = graph.at_most_one(
            graph.scale(state.color, factor, "Layer Factor")
        )
    state.through = graph.multiply(state.through, factor, "Transparency")


def _fitted_light(
    graph: _Graph,
    light: bpy.types.NodeSocket,
    through: Value,
    display_gamma: float,
) -> NativeComposition:
    """Fit the way that the console adds light to the way that Blender does.

    The console calculates ``behind * through + light`` with display-encoded
    colors. Blender uses linear ones, which makes a glow much too weak. The
    filter makes up for that. The result is exact where it is black behind the
    surface, or as bright as ``_FITTED_BACKGROUND``.
    """

    linear_light = graph.gamma(light, display_gamma, "Linear Light")
    fitted = graph.vector(
        "ADD",
        "Fitted Result",
        light,
        graph.gray(
            graph.multiply(through, _FITTED_BACKGROUND, "Fitted Background")
        ),
    )
    filter_color = graph.scale(
        graph.vector(
            "SUBTRACT",
            "Fitted Share",
            graph.gamma(fitted, display_gamma, "Linear Fitted Result"),
            linear_light,
        ),
        _FITTED_BACKGROUND**-display_gamma,
        "Linear Filter",
    )
    return NativeComposition(linear_light, None, filter_color)


def build_native_composition(
    *,
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    plan: NativeLayerPlan,
    images: Mapping[int, bpy.types.Node],
    inverted_images: frozenset[int],
    display_gamma: float,
) -> NativeComposition | None:
    """Create the nodes for ``plan``; None if they would show nothing."""

    for node in [node for node in nodes if node.get(_NODE_MARK)]:
        nodes.remove(node)
    graph = _Graph(nodes, links)
    state = _State()
    for step in plan.steps:
        graph.begin(
            f"Native Layer {step.index}", -200.0, -300.0 * step.index
        )
        _apply(
            graph,
            state,
            step,
            images.get(step.index) if step.uses_texture else None,
            inverted_image=step.index in inverted_images,
            display_gamma=display_gamma,
        )

    graph.begin(
        "Native Composition",
        _X_SHIFT,
        -300.0 * max((step.index for step in plan.steps), default=0),
    )
    opacity: Value = 1.0
    if state.painted:
        if state.single is not None:
            color, opacity = state.single
        else:
            color = state.color
            if state.through != 0.0:
                opacity = graph.limit(
                    graph.invert(state.through, "Opacity"), "Limit Opacity"
                )
                color = graph.at_most_one(
                    graph.vector(
                        "DIVIDE",
                        "Color Without Opacity",
                        color,
                        graph.gray(opacity),
                    )
                )
        if color is None:
            return None
        if plan.has_fog:
            fog, fog_color = _fog(graph)
            fog_color = graph.gamma(
                fog_color, 1.0 / display_gamma, "Fog Display Encoding"
            )
            color = graph.mix(color, fog_color, fog, "Fog")
        return NativeComposition(
            color=graph.gamma(color, display_gamma, "Linear Color"),
            opacity=(
                opacity
                if isinstance(opacity, bpy.types.NodeSocket)
                else None
                if opacity == 1.0
                else graph.math("ADD", "Opacity", opacity, 0.0)
            ),
            filter_color=None,
        )

    color = state.color if state.color is not None else graph.gray(0.0)
    through = state.through
    if plan.has_fog:
        # Fog in front hides what the layers change, and adds nothing: it is
        # in front of what is behind them, too.
        fog, _ = _fog(graph)
        clear = graph.invert(fog, "Without Fog")
        if state.color is not None:
            color = graph.scale(color, clear, "Light Through Fog")
        if through != 1.0:
            through = graph.invert(
                graph.multiply(
                    graph.invert(through, "Taken"), clear, "Taken Through Fog"
                ),
                "Filter Through Fog",
            )
    if state.color is not None:
        return _fitted_light(graph, color, through, display_gamma)
    # A filter needs no fit: it is the same with both encodings.
    return NativeComposition(
        color=graph.gamma(color, display_gamma, "Linear Color"),
        opacity=None,
        filter_color=graph.gamma(
            graph.gray(through), display_gamma, "Linear Filter"
        ),
    )
