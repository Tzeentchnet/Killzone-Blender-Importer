# SPDX-License-Identifier: GPL-3.0-or-later
"""Decide how the ordered layers of a native Material combine.

The game draws every layer over the result of the one before. This module
turns the serialized layer settings into a short list of steps that a
renderer can follow without knowing the console. It does not import Blender,
so the rules can be tested on their own.

The equations come from the game's executable (``SCUS-97402``):
``0x00152800`` turns an operation into a blend equation, ``0x00153D28``
chooses the vertex programs for light and alpha. All colors are display
encoded, and an alpha of 1.0 is the console's byte 128.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace


_WRITE = 0
_MUL2X = 1
_ALPHABLEND = 2
_ALPHAMUL = 3
_ALPHAMUL2X = 4
_ALPHAADD = 5
_ALPHASUB = 6
_WRITEMASK = 7
_MASKEDWRITE = 8
_MASKEDADD = 9
_MASKEDSUB = 10
_LIGHTMAPCOLOR = 11
_LIGHTMAPCOLOR2X = 12
_LIGHTMAPINTENSITY = 13
_LIGHTMAPINTENSITY2X = 14
_GLOW = 15
_LAYERBUMPEMBOSS = 16
_LAYERBUMPEMBOSSINV = 17
_LAYERBUMPDOT3 = 18
_PROJECTIVESHADOW = 19
_STENCILSHADOW = 20

_ACTIONS = {
    _WRITE: "paint",
    _ALPHAADD: "paint",
    _LIGHTMAPCOLOR2X: "paint",
    _ALPHAMUL: "add",
    _MASKEDWRITE: "add",
    _LIGHTMAPINTENSITY: "add",
    _ALPHAMUL2X: "subtract",
    _MASKEDADD: "subtract",
    _LIGHTMAPINTENSITY2X: "subtract",
    _MUL2X: "multiply",
    _ALPHABLEND: "multiply",
    _WRITEMASK: "multiply",
    _GLOW: "multiply",
    _LAYERBUMPEMBOSS: "multiply",
    _LAYERBUMPDOT3: "multiply",
    _ALPHASUB: "fade",
    _MASKEDSUB: "fade",
    _LAYERBUMPEMBOSSINV: "fade",
    _LIGHTMAPCOLOR: "store",
    _PROJECTIVESHADOW: "store",
}
# These use only the texture's alpha, and there 128 means 1.0.
_ONLY_ALPHA = {_ALPHABLEND, _WRITEMASK, _LAYERBUMPEMBOSS, _LAYERBUMPDOT3}
# These ignore the layer's own alpha and fade.
_IGNORES_LAYER_ALPHA = {_WRITEMASK, _LAYERBUMPDOT3}
_USES_STORED_ALPHA = {
    _LIGHTMAPCOLOR2X,
    _LIGHTMAPINTENSITY,
    _LIGHTMAPINTENSITY2X,
}
_INVERTED_TEXTURE_ALPHA = {_ALPHASUB, _LAYERBUMPEMBOSSINV}
_ALPHA_TEST_ALWAYS = 7
_ALPHA_SOURCES = {
    0: "one",
    1: "vertex",
    2: "facing",
    3: "edge",
    4: "weight0",
    5: "weight1",
    6: "weight2",
    7: "weight3",
}
_REQUIRED_FIELDS = (
    "index",
    "kind",
    "operation",
    "culling_mode",
    "z_write",
    "framebuffer_selector",
    "alpha_test",
    "alpha_reference",
    "texture_enabled",
    "color_source_mode",
    "alpha_source_mode",
    "coordinate_selector",
    "alpha_scalar",
    "fade_mode",
)


@dataclass(frozen=True, slots=True)
class NativeLayerStep:
    """One layer, reduced to what it does to the color below it.

    ``action`` is one of:

    - ``paint``: ``C + (S - C) * amount``
    - ``add`` / ``subtract``: ``C + S * amount`` / ``C - S * amount``
    - ``multiply``: ``C * amount``
    - ``fade``: ``C * (1 - amount)``
    - ``store``: ``C``; only the stored alpha changes

    ``amount`` says where the factor comes from: ``full`` is 1.0, ``alpha``
    this layer's alpha, and ``stored`` the alpha that an earlier layer left
    in the frame buffer.

    ``zone_light`` says how the light of the object's place reaches it:

    - empty: not at all
    - ``facing``: by the side that the surface faces
    - ``both-sides``: the same, with the light of the opposite side added
    - ``single``: one color for the whole object, that of the side facing -X
    """

    index: int
    action: str
    amount: str
    uses_texture: bool
    uses_vertex_color: bool
    zone_light: str
    alpha_source: str
    alpha_scale: float
    texture_alpha: str
    dims_color: bool
    stores_alpha: bool
    writes_depth: bool
    alpha_test: int
    alpha_reference: int
    side: str

    @property
    def reads_alpha(self) -> bool:
        return (
            self.amount == "alpha"
            or self.stores_alpha
            or self.alpha_test != _ALPHA_TEST_ALWAYS
        )


@dataclass(frozen=True, slots=True)
class NativeLayerPlan:
    steps: tuple[NativeLayerStep, ...]
    skipped: tuple[tuple[int, str], ...]
    approximations: tuple[str, ...]
    backface_culling: bool
    # False if all layers ignore the level's fog.
    has_fog: bool = True


def native_layer_covers_everything(layer: Mapping[str, object]) -> bool:
    """A layer behind which nothing can be seen."""

    return (
        layer.get("operation") == _WRITE
        and layer.get("alpha_scalar") == 255
        and layer.get("fade_mode") == 0
        and layer.get("alpha_test") == _ALPHA_TEST_ALWAYS
    )


def native_material_is_culled(
    layers: Sequence[Mapping[str, object]],
) -> bool:
    """Whether the game leaves out one side of the triangles.

    It draws both sides as soon as one layer covers everything behind it,
    except for materials that have layers for each of the two sides
    (``0x00337F30``).
    """

    modes = {layer.get("culling_mode") for layer in layers}
    if {1, 2} <= modes:
        return True
    if any(native_layer_covers_everything(layer) for layer in layers):
        return False
    return bool(modes & {1, 2})


def _skip_reason(
    layer: Mapping[str, object],
    *,
    has_image: bool,
    weight_count: int,
) -> str | None:
    operation = layer["operation"]
    if operation not in _ACTIONS:
        return "shadow-operation"
    source = layer["alpha_source_mode"]
    if source not in _ALPHA_SOURCES:
        return "unknown-alpha-source"
    if source >= 4 and source - 4 >= weight_count:
        return "no-blend-weights"
    if layer["kind"] == "null_texture" or not layer["texture_enabled"]:
        return None
    selector = layer["coordinate_selector"]
    if not isinstance(selector, int) or not 0 <= selector <= 7:
        return "generated-coordinates"
    if layer.get("pixel_format") == "GLOW_8" and not has_image:
        return "glow-palette"
    if not has_image:
        return "no-image"
    if (
        layer.get("pixel_format") == "RGB_888"
        and operation not in _USES_STORED_ALPHA
        and operation not in (_WRITE, _ALPHAMUL, _ALPHAMUL2X)
    ):
        # The console reads an alpha of 0 from 24-bit textures.
        return "texture-without-alpha"
    return None


def plan_native_layers(
    layers: Sequence[Mapping[str, object]],
    *,
    image_layers: Collection[int],
    has_vertex_colors: bool,
    weight_count: int = 0,
    has_zone_light: bool = False,
) -> NativeLayerPlan | None:
    """Return the steps for a material, or None if nothing is known of it.

    A plan without a visible step means that the surface is clear, such as the
    shine over an eye, which is nothing but a reflection.

    ``layers`` are the documents stored on an imported material,
    ``image_layers`` the indices of the layers that have a picture, and
    ``weight_count`` the number of blend weights that the vertices carry.
    ``has_zone_light`` is for objects that stand in a level. The light of
    others is 1.0, which leaves textures as they are.
    """

    documents = tuple(layers)
    if not documents or any(
        field not in layer for layer in documents for field in _REQUIRED_FIELDS
    ):
        return None

    skipped: list[tuple[int, str]] = []
    approximations: set[str] = set()
    is_culled = native_material_is_culled(documents)
    steps: list[NativeLayerStep] = []
    for layer in documents:
        index = int(layer["index"])
        reason = _skip_reason(
            layer,
            has_image=index in image_layers,
            weight_count=weight_count,
        )
        if reason is not None:
            skipped.append((index, reason))
            continue

        operation = int(layer["operation"])
        color_source = layer["color_source_mode"]
        uses_vertex_color = has_vertex_colors and color_source in (1, 3, 4)
        action = _ACTIONS[operation]
        zone_light = ""
        if action in ("paint", "add", "subtract"):
            if color_source == 5:
                zone_light = "single"
            elif color_source in (2, 4) or (
                color_source == 3 and not has_vertex_colors
            ):
                zone_light = (
                    "both-sides"
                    if layer.get("vu_features", (False, False))[1]
                    else "facing"
                )
        if zone_light and not has_zone_light:
            approximations.add("light-zone-brightness-shown-as-1")
            zone_light = ""
        if layer["fade_mode"]:
            approximations.add("distance-fade-shown-complete")
        if layer["kind"] == "animated_texture":
            approximations.add("first-frame-of-animated-texture")

        blends = operation not in _IGNORES_LAYER_ALPHA and (
            layer["alpha_scalar"] != 255 or layer["fade_mode"] != 0
        )
        uses_texture = (
            layer["kind"] != "null_texture" and bool(layer["texture_enabled"])
        )
        if not uses_texture:
            texture_alpha = "none"
            scale = 2.0 if operation in _ONLY_ALPHA else 1.0
        else:
            scale = 1.0
            if operation in _INVERTED_TEXTURE_ALPHA:
                texture_alpha = "inverted"
            elif operation in _ONLY_ALPHA:
                texture_alpha = "double"
            elif (
                blends
                and layer["alpha_test"] == _ALPHA_TEST_ALWAYS
                and operation in (_WRITE, _ALPHAMUL, _ALPHAMUL2X)
            ):
                texture_alpha = "none"
            elif layer.get("pixel_format") == "RGB_888":
                texture_alpha = "zero"
            else:
                texture_alpha = "full"
        if blends:
            scale *= int(layer["alpha_scalar"]) / 255.0

        if operation in _USES_STORED_ALPHA:
            amount = "stored"
        elif not blends and operation in (_WRITE, _ALPHAMUL, _ALPHAMUL2X):
            amount = "full"
        else:
            amount = "alpha"

        side = "both"
        if is_culled:
            side = {1: "front", 2: "back"}.get(layer["culling_mode"], "both")
        steps.append(
            NativeLayerStep(
                index=index,
                action=action,
                amount=amount,
                uses_texture=uses_texture,
                uses_vertex_color=uses_vertex_color,
                zone_light=zone_light,
                alpha_source=_ALPHA_SOURCES[int(layer["alpha_source_mode"])],
                alpha_scale=scale,
                texture_alpha=texture_alpha,
                dims_color=(
                    blends
                    and operation
                    in (_LIGHTMAPINTENSITY, _LIGHTMAPINTENSITY2X)
                ),
                stores_alpha=(
                    layer["framebuffer_selector"] == 1
                    or action == "store"
                ),
                writes_depth=bool(layer["z_write"]),
                alpha_test=int(layer["alpha_test"]),
                alpha_reference=int(layer["alpha_reference"]),
                side=side,
            )
        )

    # What lies under a layer that covers everything cannot be seen.
    for position in range(len(steps) - 1, 0, -1):
        step = steps[position]
        if (
            step.action == "paint"
            and step.amount == "full"
            and step.alpha_test == _ALPHA_TEST_ALWAYS
            and step.side == "both"
            and step.stores_alpha
        ):
            skipped.extend(
                (hidden.index, "covered") for hidden in steps[:position]
            )
            del steps[:position]
            break

    if not any(step.action != "store" for step in steps):
        # The surface is clear, unless a missing layer would hide what is
        # behind it, or is missing because it cannot be read.
        missing = dict(skipped)
        if any(
            native_layer_covers_everything(layer)
            or missing[index]
            not in ("generated-coordinates", "texture-without-alpha")
            for layer in documents
            if (index := int(layer["index"])) in missing
        ):
            return None

    backface_culling = bool(steps) and all(
        step.side == "front" for step in steps
    )
    if backface_culling:
        steps = [replace(step, side="both") for step in steps]
    return NativeLayerPlan(
        steps=tuple(steps),
        skipped=tuple(sorted(skipped)),
        approximations=tuple(sorted(approximations)),
        backface_culling=backface_culling,
        has_fog=not all(
            layer.get("vu_features", (False, False))[0]
            for layer in documents
            if any(step.index == layer["index"] for step in steps)
        ),
    )

