# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path, PurePosixPath
import struct
import time

import bpy

from . import ADDON_VERSION
from .core.native_level import (
    NativeLevel,
    NativeObjectKey,
    NativeStaticOccurrence,
    load_native_level,
)
from .core.native_layer_stack import plan_native_layers
from .core.native_level_material import (
    NATIVE_GS_COLOR_ONE,
    NATIVE_MASKEDWRITE_DECODED_ALPHA_CUTOFF,
    NativeAnimatedTexture,
    NativeLevelTexture,
    NativeMaterial,
    native_alpha_reference_byte,
    supports_diagnostic_native_maskedwrite_alphaadd_preview,
)
from .native_blender_data import create_packed_rgba_image
from .native_layer_nodes import build_native_composition
from .native_level_objects import (
    NativeLevelObjects,
    add_native_zones,
    exclude_collections,
)
from .native_model_meshes import native_level_diagnostic_material


# The GS blends display-encoded framebuffer bytes. Blender works in linear
# light, so display-space products are mapped through this gamma.
NATIVE_DISPLAY_GAMMA = 2.2


@dataclass(frozen=True, slots=True)
class NativeMaterialPreviewOptions:
    """How imported materials are shown.

    ``compose_layers`` combines all layers that can be reproduced with the
    game's own equations; without it, one layer is shown. ``artist_fallback``
    shows the first picture of materials that are otherwise unresolved.
    """

    compose_layers: bool = True
    artist_fallback: bool = False


@dataclass(frozen=True, slots=True)
class NativeLevelImportResult:
    """What an import created.

    ``objects`` has everything with a mesh. The others have one object for
    each one of the level, which is an empty if that has several meshes.
    ``state_objects`` and ``unplaced_objects`` are in collections that are
    turned off.
    """

    level: NativeLevel
    root_collection: bpy.types.Collection
    props_collection: bpy.types.Collection
    instance_collection: bpy.types.Collection
    collision_instance_collection: bpy.types.Collection
    objects: tuple[bpy.types.Object, ...]
    static_instance_objects: tuple[bpy.types.Object, ...]
    collision_instance_objects: tuple[bpy.types.Object, ...]
    placed_objects: tuple[bpy.types.Object, ...]
    state_objects: tuple[bpy.types.Object, ...]
    unplaced_objects: tuple[bpy.types.Object, ...]
    # Points with the grass as instances, so not in ``objects``.
    grass_objects: tuple[bpy.types.Object, ...]
    # Everything drawn before the level, and in it the object that carries the
    # part that the game moves along with the camera.
    sky_collection: bpy.types.Collection | None
    sky_object: bpy.types.Object | None
    # Of everything that the game shows when the level starts.
    visible_triangle_count: int
    unique_mesh_count: int
    winding_corrections: int
    native_material_count: int
    decoded_image_count: int
    material_preview_counts: dict[str, int]

    @property
    def prop_objects(self) -> tuple[bpy.types.Object, ...]:
        return (
            self.static_instance_objects
            + self.collision_instance_objects
            + self.placed_objects
        )


def native_uv_to_blender(
    coordinate: tuple[float, float],
) -> tuple[float, float]:
    return coordinate[0], 1.0 - coordinate[1]


def set_native_import_provenance(
    collection: bpy.types.Collection,
    *,
    product: str,
    operator: str,
    level_placement_context_loaded: bool,
) -> None:
    collection["killzone_addon_version"] = ".".join(
        str(component) for component in ADDON_VERSION
    )
    collection["killzone_import_product"] = product
    collection["killzone_import_operator"] = operator
    collection["killzone_level_placement_context_loaded"] = (
        level_placement_context_loaded
    )


def _native_image_intent(texture: NativeLevelTexture) -> str:
    if texture.pixel_format_name.startswith("ALPHA_"):
        return "scalar-mask"
    if texture.pixel_format_name == "GLOW_8" and texture.base_rgba is None:
        return "unresolved-glow-palette"
    return "visible-color"


def _level_image_name(
    texture: NativeLevelTexture,
    *,
    palette_bank: str,
    level_path: str,
) -> str:
    level_name = PurePosixPath(level_path).stem
    suffix = "" if palette_bank == "normal" else f" {palette_bank.title()}"
    return f"{level_name} Texture 0x{texture.object_id:08X}{suffix}"


def _existing_level_images() -> dict[tuple[str, str, str, str], bpy.types.Image]:
    """Index images from earlier imports for exact-content reuse.

    Version 0.16.0 and older stored the same pixels with straight alpha, which
    turns opaque texels black. Those stay with the materials that use them.
    """

    existing: dict[tuple[str, str, str, str], bpy.types.Image] = {}
    for image in bpy.data.images:
        key = (
            image.get("killzone_source_level"),
            image.get("killzone_core_local_token"),
            image.get("killzone_palette_bank"),
            image.get("killzone_decoded_rgba_sha256"),
        )
        if (
            all(isinstance(value, str) for value in key)
            and image.packed_file is not None
            and image.alpha_mode == "CHANNEL_PACKED"
        ):
            existing.setdefault(key, image)
    return existing


def _create_level_image(
    texture: NativeLevelTexture,
    rgba: bytes,
    *,
    palette_bank: str,
    level_path: str,
    source_path: str | Path | None,
    existing_images: (
        dict[tuple[str, str, str, str], bpy.types.Image] | None
    ) = None,
) -> bpy.types.Image:
    decoded_sha256 = hashlib.sha256(rgba).hexdigest()
    token = f"0x{texture.object_id:08X}"
    if existing_images is not None:
        reused = existing_images.get(
            (level_path, token, palette_bank, decoded_sha256)
        )
        if reused is not None:
            reused["killzone_reused_by_reimport"] = True
            return reused

    image_intent = _native_image_intent(texture)
    scalar_image = image_intent != "visible-color"
    image = create_packed_rgba_image(
        _level_image_name(
            texture,
            palette_bank=palette_bank,
            level_path=level_path,
        ),
        rgba,
        texture.width,
        texture.height,
        colorspace="Non-Color" if scalar_image else "sRGB",
    )
    image["killzone_source_level"] = level_path
    if source_path is not None:
        image["killzone_archive_source"] = str(
            Path(source_path).resolve()
        )
    image["killzone_core_local_token"] = token
    image["killzone_physical_definition_count"] = len(
        texture.definition_keys
    )
    image["killzone_pixel_format"] = texture.pixel_format_name
    image["killzone_sampling_psm"] = texture.sampling_psm
    image["killzone_mip_count"] = texture.mip_count
    image["killzone_decode_status"] = texture.decode_status
    image["killzone_palette_bank"] = palette_bank
    image["killzone_image_intent"] = image_intent
    image["killzone_payload_sha256"] = texture.payload_sha256
    image["killzone_decoded_rgba_sha256"] = decoded_sha256
    image["killzone_host_row_flip"] = True
    image["killzone_half_texel_bias"] = 0.0
    image["killzone_native_export_supported"] = False
    image["killzone_pixels_packed"] = True
    image["killzone_packed_encoding"] = "lossless-png-rgba8"
    if existing_images is not None:
        existing_images[(level_path, token, palette_bank, decoded_sha256)] = (
            image
        )
    return image


_OPERATION_NAMES = (
    "WRITE",
    "MUL2X",
    "ALPHABLEND",
    "ALPHAMUL",
    "ALPHAMUL2X",
    "ALPHAADD",
    "ALPHASUB",
    "WRITEMASK",
    "MASKEDWRITE",
    "MASKEDADD",
    "MASKEDSUB",
    "LIGHTMAPCOLOR",
    "LIGHTMAPCOLOR2X",
    "LIGHTMAPINTENSITY",
    "LIGHTMAPINTENSITY2X",
    "GLOW",
    "LAYERBUMPEMBOSS",
    "LAYERBUMPEMBOSSINV",
    "LAYERBUMPDOT3",
    "PROJECTIVESHADOW",
    "STENCILSHADOW",
)


def _configure_texture_node(
    node: bpy.types.ShaderNodeTexImage,
    layer: object,
) -> None:
    node.interpolation = (
        "Closest" if layer.filter_policy == 0 else "Linear"
    )
    # Mixed repeat/clamp layers sample with REPEAT and clamp only the
    # clamped axis in shader space; see _connect_mixed_wrap_coordinates.
    node.extension = (
        "EXTEND"
        if layer.wrap_s != 0 and layer.wrap_t != 0
        else "REPEAT"
    )
    node["killzone_wrap_s"] = (
        "REPEAT" if layer.wrap_s == 0 else "CLAMP"
    )
    node["killzone_wrap_t"] = (
        "REPEAT" if layer.wrap_t == 0 else "CLAMP"
    )
    node["killzone_filter_policy"] = layer.filter_policy


def _connect_mixed_wrap_coordinates(
    *,
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    coordinate_socket: bpy.types.NodeSocket,
    layer: object,
    node_y: float,
    image: bpy.types.Image | None = None,
) -> bpy.types.NodeSocket:
    """Emulate per-axis GS REPEAT/CLAMP on a REPEAT-extension image.

    The repeating axis is passed through unchanged so texture derivatives
    stay continuous (a FRACT here produces seam lines at every tile edge).
    The clamped axis is limited to the outermost texel centres, which
    prevents bilinear filtering from blending in the wrapped edge.
    """

    separate = nodes.new("ShaderNodeSeparateXYZ")
    separate.name = f"Native Layer {layer.index} Split UV"
    separate.label = "Native per-axis wrap"
    separate.location = (-660.0, node_y)
    links.new(coordinate_socket, separate.inputs["Vector"])

    combine = nodes.new("ShaderNodeCombineXYZ")
    combine.name = f"Native Layer {layer.index} Wrapped UV"
    combine.label = (
        f"U {'repeat' if layer.wrap_s == 0 else 'clamp'}, "
        f"V {'repeat' if layer.wrap_t == 0 else 'clamp'}"
    )
    combine.location = (-420.0, node_y)

    image_size = (
        tuple(image.size)
        if image is not None and image.size[0] and image.size[1]
        else (0, 0)
    )
    for axis, wrap_value, y_offset, texel_count in (
        ("X", layer.wrap_s, 80.0, image_size[0]),
        ("Y", layer.wrap_t, -80.0, image_size[1]),
    ):
        source = separate.outputs[axis]
        if wrap_value == 0:
            links.new(source, combine.inputs[axis])
            continue
        half_texel = 0.5 / texel_count if texel_count else 0.0
        lower = nodes.new("ShaderNodeMath")
        lower.name = f"Native Layer {layer.index} {axis} Clamp Lower"
        lower.operation = "MAXIMUM"
        lower.inputs[1].default_value = half_texel
        lower.location = (-600.0, node_y + y_offset)
        links.new(source, lower.inputs[0])

        upper = nodes.new("ShaderNodeMath")
        upper.name = f"Native Layer {layer.index} {axis} Clamp Upper"
        upper.label = f"{axis} clamp to edge texel centres"
        upper.operation = "MINIMUM"
        upper.inputs[1].default_value = 1.0 - half_texel
        upper.location = (-480.0, node_y + y_offset)
        links.new(lower.outputs["Value"], upper.inputs[0])
        links.new(upper.outputs["Value"], combine.inputs[axis])

    links.new(separate.outputs["Z"], combine.inputs["Z"])
    return combine.outputs["Vector"]


def _connect_transform_6f(
    *,
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    coordinate_socket: bpy.types.NodeSocket,
    layer: object,
    node_y: float,
) -> tuple[bpy.types.NodeSocket, str]:
    """Apply a layer's 2D transform; also return the route-status suffix.

    The six floats are two axes and an offset: ``u' = t0*u + t2*v + t4`` and
    ``v' = t1*u + t3*v + t5`` with the source's V pointing down. The order of
    the mixed terms is the one that keeps textures free of skew on 806 of the
    868 mixed-axis layers where the two orders differ clearly.
    """

    transform = layer.transform_6f
    if transform is None:
        return coordinate_socket, ""
    if len(transform) != 6:
        raise ValueError("Native six-float UV transform must have six values")
    u_from_u, v_from_u, u_from_v, v_from_v, offset_u, offset_v = transform
    tolerance = 1.0e-5
    if abs(v_from_u) <= tolerance and abs(u_from_v) <= tolerance:
        mapping = nodes.new("ShaderNodeMapping")
        mapping.name = f"Native Layer {layer.index} Axis UV Transform"
        mapping.label = "Source UV scale/offset (V-down converted to V-up)"
        mapping.vector_type = "POINT"
        mapping.location = (-650.0, node_y)
        mapping.inputs["Location"].default_value = (
            offset_u,
            1.0 - v_from_v - offset_v,
            0.0,
        )
        mapping.inputs["Scale"].default_value = (u_from_u, v_from_v, 1.0)
        links.new(coordinate_socket, mapping.inputs["Vector"])
        return mapping.outputs["Vector"], "-bounded-axis-transform6f"

    combine = nodes.new("ShaderNodeCombineXYZ")
    combine.name = f"Native Layer {layer.index} UV Transform"
    combine.label = "Source UV transform (V-down converted to V-up)"
    combine.location = (-650.0, node_y)
    for axis, factors, offset, y_offset in (
        ("X", (u_from_u, -u_from_v, 0.0), u_from_v + offset_u, 60.0),
        ("Y", (-v_from_u, v_from_v, 0.0), 1.0 - v_from_v - offset_v, -60.0),
    ):
        dot = nodes.new("ShaderNodeVectorMath")
        dot.name = f"Native Layer {layer.index} UV Transform {axis}"
        dot.operation = "DOT_PRODUCT"
        dot.inputs[1].default_value = factors
        dot.location = (-1000.0, node_y + y_offset)
        dot.hide = True
        links.new(coordinate_socket, dot.inputs[0])
        add = nodes.new("ShaderNodeMath")
        add.name = f"Native Layer {layer.index} UV Offset {axis}"
        add.operation = "ADD"
        add.inputs[1].default_value = offset
        add.location = (-825.0, node_y + y_offset)
        add.hide = True
        links.new(dot.outputs["Value"], add.inputs[0])
        links.new(add.outputs["Value"], combine.inputs[axis])
    return combine.outputs["Vector"], "-affine-transform6f"


def _connect_layer_coordinates(
    *,
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    image_node: bpy.types.ShaderNodeTexImage,
    layer: object,
    node_y: float,
) -> str:
    if layer.matrix_4x4 is not None:
        return "preserved-unconnected-transform-convention-unresolved"
    selector = layer.coordinate_selector
    if selector in (0, 1, 2, 3, 4, 5, 6, 7):
        uv_index = selector if selector <= 3 else 0
        uv_node = nodes.new("ShaderNodeUVMap")
        uv_node.name = f"Native Layer {layer.index} UV{uv_index}"
        uv_node.label = (
            f"Selector {selector}: Native UV{uv_index}, V-up host"
        )
        uv_node.uv_map = f"Native UV{uv_index}"
        uv_node.location = (-820.0, node_y)
        coordinate_socket = uv_node.outputs["UV"]
        coordinate_socket, transform_suffix = _connect_transform_6f(
            nodes=nodes,
            links=links,
            coordinate_socket=coordinate_socket,
            layer=layer,
            node_y=node_y,
        )
        if (layer.wrap_s == 0) != (layer.wrap_t == 0):
            coordinate_socket = _connect_mixed_wrap_coordinates(
                nodes=nodes,
                links=links,
                coordinate_socket=coordinate_socket,
                layer=layer,
                node_y=node_y,
                image=image_node.image,
            )
            route_status = (
                f"connected-native-uv{uv_index}{transform_suffix}"
                "-mixed-axis-wrap"
            )
        else:
            route_status = (
                f"connected-native-uv{uv_index}{transform_suffix}"
            )
        links.new(coordinate_socket, image_node.inputs["Vector"])
        return route_status
    if layer.transform_6f is not None:
        return "preserved-unconnected-transform-convention-unresolved"
    if selector == 8:
        return "preserved-unconnected-generated-environment"
    if selector in (9, 10):
        return "preserved-unconnected-generated-reflection"
    if selector == 11:
        return "preserved-unconnected-matrix-convention-unresolved"
    return f"preserved-unconnected-selector-{selector}"


def _native_material(
    native: NativeMaterial,
    *,
    level_path: str,
    textures_by_token: dict[int, NativeLevelTexture],
    animations_by_token: dict[int, NativeAnimatedTexture],
    images_by_token: dict[tuple[int, str], bpy.types.Image],
) -> bpy.types.Material:
    level_name = PurePosixPath(level_path).stem
    name = f"{level_name} Material 0x{native.object_id:08X}"
    if native.surface:
        name += f" {native.surface_name or f'Surface {native.surface}'}"
    material = bpy.data.materials.new(name)
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    output.location = (420.0, 0.0)
    principled = nodes.new("ShaderNodeBsdfPrincipled")
    principled.location = (120.0, 0.0)
    principled.inputs["Roughness"].default_value = 0.72
    principled.inputs["Metallic"].default_value = 0.0
    specular = principled.inputs.get("Specular IOR Level")
    if specular is not None:
        specular.default_value = 0.0
    object_info = nodes.new("ShaderNodeObjectInfo")
    object_info.location = (-180.0, 0.0)
    links.new(object_info.outputs["Color"], principled.inputs["Base Color"])
    links.new(principled.outputs["BSDF"], output.inputs["Surface"])

    layer_documents: list[dict[str, object]] = []
    for layer in native.layers:
        document: dict[str, object] = {
            "index": layer.index,
            "kind": layer.kind,
            "resource_token": f"0x{layer.resource_token:08X}",
            "flags": layer.flags,
            "operation": layer.operation,
            "operation_name": _OPERATION_NAMES[layer.operation],
            "culling_mode": layer.culling_mode,
            "z_write": layer.z_write,
            "framebuffer_selector": layer.framebuffer_selector,
            "depth_comparison": layer.depth_comparison,
            "alpha_test": layer.alpha_test,
            "alpha_reference": layer.alpha_reference,
            "wrap_s": layer.wrap_s,
            "wrap_t": layer.wrap_t,
            "filter_policy": layer.filter_policy,
            "texture_enabled": layer.texture_enabled,
            "color_source_mode": layer.color_source_mode,
            "alpha_source_mode": layer.alpha_source_mode,
            "coordinate_selector": layer.coordinate_selector,
            "palette_policy": layer.palette_policy,
            "alpha_scalar": layer.alpha_scalar,
            "fade_mode": layer.fade_mode,
            "fade_values": layer.fade_values,
            "matrix_4x4": layer.matrix_4x4,
            "transform_6f": layer.transform_6f,
            "uses_default_transform": layer.uses_default_transform,
            "directional_vector": layer.directional_vector,
            "vu_features": layer.vu_features,
            "raw_record_hex": layer.raw_record.hex(),
            "raw_optional_payload_hex": (
                layer.raw_optional_payload.hex()
            ),
        }
        node_y = -300.0 * layer.index
        if layer.kind == "texture":
            texture = textures_by_token[layer.resource_token]
            image_intent = _native_image_intent(texture)
            image_bank = (
                layer.palette_policy
                if texture.base_rgba_complement is not None
                else "normal"
            )
            node = nodes.new("ShaderNodeTexImage")
            node.name = f"Native Texture Layer {layer.index}"
            node.label = (
                f"Layer {layer.index} {_OPERATION_NAMES[layer.operation]}: "
                f"0x{layer.resource_token:08X} "
                f"{texture.pixel_format_name} [{layer.palette_policy}]"
            )
            node.location = (-520.0, node_y)
            node.image = images_by_token.get(
                (layer.resource_token, image_bank)
            )
            _configure_texture_node(node, layer)
            route_status = _connect_layer_coordinates(
                nodes=nodes,
                links=links,
                image_node=node,
                layer=layer,
                node_y=node_y,
            )
            node["killzone_layer_kind"] = layer.kind
            node["killzone_layer_index"] = layer.index
            node["killzone_resource_token"] = (
                f"0x{layer.resource_token:08X}"
            )
            node["killzone_decode_status"] = texture.decode_status
            node["killzone_palette_policy"] = layer.palette_policy
            node["killzone_image_intent"] = image_intent
            node["killzone_coordinate_route_status"] = route_status
            node["killzone_operation"] = layer.operation
            node["killzone_operation_name"] = _OPERATION_NAMES[
                layer.operation
            ]
            document.update(
                {
                    "pixel_format": texture.pixel_format_name,
                    "sampling_psm": texture.sampling_psm,
                    "decode_status": texture.decode_status,
                    "image_intent": image_intent,
                    "effective_image_bank": image_bank,
                    "coordinate_route_status": route_status,
                }
            )
            if (
                layer.palette_policy == "runtime-gated"
                and texture.base_rgba_complement is not None
            ):
                for bank, x in (
                    ("normal", -240.0),
                    ("complement", 40.0),
                ):
                    variant = nodes.new("ShaderNodeTexImage")
                    variant.name = (
                        f"Native Layer {layer.index} {bank.title()} Bank"
                    )
                    variant.label = (
                        f"Runtime-gated {bank} palette candidate"
                    )
                    variant.location = (x, node_y - 120.0)
                    variant.image = images_by_token.get(
                        (layer.resource_token, bank)
                    )
                    variant["killzone_palette_variant"] = bank
        elif layer.kind == "animated_texture":
            animation = animations_by_token[layer.resource_token]
            first_frame = animation.frames[0]
            first_texture = textures_by_token[first_frame.texture_token]
            image_intent = _native_image_intent(first_texture)
            image_bank = (
                layer.palette_policy
                if first_texture.base_rgba_complement is not None
                else "normal"
            )
            node = nodes.new("ShaderNodeTexImage")
            node.name = f"Native Animated Layer {layer.index}"
            node.label = (
                f"Layer {layer.index}: AnimatedTexture "
                f"0x{layer.resource_token:08X}, "
                f"{len(animation.frames)} frames"
            )
            node.location = (-520.0, node_y)
            node.image = images_by_token.get(
                (first_frame.texture_token, image_bank)
            )
            _configure_texture_node(node, layer)
            route_status = _connect_layer_coordinates(
                nodes=nodes,
                links=links,
                image_node=node,
                layer=layer,
                node_y=node_y,
            )
            node["killzone_layer_kind"] = layer.kind
            node["killzone_layer_index"] = layer.index
            node["killzone_resource_token"] = (
                f"0x{layer.resource_token:08X}"
            )
            node["killzone_palette_policy"] = layer.palette_policy
            node["killzone_image_intent"] = image_intent
            node["killzone_coordinate_route_status"] = route_status
            node["killzone_operation"] = layer.operation
            node["killzone_operation_name"] = _OPERATION_NAMES[
                layer.operation
            ]
            frames = [
                {
                    "texture_token": f"0x{frame.texture_token:08X}",
                    "duration": frame.duration,
                }
                for frame in animation.frames
            ]
            node["killzone_animation_frames_json"] = json.dumps(
                frames,
                separators=(",", ":"),
            )
            node["killzone_animation_speed"] = animation.speed
            document["frames"] = frames
            document["coordinate_route_status"] = route_status
            document["image_intent"] = image_intent
        elif layer.kind == "null_texture":
            node = nodes.new("ShaderNodeTexImage")
            node.name = f"Native Null Provider Layer {layer.index}"
            node.label = f"Layer {layer.index}: explicit null provider"
            node.location = (-520.0, node_y)
            node["killzone_layer_kind"] = layer.kind
            node["killzone_layer_index"] = layer.index
            node["killzone_operation"] = layer.operation
            node["killzone_operation_name"] = _OPERATION_NAMES[
                layer.operation
            ]
        layer_documents.append(document)

    material["killzone_maskedwrite_alphaadd_cutout_candidate"] = (
        supports_diagnostic_native_maskedwrite_alphaadd_preview(
            native.layers,
            textures_by_token,
        )
    )
    material.diffuse_color = (0.8, 0.35, 0.08, 1.0)
    material["killzone_source_level"] = level_path
    material["killzone_core_local_token"] = (
        f"0x{native.object_id:08X}"
    )
    material["killzone_surface"] = native.surface
    material["killzone_surface_name"] = native.surface_name
    material["killzone_layers_json"] = json.dumps(
        layer_documents,
        separators=(",", ":"),
    )
    material["killzone_layer_images_connected_to_shader"] = False
    unimplemented_state = {
        "native-vu-lighting",
        "runtime-layer-mask-and-mutation",
        "per-pass-depth-and-framebuffer-state",
    }
    if len(native.layers) > 1:
        unimplemented_state.add("general-multipass-composition")
    if any(
        layer.coordinate_selector >= 8
        or layer.matrix_4x4 is not None
        or layer.transform_6f is not None
        for layer in native.layers
    ):
        unimplemented_state.add("generated-or-transformed-coordinates")
    if any(layer.kind == "animated_texture" for layer in native.layers):
        unimplemented_state.add("animated-texture-timing-and-looping")
    material["killzone_shader_profile"] = "unresolved"
    material["killzone_shader_unimplemented_state_json"] = json.dumps(
        sorted(unimplemented_state),
        separators=(",", ":"),
    )
    material["killzone_shader_status"] = (
        "Diagnostic object color; native layer state and proven direct UV "
        "routes are inspectable, but VU source color and runtime mutation "
        "are not reconstructed"
    )
    material["killzone_native_export_supported"] = False
    return material


def _replace_input_link(
    links: bpy.types.NodeLinks,
    input_socket: bpy.types.NodeSocket,
    output_socket: bpy.types.NodeSocket,
) -> None:
    for link in tuple(input_socket.links):
        links.remove(link)
    links.new(output_socket, input_socket)


def _ensure_shader_node(
    nodes: bpy.types.Nodes,
    node_type: str,
    name: str,
) -> bpy.types.Node:
    node = nodes.get(name)
    if node is not None:
        if node.bl_idname != node_type:
            raise RuntimeError(
                f"Node {name!r} has type {node.bl_idname}, "
                f"expected {node_type}"
            )
        return node
    node = nodes.new(node_type)
    node.name = name
    return node


def _quantized_alpha_byte(
    *,
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    alpha_socket: bpy.types.NodeSocket,
    prefix: str,
    byte_scale: float = 255.0,
    rounding: str = "ROUND",
) -> bpy.types.NodeSocket:
    lower = _ensure_shader_node(
        nodes,
        "ShaderNodeMath",
        f"{prefix} Clamp Lower",
    )
    lower.operation = "MAXIMUM"
    lower.inputs[1].default_value = 0.0
    _replace_input_link(links, lower.inputs[0], alpha_socket)

    upper = _ensure_shader_node(
        nodes,
        "ShaderNodeMath",
        f"{prefix} Clamp Upper",
    )
    upper.operation = "MINIMUM"
    upper.inputs[1].default_value = 1.0
    _replace_input_link(
        links,
        upper.inputs[0],
        lower.outputs["Value"],
    )

    scale = _ensure_shader_node(
        nodes,
        "ShaderNodeMath",
        f"{prefix} Byte Scale",
    )
    scale.operation = "MULTIPLY"
    scale.inputs[1].default_value = byte_scale
    _replace_input_link(
        links,
        scale.inputs[0],
        upper.outputs["Value"],
    )

    quantize = _ensure_shader_node(
        nodes,
        "ShaderNodeMath",
        f"{prefix} Byte Quantize",
    )
    quantize.operation = rounding
    _replace_input_link(
        links,
        quantize.inputs[0],
        scale.outputs["Value"],
    )
    return quantize.outputs["Value"]


def _native_alpha_test_mask(
    *,
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    alpha_socket: bpy.types.NodeSocket,
    layer: Mapping[str, object],
) -> bpy.types.NodeSocket | None:
    alpha_test = int(layer.get("alpha_test", 7))
    if alpha_test == 7:
        return None
    reference = native_alpha_reference_byte(
        int(layer.get("alpha_reference", 0))
    )
    layer_index = int(layer.get("index", 0))
    prefix = f"Native Layer {layer_index} Alpha Test"

    if alpha_test == 0:
        never = _ensure_shader_node(
            nodes,
            "ShaderNodeValue",
            f"{prefix} Never",
        )
        never.label = "Native alpha test NEVER"
        never.outputs["Value"].default_value = 0.0
        return never.outputs["Value"]

    # The runtime reference is half of the stored one because an opaque
    # texel reaches the test as byte 127, not 255.
    quantized_alpha = _quantized_alpha_byte(
        nodes=nodes,
        links=links,
        alpha_socket=alpha_socket,
        prefix=prefix,
        byte_scale=127.5,
        rounding="FLOOR",
    )

    comparison = _ensure_shader_node(
        nodes,
        "ShaderNodeMath",
        f"{prefix} Compare",
    )
    _replace_input_link(
        links,
        comparison.inputs[0],
        quantized_alpha,
    )
    comparison["killzone_alpha_test"] = alpha_test
    comparison["killzone_runtime_alpha_reference"] = reference

    if alpha_test == 1:
        comparison.operation = "LESS_THAN"
        comparison.inputs[1].default_value = float(reference)
    elif alpha_test == 2:
        comparison.operation = "COMPARE"
        comparison.inputs[1].default_value = float(reference)
        comparison.inputs[2].default_value = 0.1
    elif alpha_test == 3:
        comparison.operation = "LESS_THAN"
        comparison.inputs[1].default_value = reference + 0.5
    elif alpha_test == 4:
        comparison.operation = "GREATER_THAN"
        comparison.inputs[1].default_value = float(reference)
    elif alpha_test == 5:
        comparison.operation = "COMPARE"
        comparison.inputs[1].default_value = float(reference)
        comparison.inputs[2].default_value = 0.1
        invert = _ensure_shader_node(
            nodes,
            "ShaderNodeMath",
            f"{prefix} Invert",
        )
        invert.operation = "SUBTRACT"
        invert.inputs[0].default_value = 1.0
        _replace_input_link(
            links,
            invert.inputs[1],
            comparison.outputs["Value"],
        )
        return invert.outputs["Value"]
    elif alpha_test == 6:
        comparison.operation = "GREATER_THAN"
        comparison.inputs[1].default_value = reference - 0.5
    else:
        raise ValueError(f"Unsupported native alpha test {alpha_test}")
    return comparison.outputs["Value"]


def _decoded_alpha_greater_mask(
    *,
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    alpha_socket: bpy.types.NodeSocket,
    decoded_reference: int,
) -> bpy.types.NodeSocket:
    if not 0 <= decoded_reference <= 0xFF:
        raise ValueError("Decoded alpha reference must be a byte")
    prefix = "Native MASKEDWRITE Decoded Alpha Cutout"
    quantized_alpha = _quantized_alpha_byte(
        nodes=nodes,
        links=links,
        alpha_socket=alpha_socket,
        prefix=prefix,
    )
    comparison = _ensure_shader_node(
        nodes,
        "ShaderNodeMath",
        f"{prefix} Compare",
    )
    comparison.operation = "GREATER_THAN"
    comparison.inputs[1].default_value = float(decoded_reference)
    comparison["killzone_decoded_alpha_comparison"] = "GREATER"
    comparison["killzone_decoded_alpha_reference"] = decoded_reference
    comparison["killzone_runtime_alpha_reference"] = (
        native_alpha_reference_byte(decoded_reference)
    )
    _replace_input_link(
        links,
        comparison.inputs[0],
        quantized_alpha,
    )
    return comparison.outputs["Value"]


def _multiply_alpha_sockets(
    *,
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    left: bpy.types.NodeSocket,
    right: bpy.types.NodeSocket,
    name: str,
) -> bpy.types.NodeSocket:
    multiply = _ensure_shader_node(
        nodes,
        "ShaderNodeMath",
        name,
    )
    multiply.operation = "MULTIPLY"
    multiply.use_clamp = True
    _replace_input_link(links, multiply.inputs[0], left)
    _replace_input_link(links, multiply.inputs[1], right)
    return multiply.outputs["Value"]


def _connect_emission_surface(
    *,
    material: bpy.types.Material,
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    color_socket: bpy.types.NodeSocket,
    alpha_socket: bpy.types.NodeSocket | None,
    render_method: str,
) -> None:
    output = next(
        (node for node in nodes if node.type == "OUTPUT_MATERIAL"),
        None,
    )
    if output is None:
        raise RuntimeError("Native material has no Material Output node")

    emission = _ensure_shader_node(
        nodes,
        "ShaderNodeEmission",
        "Killzone Preview Emission",
    )
    emission.label = "Unlit native color preview"
    emission.inputs["Strength"].default_value = 1.0
    emission.location = (120.0, -180.0)
    _replace_input_link(
        links,
        emission.inputs["Color"],
        color_socket,
    )

    if alpha_socket is None:
        _replace_input_link(
            links,
            output.inputs["Surface"],
            emission.outputs["Emission"],
        )
        return

    transparent = _ensure_shader_node(
        nodes,
        "ShaderNodeBsdfTransparent",
        "Killzone Preview Transparent",
    )
    transparent.location = (120.0, -300.0)
    mix = _ensure_shader_node(
        nodes,
        "ShaderNodeMixShader",
        "Killzone Preview Surface Mix",
    )
    mix.label = "Native source alpha / alpha test"
    mix.location = (340.0, -180.0)
    _replace_input_link(links, mix.inputs[0], alpha_socket)
    _replace_input_link(
        links,
        mix.inputs[1],
        transparent.outputs["BSDF"],
    )
    _replace_input_link(
        links,
        mix.inputs[2],
        emission.outputs["Emission"],
    )
    _replace_input_link(
        links,
        output.inputs["Surface"],
        mix.outputs["Shader"],
    )
    material.surface_render_method = render_method


def supports_bounded_native_alphaadd_preview(
    layer: Mapping[str, object],
) -> bool:
    if not (
        layer.get("kind") == "texture"
        and layer.get("operation") == 5
        and layer.get("coordinate_selector") == 0
        and layer.get("palette_policy") == "normal"
        and layer.get("alpha_scalar") == 255
        and layer.get("matrix_4x4") is None
        and layer.get("transform_6f") is None
        and layer.get("effective_image_bank") == "normal"
        and str(
            layer.get("coordinate_route_status", "")
        ).startswith("connected-native-uv")
    ):
        return False

    pixel_format = layer.get("pixel_format")
    if pixel_format == "INDEX_4":
        return layer.get("fade_mode") == 2
    if pixel_format != "INDEX_8":
        return False
    return (
        layer.get("flags") == 0
        and layer.get("culling_mode") in (0, 1)
        and layer.get("z_write") == 0
        and layer.get("framebuffer_selector") == 1
        and layer.get("depth_comparison") == 3
        and layer.get("alpha_test") == 7
        and layer.get("alpha_reference") == 0
        and layer.get("texture_enabled") == 1
        and layer.get("color_source_mode") == 1
        and layer.get("alpha_source_mode") == 0
        and layer.get("fade_mode") in (0, 2)
        and layer.get("vu_features") == [False, False]
    )


def _connect_diagnostic_native_maskedwrite_alphaadd_preview(
    *,
    material: bpy.types.Material,
    layer_documents: list[Mapping[str, object]],
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    principled: bpy.types.Node,
) -> bool:
    if not material.get(
        "killzone_maskedwrite_alphaadd_cutout_candidate"
    ):
        return False
    if len(layer_documents) != 2:
        return False
    masked_write, alpha_add = layer_documents
    if not (
        masked_write.get("index") == 0
        and masked_write.get("kind") == "texture"
        and masked_write.get("operation") == 8
        and masked_write.get("z_write") == 1
        and masked_write.get("alpha_test") == 4
        and masked_write.get("alpha_reference")
        == NATIVE_MASKEDWRITE_DECODED_ALPHA_CUTOFF
        and masked_write.get("pixel_format")
        in ("INDEX_4", "INDEX_8", "RGBA_8888")
        and masked_write.get("coordinate_route_status")
        == "connected-native-uv0"
        and alpha_add.get("index") == 1
        and alpha_add.get("kind") == "texture"
        and alpha_add.get("operation") == 5
        and alpha_add.get("z_write") == 0
        and alpha_add.get("resource_token")
        == masked_write.get("resource_token")
        and alpha_add.get("effective_image_bank")
        == masked_write.get("effective_image_bank")
        and alpha_add.get("coordinate_route_status")
        == "connected-native-uv0"
    ):
        return False

    image_nodes: dict[int, bpy.types.Node] = {}
    for node in nodes:
        if (
            node.type == "TEX_IMAGE"
            and node.image is not None
            and node.get("killzone_layer_index") in (0, 1)
        ):
            image_nodes[int(node["killzone_layer_index"])] = node
    if image_nodes.keys() != {0, 1}:
        return False
    masked_write_image = image_nodes[0]
    alpha_add_image = image_nodes[1]
    if masked_write_image.image != alpha_add_image.image:
        return False

    cutout_mask = _decoded_alpha_greater_mask(
        nodes=nodes,
        links=links,
        alpha_socket=masked_write_image.outputs["Alpha"],
        decoded_reference=NATIVE_MASKEDWRITE_DECODED_ALPHA_CUTOFF,
    )
    _replace_input_link(
        links,
        principled.inputs["Base Color"],
        masked_write_image.outputs["Color"],
    )
    _replace_input_link(
        links,
        principled.inputs["Emission Color"],
        masked_write_image.outputs["Color"],
    )
    _replace_input_link(
        links,
        principled.inputs["Alpha"],
        cutout_mask,
    )
    principled.inputs["Emission Strength"].default_value = 0.35
    _connect_emission_surface(
        material=material,
        nodes=nodes,
        links=links,
        color_socket=masked_write_image.outputs["Color"],
        alpha_socket=cutout_mask,
        render_method="DITHERED",
    )

    masked_write_image["killzone_preview_role"] = (
        "decoded-color-and-layer0-cutout-alpha"
    )
    alpha_add_image["killzone_preview_role"] = (
        "preserved-layer1-low-alpha-fringe-not-composed"
    )
    material["killzone_layer_images_connected_to_shader"] = True
    material["killzone_preview_mode"] = (
        "two-layer-maskedwrite-alphaadd-cutout"
    )
    material["killzone_preview_layer_index"] = 0
    material["killzone_preview_layer_indices_json"] = "[0,1]"
    material["killzone_preview_alpha_connected"] = True
    material["killzone_preview_alpha_test"] = 4
    material["killzone_preview_alpha_reference_byte"] = (
        native_alpha_reference_byte(
            NATIVE_MASKEDWRITE_DECODED_ALPHA_CUTOFF
        )
    )
    material["killzone_preview_decoded_alpha_cutoff_byte"] = (
        NATIVE_MASKEDWRITE_DECODED_ALPHA_CUTOFF
    )
    material["killzone_preview_decoded_alpha_comparison"] = "GREATER"
    material["killzone_preview_gs_afail"] = "KEEP"
    material["killzone_preview_second_pass_composed"] = False
    material["killzone_preview_emission_strength"] = 1.0
    material["killzone_shader_profile"] = "artist-approximation"
    material["killzone_shader_unimplemented_state_json"] = json.dumps(
        [
            "layer0-maskedwrite-additive-rgb-contribution",
            "layer1-alphaadd-low-alpha-fringe",
            "per-pass-depth-and-framebuffer-state",
            "framebuffer-alpha-preservation",
            "per-pass-tfx-vu-and-alpha-source",
            "gs-intermediate-clamp",
        ],
        separators=(",", ":"),
    )
    material["killzone_shader_status"] = (
        "Diagnostic same-texture UV0 MASKEDWRITE + ALPHAADD foliage "
        "cutout using strict decoded alpha > 204; AFAIL KEEP coverage is "
        "represented, but the first-pass additive RGB/depth effects and "
        "the second-pass low-alpha fringe are not composed"
    )
    return True


def select_native_color_diagnostic_layer(
    layers: Iterable[Mapping[str, object]],
) -> Mapping[str, object] | None:
    layer_documents = tuple(layers)

    def eligible(layer: Mapping[str, object]) -> bool:
        if not (
            layer.get("kind") == "texture"
            and layer.get("operation") in (0, 5, 8, 11)
            and layer.get("pixel_format")
            in ("INDEX_4", "INDEX_8", "RGBA_8888", "RGB_888")
            and layer.get("palette_policy") == "normal"
            and layer.get("effective_image_bank") == "normal"
            and layer.get("texture_enabled") == 1
            and layer.get("alpha_scalar") == 255
        ):
            return False
        selector = layer.get("coordinate_selector")
        if not isinstance(selector, int) or not 0 <= selector <= 7:
            return False
        return str(layer.get("coordinate_route_status", "")).startswith(
            "connected-native-uv"
        )

    if (
        len(layer_documents) == 1
        and layer_documents[0].get("operation") in (5, 8)
        and eligible(layer_documents[0])
    ):
        return layer_documents[0]

    first = layer_documents[0] if layer_documents else None
    if (
        first is not None
        and first.get("operation") == 0
        and first.get("transform_6f") is not None
        and eligible(first)
    ):
        return first

    if len(layer_documents) >= 2:
        second = layer_documents[1]
        if (
            (first.get("operation"), second.get("operation"))
            in ((5, 11), (11, 5))
            and first.get("resource_token")
            == second.get("resource_token")
            and first.get("coordinate_selector")
            == second.get("coordinate_selector")
            and eligible(first)
        ):
            return first
    return None


def _connect_gs_color_clamp(
    *,
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    color_socket: bpy.types.NodeSocket,
    name: str,
    location: tuple[float, float],
) -> bpy.types.NodeSocket:
    """Saturate a color at GS byte 255, i.e. 1.0 in display space."""

    clamp = _ensure_shader_node(nodes, "ShaderNodeVectorMath", name)
    clamp.operation = "MINIMUM"
    clamp.label = "GS color saturation (byte 255)"
    clamp.location = location
    clamp.inputs[1].default_value = (1.0, 1.0, 1.0)
    _replace_input_link(links, clamp.inputs[0], color_socket)
    return clamp.outputs["Vector"]


def _connect_v4_8_modulation(
    *,
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    principled: bpy.types.Node,
    image_node: bpy.types.Node,
    diagnostic: bool,
    use_alpha: bool,
) -> tuple[bpy.types.NodeSocket, bpy.types.NodeSocket]:
    """Modulate layer-0 texture color, and optionally alpha, by Native V4-8.

    Alpha is only used where the layer's alpha source is the vertex color.
    The GS computes ``tex * vertex / 128`` on display-encoded bytes. The
    image texture is already linearised, so the vertex factor is raised to
    the display gamma before multiplying; the result is then saturated as
    the GS does. Alpha is not gamma encoded and stays linear.
    """

    vertex_color = _ensure_shader_node(
        nodes,
        "ShaderNodeVertexColor",
        "Native Layer 0 V4-8",
    )
    vertex_color.label = (
        "Diagnostic V4-8 source color (128 = 1.0)"
        if diagnostic
        else "PS2 source color (128 = 1.0)"
    )
    vertex_color.layer_name = "Native V4-8"
    vertex_color.location = (-520.0, -180.0)

    vertex_scale = _ensure_shader_node(
        nodes,
        "ShaderNodeVectorMath",
        "Native Layer 0 V4-8 RGB Scale",
    )
    vertex_scale.operation = "SCALE"
    vertex_scale.label = "V4-8 RGB * 255 / 128"
    vertex_scale.location = (-300.0, 60.0)
    vertex_scale.inputs[3].default_value = 255.0 / NATIVE_GS_COLOR_ONE
    _replace_input_link(
        links,
        vertex_scale.inputs[0],
        vertex_color.outputs["Color"],
    )

    vertex_gamma = _ensure_shader_node(
        nodes,
        "ShaderNodeGamma",
        "Native Layer 0 V4-8 Display Gamma",
    )
    vertex_gamma.label = "Display-space factor to linear"
    vertex_gamma.location = (-120.0, 60.0)
    vertex_gamma.inputs["Gamma"].default_value = NATIVE_DISPLAY_GAMMA
    _replace_input_link(
        links,
        vertex_gamma.inputs["Color"],
        vertex_scale.outputs["Vector"],
    )

    rgb_multiply = _ensure_shader_node(
        nodes,
        "ShaderNodeVectorMath",
        "Native Layer 0 RGB Modulate",
    )
    rgb_multiply.operation = "MULTIPLY"
    rgb_multiply.location = (60.0, 20.0)
    _replace_input_link(
        links,
        rgb_multiply.inputs[0],
        image_node.outputs["Color"],
    )
    _replace_input_link(
        links,
        rgb_multiply.inputs[1],
        vertex_gamma.outputs["Color"],
    )
    color_socket = _connect_gs_color_clamp(
        nodes=nodes,
        links=links,
        color_socket=rgb_multiply.outputs["Vector"],
        name="Native Layer 0 RGB Clamp",
        location=(240.0, 20.0),
    )

    _replace_input_link(
        links,
        principled.inputs["Base Color"],
        color_socket,
    )
    _replace_input_link(
        links,
        principled.inputs["Emission Color"],
        color_socket,
    )
    if not use_alpha:
        _replace_input_link(
            links,
            principled.inputs["Alpha"],
            image_node.outputs["Alpha"],
        )
        return color_socket, image_node.outputs["Alpha"]

    alpha_multiply = _ensure_shader_node(
        nodes,
        "ShaderNodeMath",
        "Native Layer 0 Alpha Modulate",
    )
    alpha_multiply.operation = "MULTIPLY"
    alpha_multiply.location = (-40.0, -180.0)
    _replace_input_link(
        links,
        alpha_multiply.inputs[0],
        image_node.outputs["Alpha"],
    )
    _replace_input_link(
        links,
        alpha_multiply.inputs[1],
        vertex_color.outputs["Alpha"],
    )

    alpha_scale = _ensure_shader_node(
        nodes,
        "ShaderNodeMath",
        "Native Layer 0 Alpha Scale",
    )
    alpha_scale.operation = "MULTIPLY"
    alpha_scale.use_clamp = False
    alpha_scale.location = (180.0, -180.0)
    alpha_scale.inputs[1].default_value = 255.0 / NATIVE_GS_COLOR_ONE
    _replace_input_link(
        links,
        alpha_scale.inputs[0],
        alpha_multiply.outputs["Value"],
    )

    _replace_input_link(
        links,
        principled.inputs["Alpha"],
        alpha_scale.outputs["Value"],
    )
    return color_socket, alpha_scale.outputs["Value"]


def _uses_vertex_color(layer: Mapping[str, object]) -> bool:
    return layer.get("color_source_mode") in (1, 3, 4)


def _connect_native_color_diagnostic(
    *,
    material: bpy.types.Material,
    layer_documents: list[Mapping[str, object]],
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    principled: bpy.types.Node,
    use_v4_8: bool,
) -> bool:
    layer = select_native_color_diagnostic_layer(layer_documents)
    if layer is None:
        return False
    layer_index = int(layer["index"])
    image_node = next(
        (
            node
            for node in nodes
            if node.type == "TEX_IMAGE"
            and node.get("killzone_layer_index") == layer_index
            and node.image is not None
        ),
        None,
    )
    if image_node is None:
        return False

    operation = int(layer["operation"])
    # LIGHTMAPCOLOR writes no color. In a same-texture pair the visible color
    # and its light come from the ALPHAADD layer.
    color_layer = next(
        (
            candidate
            for candidate in layer_documents
            if candidate.get("operation") in (0, 5, 8)
            and candidate.get("resource_token") == layer["resource_token"]
        ),
        layer,
    )
    use_v4_8 = use_v4_8 and _uses_vertex_color(color_layer)
    if use_v4_8:
        color_socket, source_alpha_socket = _connect_v4_8_modulation(
            nodes=nodes,
            links=links,
            principled=principled,
            image_node=image_node,
            diagnostic=True,
            use_alpha=color_layer.get("alpha_source_mode") == 1,
        )
    else:
        _replace_input_link(
            links,
            principled.inputs["Base Color"],
            image_node.outputs["Color"],
        )
        _replace_input_link(
            links,
            principled.inputs["Emission Color"],
            image_node.outputs["Color"],
        )
        color_socket = image_node.outputs["Color"]
        source_alpha_socket = image_node.outputs["Alpha"]
    resource_token = layer["resource_token"]
    uses_alpha = (
        operation in (5, 8)
        and len(layer_documents) == 1
    ) or (
        operation in (11, 12)
        and any(
            candidate.get("operation") == 5
            and candidate.get("resource_token") == resource_token
            for candidate in layer_documents[layer_index + 1 :]
        )
    )
    alpha_test_mask = _native_alpha_test_mask(
        nodes=nodes,
        links=links,
        alpha_socket=source_alpha_socket,
        layer=layer,
    )
    opacity_socket: bpy.types.NodeSocket | None
    render_method = "DITHERED"
    if uses_alpha:
        opacity_socket = source_alpha_socket
        if alpha_test_mask is not None:
            opacity_socket = _multiply_alpha_sockets(
                nodes=nodes,
                links=links,
                left=source_alpha_socket,
                right=alpha_test_mask,
                name=(
                    f"Native Layer {layer_index} Preview Alpha Test"
                ),
            )
        # Eevee BLENDED surfaces neither write depth nor sort per fragment,
        # so alpha-tested cutouts (e.g. LIGHTMAPCOLOR foliage) use DITHERED.
        render_method = (
            "DITHERED"
            if operation == 8 or alpha_test_mask is not None
            else "BLENDED"
        )
    elif alpha_test_mask is not None:
        opacity_socket = alpha_test_mask
    else:
        opacity_socket = None

    if opacity_socket is not None:
        _replace_input_link(
            links,
            principled.inputs["Alpha"],
            opacity_socket,
        )
    else:
        for link in tuple(principled.inputs["Alpha"].links):
            links.remove(link)
        principled.inputs["Alpha"].default_value = 1.0

    _connect_emission_surface(
        material=material,
        nodes=nodes,
        links=links,
        color_socket=color_socket,
        alpha_socket=opacity_socket,
        render_method=render_method,
    )

    principled.inputs["Emission Strength"].default_value = 0.35
    operation_name = str(layer["operation_name"])
    material["killzone_layer_images_connected_to_shader"] = True
    material["killzone_preview_mode"] = (
        (
            f"diagnostic-v4-8-color-layer{layer_index}"
            if use_v4_8
            else f"diagnostic-color-layer{layer_index}"
        )
    )
    material["killzone_preview_layer_index"] = layer_index
    material["killzone_preview_operation"] = operation_name
    material["killzone_preview_pixel_format"] = str(
        layer["pixel_format"]
    )
    material["killzone_preview_alpha_connected"] = uses_alpha
    material["killzone_preview_alpha_test"] = int(
        layer.get("alpha_test", 7)
    )
    material["killzone_preview_alpha_reference_byte"] = (
        native_alpha_reference_byte(
            int(layer.get("alpha_reference", 0))
        )
    )
    material["killzone_preview_v4_8_modulation"] = use_v4_8
    if use_v4_8:
        material["killzone_preview_modulation_space"] = "display-gamma"
        material["killzone_preview_display_gamma"] = NATIVE_DISPLAY_GAMMA
    material["killzone_preview_emission_strength"] = 1.0
    material["killzone_shader_profile"] = "artist-approximation"
    material["killzone_shader_status"] = (
        (
            f"Unlit diagnostic decoded color from layer {layer_index} "
            f"{operation_name}, modulated by serialized Native V4-8; "
            "native depth/blend state and lighting remain unreconstructed"
        )
        if use_v4_8
        else (
            f"Unlit diagnostic decoded color from layer {layer_index} "
            f"{operation_name}; native lighting and multi-layer composition "
            "remain unreconstructed"
        )
    )
    return True


def _connect_artist_fallback_preview(
    *,
    material: bpy.types.Material,
    layer_documents: list[Mapping[str, object]],
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    principled: bpy.types.Node,
) -> bool:
    """Show the first decoded visible-color layer of an unresolved material.

    This deliberately ignores the native composition and lighting; it only
    replaces the diagnostic object color with recognizable texture detail.
    """

    documents_by_index = {
        int(layer.get("index", -1)): layer for layer in layer_documents
    }
    candidates = sorted(
        (
            node
            for node in nodes
            if node.type == "TEX_IMAGE"
            and node.image is not None
            and isinstance(node.get("killzone_layer_index"), int)
            and node.get("killzone_image_intent") == "visible-color"
            and str(
                node.get("killzone_coordinate_route_status", "")
            ).startswith("connected-native-uv")
        ),
        key=lambda node: int(node["killzone_layer_index"]),
    )
    if not candidates:
        return False
    image_node = candidates[0]
    layer_index = int(image_node["killzone_layer_index"])
    layer = documents_by_index.get(layer_index, {})

    _replace_input_link(
        links, principled.inputs["Base Color"], image_node.outputs["Color"]
    )
    _replace_input_link(
        links,
        principled.inputs["Emission Color"],
        image_node.outputs["Color"],
    )
    alpha_test_mask = _native_alpha_test_mask(
        nodes=nodes,
        links=links,
        alpha_socket=image_node.outputs["Alpha"],
        layer=layer,
    )
    if alpha_test_mask is not None:
        _replace_input_link(
            links, principled.inputs["Alpha"], alpha_test_mask
        )
    _connect_emission_surface(
        material=material,
        nodes=nodes,
        links=links,
        color_socket=image_node.outputs["Color"],
        alpha_socket=alpha_test_mask,
        render_method="DITHERED",
    )
    material["killzone_layer_images_connected_to_shader"] = True
    material["killzone_preview_mode"] = f"artist-fallback-layer{layer_index}"
    material["killzone_preview_layer_index"] = layer_index
    material["killzone_preview_emission_strength"] = 1.0
    material["killzone_shader_profile"] = "artist-fallback"
    material["killzone_shader_status"] = (
        f"Artist fallback: decoded color of layer {layer_index} "
        f"{layer.get('operation_name', '')} shown unlit; native "
        "multi-layer composition, generated coordinates, and lighting are "
        "not reconstructed"
    )
    return True


def _set_unlit_surface(
    *,
    material: bpy.types.Material,
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    color_socket: bpy.types.NodeSocket,
    filter_socket: bpy.types.NodeSocket,
) -> None:
    """Add light to, and filter, what is behind the surface."""

    output = next(node for node in nodes if node.type == "OUTPUT_MATERIAL")
    emission = _ensure_shader_node(
        nodes, "ShaderNodeEmission", "Killzone Preview Emission"
    )
    emission.label = "Light added to what is behind"
    transparent = _ensure_shader_node(
        nodes, "ShaderNodeBsdfTransparent", "Killzone Preview Transparent"
    )
    transparent.label = "What is behind, filtered"
    add = _ensure_shader_node(
        nodes, "ShaderNodeAddShader", "Killzone Preview Surface Add"
    )
    _replace_input_link(links, emission.inputs["Color"], color_socket)
    _replace_input_link(links, transparent.inputs["Color"], filter_socket)
    _replace_input_link(links, add.inputs[0], emission.outputs["Emission"])
    _replace_input_link(links, add.inputs[1], transparent.outputs["BSDF"])
    _replace_input_link(links, output.inputs["Surface"], add.outputs["Shader"])
    material.surface_render_method = "BLENDED"


def _connect_native_composition(
    *,
    material: bpy.types.Material,
    layer_documents: list[Mapping[str, object]],
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    principled: bpy.types.Node,
    meshes: set[bpy.types.Mesh],
    has_zone_light: bool,
) -> bool:
    """Combine the layers with the game's equations.

    Layers that need something the importer cannot provide, such as
    reflection coordinates, are left out and listed on the material.
    """

    images: dict[int, bpy.types.Node] = {}
    normal_banks: dict[int, bpy.types.Node] = {}
    for node in nodes:
        if node.type != "TEX_IMAGE":
            continue
        layer_index = node.get("killzone_layer_index")
        if isinstance(layer_index, int):
            images[layer_index] = node
        elif node.get("killzone_palette_variant") == "normal":
            name = node.name.removeprefix("Native Layer ")
            normal_banks[int(name.split(" ", 1)[0])] = node
    for layer_index, node in images.items():
        if node.image is None and layer_index in normal_banks:
            node.image = normal_banks[layer_index].image

    plan = plan_native_layers(
        layer_documents,
        image_layers={
            index for index, node in images.items() if node.image is not None
        },
        has_vertex_colors=bool(meshes)
        and all(
            _mesh_material_has_native_v4_8(mesh, material) for mesh in meshes
        ),
        weight_count=min(
            (
                _mesh_material_blend_weight_count(mesh, material)
                for mesh in meshes
            ),
            default=0,
        ),
        has_zone_light=has_zone_light,
    )
    if plan is None:
        return False
    composition = build_native_composition(
        nodes=nodes,
        links=links,
        plan=plan,
        images=images,
        inverted_images=frozenset(
            index
            for index, node in images.items()
            if node.get("killzone_palette_policy") == "complement"
            and node.image is not None
            and node.image.get("killzone_palette_bank") == "complement"
        ),
        display_gamma=NATIVE_DISPLAY_GAMMA,
    )
    if composition is None:
        return False

    _replace_input_link(
        links, principled.inputs["Base Color"], composition.color
    )
    _replace_input_link(
        links, principled.inputs["Emission Color"], composition.color
    )
    principled.inputs["Emission Strength"].default_value = 0.35
    if composition.filter_color is not None:
        _set_unlit_surface(
            material=material,
            nodes=nodes,
            links=links,
            color_socket=composition.color,
            filter_socket=composition.filter_color,
        )
    else:
        if composition.opacity is not None:
            _replace_input_link(
                links, principled.inputs["Alpha"], composition.opacity
            )
        # BLENDED surfaces write no depth in EEVEE, so layers that do in the
        # game need DITHERED.
        _connect_emission_surface(
            material=material,
            nodes=nodes,
            links=links,
            color_socket=composition.color,
            alpha_socket=composition.opacity,
            render_method=(
                "DITHERED"
                if composition.opacity is None
                or any(step.writes_depth for step in plan.steps)
                else "BLENDED"
            ),
        )
    material.use_backface_culling = plan.backface_culling

    composed = [step.index for step in plan.steps]
    missing = [
        [index, reason]
        for index, reason in plan.skipped
        if reason not in ("covered", "texture-without-alpha")
    ]
    material["killzone_layer_images_connected_to_shader"] = True
    material["killzone_preview_mode"] = "composed-layers"
    if composed:
        material["killzone_preview_layer_index"] = composed[0]
    material["killzone_preview_layer_indices_json"] = json.dumps(
        composed, separators=(",", ":")
    )
    material["killzone_preview_skipped_layers_json"] = json.dumps(
        [list(entry) for entry in plan.skipped], separators=(",", ":")
    )
    material["killzone_preview_modulation_space"] = "display-gamma"
    material["killzone_preview_display_gamma"] = NATIVE_DISPLAY_GAMMA
    material["killzone_preview_emission_strength"] = 1.0
    material["killzone_shader_profile"] = (
        "composed-native-layers-incomplete"
        if missing
        else "composed-native-layers"
    )
    material["killzone_shader_unimplemented_state_json"] = json.dumps(
        sorted(
            {f"layer-{index}-{reason}" for index, reason in missing}
            | set(plan.approximations)
            | {"gs-byte-truncation"}
        ),
        separators=(",", ":"),
    )
    material["killzone_shader_status"] = (
        f"Unlit: {len(composed)} of {len(layer_documents)} layers combined "
        "with the game's own blend equations"
        + (
            "; left out: "
            + ", ".join(f"layer {index} ({reason})" for index, reason in missing)
            if missing
            else ""
        )
    )
    return True


def enable_bounded_native_material_previews(
    materials: Iterable[bpy.types.Material],
    objects: Iterable[bpy.types.Object],
    *,
    include_write: bool,
    include_color_diagnostics: bool = False,
    compose_layers: bool = False,
    artist_fallback: bool = False,
    has_zone_light: bool = False,
) -> dict[str, int]:
    """Connect the admitted preview graphs and return per-family counts.

    ``compose_layers`` combines the layers of every material that can be
    reproduced. The single-layer previews are for the others, or for all
    materials without it. ``artist_fallback`` shows a decoded color layer for
    otherwise unresolved materials, labeled as an approximation.
    ``has_zone_light`` says that each object has the light of its place in
    its custom properties.
    """

    native_materials = tuple(materials)
    user_meshes: dict[bpy.types.Material, set[bpy.types.Mesh]] = {
        material: set() for material in native_materials
    }
    for obj in objects:
        if obj.type != "MESH":
            continue
        mesh = obj.data
        for material in mesh.materials:
            if material in user_meshes:
                user_meshes[material].add(mesh)

    counts = {"write": 0, "alphaadd": 0}
    if include_color_diagnostics:
        counts["color"] = 0
    for material in native_materials:
        if not material.get("killzone_core_local_token"):
            continue
        node_tree = material.node_tree
        if node_tree is None:
            continue
        nodes = node_tree.nodes
        links = node_tree.links
        principled = next(
            (
                node
                for node in nodes
                if node.type == "BSDF_PRINCIPLED"
            ),
            None,
        )
        if principled is None:
            continue

        raw_layers = material.get("killzone_layers_json")
        if not isinstance(raw_layers, str):
            continue
        layer_documents = json.loads(raw_layers)

        meshes = user_meshes[material]
        if compose_layers and _connect_native_composition(
            material=material,
            layer_documents=layer_documents,
            nodes=nodes,
            links=links,
            principled=principled,
            meshes=meshes,
            has_zone_light=has_zone_light,
        ):
            counts["composed"] = counts.get("composed", 0) + 1
            continue

        if _connect_diagnostic_native_maskedwrite_alphaadd_preview(
            material=material,
            layer_documents=layer_documents,
            nodes=nodes,
            links=links,
            principled=principled,
        ):
            counts["maskedwrite"] = counts.get("maskedwrite", 0) + 1
            continue

        if include_write:
            write_node = next(
                (
                    node
                    for node in nodes
                    if node.type == "TEX_IMAGE"
                    and node.get("killzone_layer_index") == 0
                    and node.get("killzone_operation") == 0
                    and node.image is not None
                    and str(
                        node.get(
                            "killzone_coordinate_route_status",
                            "",
                        )
                    ).startswith("connected-native-uv")
                ),
                None,
            )
            if write_node is not None and layer_documents:
                layer = layer_documents[0]
                coordinate_route = str(
                    write_node.get(
                        "killzone_coordinate_route_status",
                        "",
                    )
                )
                has_transform = "-transform6f" in coordinate_route
                write_color = write_node.outputs["Color"]
                write_uses_v4_8 = (
                    _uses_vertex_color(layer)
                    and bool(meshes)
                    and all(
                        _mesh_material_has_native_v4_8(mesh, material)
                        for mesh in meshes
                    )
                )
                if write_uses_v4_8:
                    write_color, _ = _connect_v4_8_modulation(
                        nodes=nodes,
                        links=links,
                        principled=principled,
                        image_node=write_node,
                        diagnostic=False,
                        use_alpha=False,
                    )
                    for link in tuple(principled.inputs["Alpha"].links):
                        links.remove(link)
                    principled.inputs["Alpha"].default_value = 1.0
                _replace_input_link(
                    links,
                    principled.inputs["Base Color"],
                    write_color,
                )
                _replace_input_link(
                    links,
                    principled.inputs["Emission Color"],
                    write_color,
                )
                principled.inputs[
                    "Emission Strength"
                ].default_value = 0.35
                alpha_test_mask = _native_alpha_test_mask(
                    nodes=nodes,
                    links=links,
                    alpha_socket=write_node.outputs["Alpha"],
                    layer=layer,
                )
                if alpha_test_mask is not None:
                    _replace_input_link(
                        links,
                        principled.inputs["Alpha"],
                        alpha_test_mask,
                    )
                _connect_emission_surface(
                    material=material,
                    nodes=nodes,
                    links=links,
                    color_socket=write_color,
                    alpha_socket=alpha_test_mask,
                    render_method="DITHERED",
                )
                material[
                    "killzone_preview_base_write_connected"
                ] = True
                material["killzone_preview_emission_strength"] = 1.0
                material[
                    "killzone_layer_images_connected_to_shader"
                ] = True
                material["killzone_preview_mode"] = "layer0-write"
                material["killzone_preview_layer_index"] = 0
                material["killzone_preview_coordinate_route"] = (
                    coordinate_route
                )
                material["killzone_preview_transform_6f_applied"] = (
                    has_transform
                )
                material["killzone_preview_v4_8_modulation"] = (
                    write_uses_v4_8
                )
                material["killzone_preview_alpha_test"] = int(
                    layer.get("alpha_test", 7)
                )
                material["killzone_preview_alpha_reference_byte"] = (
                    native_alpha_reference_byte(
                        int(layer.get("alpha_reference", 0))
                    )
                )
                material["killzone_shader_profile"] = (
                    "bounded-native-preview"
                )
                material["killzone_shader_status"] = (
                    "Unlit "
                    + (
                        "transformed direct-UV "
                        if has_transform
                        else "direct-UV "
                    )
                    + "WRITE preview with native alpha-test "
                    "semantics; native VU lighting and framebuffer state "
                    "remain unreconstructed"
                )
                counts["write"] += 1
                continue

        if include_color_diagnostics:
            has_v4_8 = bool(meshes) and all(
                _mesh_material_has_native_v4_8(mesh, material)
                for mesh in meshes
            )
            exact_alphaadd = (
                len(layer_documents) == 1
                and supports_bounded_native_alphaadd_preview(
                    layer_documents[0]
                )
                and has_v4_8
            )
            if (
                not exact_alphaadd
                and _connect_native_color_diagnostic(
                    material=material,
                    layer_documents=layer_documents,
                    nodes=nodes,
                    links=links,
                    principled=principled,
                    use_v4_8=has_v4_8,
                )
            ):
                counts["color"] += 1
                continue
        if _connect_bounded_native_alphaadd_preview(
            material=material,
            layer_documents=layer_documents,
            nodes=nodes,
            links=links,
            principled=principled,
            meshes=meshes,
        ):
            counts["alphaadd"] += 1
            continue

        if artist_fallback and _connect_artist_fallback_preview(
            material=material,
            layer_documents=layer_documents,
            nodes=nodes,
            links=links,
            principled=principled,
        ):
            counts["fallback"] = counts.get("fallback", 0) + 1

    return counts


def _connect_bounded_native_alphaadd_preview(
    *,
    material: bpy.types.Material,
    layer_documents: list[Mapping[str, object]],
    nodes: bpy.types.Nodes,
    links: bpy.types.NodeLinks,
    principled: bpy.types.Node,
    meshes: set[bpy.types.Mesh],
) -> bool:
    if len(layer_documents) != 1:
        return False
    layer = layer_documents[0]
    if not supports_bounded_native_alphaadd_preview(layer):
        return False
    if not meshes or any(
        not _mesh_material_has_native_v4_8(mesh, material)
        for mesh in meshes
    ):
        return False
    image_node = next(
        (
            node
            for node in nodes
            if node.type == "TEX_IMAGE"
            and node.get("killzone_layer_index") == 0
            and node.get("killzone_operation") == 5
            and node.image is not None
        ),
        None,
    )
    if image_node is None:
        return False

    color_socket, source_alpha_socket = _connect_v4_8_modulation(
        nodes=nodes,
        links=links,
        principled=principled,
        image_node=image_node,
        diagnostic=False,
        use_alpha=layer.get("alpha_source_mode") == 1,
    )
    alpha_test_mask = _native_alpha_test_mask(
        nodes=nodes,
        links=links,
        alpha_socket=source_alpha_socket,
        layer=layer,
    )
    opacity_socket = source_alpha_socket
    if alpha_test_mask is not None:
        opacity_socket = _multiply_alpha_sockets(
            nodes=nodes,
            links=links,
            left=source_alpha_socket,
            right=alpha_test_mask,
            name="Native Layer 0 Preview Alpha Test",
        )
    _connect_emission_surface(
        material=material,
        nodes=nodes,
        links=links,
        color_socket=color_socket,
        alpha_socket=opacity_socket,
        render_method="BLENDED",
    )
    principled.inputs["Emission Strength"].default_value = 0.35
    material["killzone_layer_images_connected_to_shader"] = True
    pixel_format = str(layer["pixel_format"])
    material["killzone_preview_mode"] = (
        f"single-layer-{pixel_format.lower().replace('_', '')}"
        "-alphaadd-v4-8"
    )
    material["killzone_preview_layer_index"] = 0
    material["killzone_preview_pixel_format"] = pixel_format
    material["killzone_preview_source_over"] = True
    material["killzone_preview_ps2_color_one"] = 128
    material["killzone_preview_modulation_space"] = "display-gamma"
    material["killzone_preview_display_gamma"] = NATIVE_DISPLAY_GAMMA
    material["killzone_preview_emission_strength"] = 1.0
    material["killzone_preview_alpha_test"] = int(
        layer.get("alpha_test", 7)
    )
    material["killzone_preview_alpha_reference_byte"] = (
        native_alpha_reference_byte(
            int(layer.get("alpha_reference", 0))
        )
    )
    material["killzone_shader_profile"] = "bounded-native-preview"
    material["killzone_shader_status"] = (
        f"Unlit bounded direct-UV {pixel_format} ALPHAADD preview with "
        "Native V4-8 color/alpha modulation; full runtime lighting "
        "remains unreconstructed"
    )
    return True


def _mesh_material_has_native_v4_8(
    mesh: bpy.types.Mesh,
    material: bpy.types.Material,
) -> bool:
    token = material.get("killzone_core_local_token")
    encoded_presence = mesh.get(
        "killzone_material_v4_8_presence_json"
    )
    if isinstance(token, str) and isinstance(encoded_presence, str):
        presence = json.loads(encoded_presence)
        if token in presence:
            value = presence[token]
            if type(value) is not bool:
                raise ValueError(
                    "Per-material Native V4-8 presence must be Boolean"
                )
            return value
    return mesh.color_attributes.get("Native V4-8") is not None


def _mesh_material_blend_weight_count(
    mesh: bpy.types.Mesh,
    material: bpy.types.Material,
) -> int:
    counts = mesh.get("killzone_material_blend_weight_count_json")
    if not isinstance(counts, str):
        return 0
    token = material.get("killzone_core_local_token")
    return int(json.loads(counts).get(token, 0))


def create_native_materials(
    logical_textures: Iterable[NativeLevelTexture],
    animated_textures: Iterable[NativeAnimatedTexture],
    materials: Iterable[NativeMaterial],
    *,
    selected_texture_tokens: Iterable[int],
    asset_path: str,
    source_path: str | Path | None,
) -> tuple[
    dict[int, bpy.types.Material],
    dict[tuple[int, str], bpy.types.Image],
]:
    textures_by_token = {
        texture.object_id: texture
        for texture in logical_textures
    }
    images_by_token: dict[tuple[int, str], bpy.types.Image] = {}
    existing_images = _existing_level_images()
    for token in sorted(set(selected_texture_tokens)):
        texture = textures_by_token[token]
        if texture.base_rgba is not None:
            images_by_token[(token, "normal")] = _create_level_image(
                texture,
                texture.base_rgba,
                palette_bank="normal",
                level_path=asset_path,
                source_path=source_path,
                existing_images=existing_images,
            )
        if texture.base_rgba_complement is not None:
            images_by_token[(token, "complement")] = _create_level_image(
                texture,
                texture.base_rgba_complement,
                palette_bank="complement",
                level_path=asset_path,
                source_path=source_path,
                existing_images=existing_images,
            )
    animations_by_token = {
        animation.object_id: animation
        for animation in animated_textures
    }
    materials_by_token = {
        material.object_id: _native_material(
            material,
            level_path=asset_path,
            textures_by_token=textures_by_token,
            animations_by_token=animations_by_token,
            images_by_token=images_by_token,
        )
        for material in materials
    }
    # Material nodes keep their images alive. Only images no node samples,
    # such as later AnimatedTexture frames, need a fake user to be saved.
    # Never clear one here: a reused image may have no other user, and
    # Blender drops zero-user images when the file is saved.
    for image in images_by_token.values():
        if image.users == 0:
            image.use_fake_user = True
    return materials_by_token, images_by_token


def _create_level_materials(
    level: NativeLevel,
    *,
    level_path: str,
    source_path: str | Path | None,
    import_textures: bool,
) -> tuple[
    dict[int, bpy.types.Material],
    dict[tuple[int, str], bpy.types.Image],
]:
    return create_native_materials(
        level.logical_textures,
        level.animated_textures,
        level.materials,
        selected_texture_tokens=(
            (
                set(level.material_plan.direct_texture_tokens)
                | set(level.material_plan.instance_texture_tokens)
            )
            if import_textures
            else ()
        ),
        asset_path=level_path,
        source_path=source_path,
    )


def import_native_level_data(
    context: bpy.types.Context,
    level: NativeLevel,
    *,
    level_path: str,
    source_path: str | Path | None = None,
    import_textures: bool = True,
    material_options: NativeMaterialPreviewOptions | None = None,
    progress: Callable[[float], None] | None = None,
    timings: dict[str, float] | None = None,
) -> NativeLevelImportResult:
    material_options = material_options or NativeMaterialPreviewOptions()
    timings = {} if timings is None else timings
    phase_start = time.perf_counter()

    def report(fraction: float) -> None:
        if progress is not None:
            progress(fraction)

    report(0.3)
    scene_collection = context.scene.collection
    display_name = Path(level_path).name.removesuffix(".core")
    root_collection = bpy.data.collections.new(
        f"Killzone {display_name}"
    )
    props_collection = bpy.data.collections.new("Props")
    instance_collection = bpy.data.collections.new("Static Instances")
    collision_instance_collection = bpy.data.collections.new(
        "Collision Mesh Instances"
    )
    states_collection = bpy.data.collections.new("Other States")
    unplaced_collection = bpy.data.collections.new("Models Without A Place")
    areas_collection = bpy.data.collections.new("Lights And Areas")
    scene_collection.children.link(root_collection)
    if level.zones.sky is not None:
        # First, because Blender draws surfaces at the same depth in the order
        # of their collections, and the sky lies behind everything.
        sky_collection = bpy.data.collections.new("Sky")
        root_collection.children.link(sky_collection)
    else:
        sky_collection = None
    root_collection.children.link(props_collection)
    props_collection.children.link(instance_collection)
    props_collection.children.link(collision_instance_collection)
    for collection in (
        states_collection,
        unplaced_collection,
        areas_collection,
    ):
        root_collection.children.link(collection)
    set_native_import_provenance(
        root_collection,
        product="native-map-placement",
        operator="kz.import_map",
        level_placement_context_loaded=True,
    )

    root_collection["killzone_source_path"] = level_path
    root_collection["killzone_core_sha256"] = level.source_core_sha256
    root_collection["killzone_corestream_sha256"] = (
        level.source_corestream_sha256
    )
    root_collection["killzone_physical_packet_count"] = (
        level.physical_packet_count
    )
    root_collection["killzone_physical_triangle_count"] = (
        level.physical_triangle_count
    )
    root_collection["killzone_resource_root_count"] = len(
        level.render_plan.roots
    )
    root_collection["killzone_unplaced_root_count"] = len(
        level.render_plan.unplaced_roots
    )
    root_collection["killzone_instance_triangle_count"] = (
        level.render_plan.instance_triangle_count
    )
    root_collection["killzone_static_prop_count"] = len(level.instances)
    root_collection["killzone_serialized_static_instance_count"] = len(
        level.instances
    )
    root_collection[
        "killzone_selected_static_instance_leaf_occurrence_count"
    ] = sum(
        occurrence.path == "instance"
        for occurrence in level.render_plan.instance_occurrences
    )
    root_collection["killzone_distinct_static_instance_matrix_count"] = len(
        {
            struct.pack("<16f", *instance.matrix)
            for instance in level.instances
        }
    )
    root_collection["killzone_origin_static_instance_count"] = sum(
        instance.matrix[12:15] == (0.0, 0.0, 0.0)
        for instance in level.instances
    )
    root_collection["killzone_collision_mesh_prop_count"] = len(
        level.collision_instances
    )
    root_collection["killzone_serialized_collision_mesh_instance_count"] = (
        len(level.collision_instances)
    )
    root_collection[
        "killzone_selected_collision_mesh_leaf_occurrence_count"
    ] = sum(
        occurrence.path == "collision-instance"
        for occurrence in level.render_plan.instance_occurrences
    )
    root_collection[
        "killzone_distinct_collision_mesh_instance_matrix_count"
    ] = len(
        {
            struct.pack("<16f", *instance.matrix)
            for instance in level.collision_instances
        }
    )
    root_collection["killzone_origin_collision_mesh_instance_count"] = sum(
        instance.matrix[12:15] == (0.0, 0.0, 0.0)
        for instance in level.collision_instances
    )
    root_collection["killzone_animated_prop_count"] = len(
        level.skinned_instances
    )
    placed_count = sum(not placed.state for placed in level.placed_models)
    root_collection["killzone_placed_model_count"] = placed_count
    root_collection["killzone_placed_model_count_by_role_json"] = json.dumps(
        Counter(
            placed.role for placed in level.placed_models if not placed.state
        ),
        sort_keys=True,
        separators=(",", ":"),
    )
    root_collection["killzone_other_state_count"] = (
        len(level.placed_models) - placed_count
    )
    root_collection["killzone_prop_count"] = (
        len(level.instances) + len(level.collision_instances) + placed_count
    )
    root_collection["killzone_null_static_prop_count"] = sum(
        instance.resource_key is None for instance in level.instances
    )
    root_collection["killzone_packet_shapes"] = str(level.packet_shapes)
    root_collection["killzone_physical_texture_count"] = len(
        level.textures
    )
    root_collection["killzone_logical_texture_count"] = len(
        level.logical_textures
    )
    root_collection["killzone_animated_texture_count"] = len(
        level.animated_textures
    )
    root_collection["killzone_animated_texture_frame_count"] = sum(
        len(animation.frames) for animation in level.animated_textures
    )
    root_collection["killzone_selected_material_count"] = len(
        level.materials
    )
    root_collection["killzone_textures_imported"] = import_textures

    fallback_material = native_level_diagnostic_material()
    materials_by_token, images_by_token = _create_level_materials(
        level,
        level_path=level_path,
        source_path=source_path,
        import_textures=import_textures,
    )
    timings["materials_and_images"] = time.perf_counter() - phase_start
    phase_start = time.perf_counter()
    report(0.45)

    builder = NativeLevelObjects(
        level,
        sky_collection=sky_collection,
        materials_by_token=materials_by_token,
        fallback_material=fallback_material,
        report=lambda fraction: report(0.45 + 0.5 * fraction),
    )
    plan = level.render_plan
    scenery: dict[
        NativeObjectKey, list[tuple[int, NativeStaticOccurrence]]
    ] = {}
    placed_parts: dict[
        tuple[NativeObjectKey, str], list[tuple[int, NativeStaticOccurrence]]
    ] = {}
    for index, occurrence in enumerate(
        plan.instance_occurrences + plan.alternate_occurrences
    ):
        if occurrence.instance_key is None:
            raise ValueError("Authored visual occurrence has no instance key")
        if occurrence.path in ("placed", "alternate"):
            key = occurrence.instance_key, occurrence.state
            placed_parts.setdefault(key, []).append((index, occurrence))
        else:
            scenery.setdefault(occurrence.instance_key, []).append(
                (index, occurrence)
            )
    if not set(scenery) <= {
        instance.key
        for instance in (*level.instances, *level.collision_instances)
    }:
        raise ValueError(
            "Static render plan references unknown visual instance keys"
        )
    static_instance_objects = builder.add_scenery(
        level.instances, scenery, instance_collection
    )
    collision_instance_objects = builder.add_scenery(
        level.collision_instances, scenery, collision_instance_collection
    )
    placed_objects, state_objects = builder.add_placed_models(
        props_collection, states_collection, placed_parts
    )
    unplaced_objects = builder.add_unplaced(unplaced_collection)
    grass_objects = builder.add_grass(
        props_collection, states_collection, unplaced_collection
    )
    sky = builder.finish_sky()
    objects = builder.objects
    area_counts = add_native_zones(level, root_collection, areas_collection)
    exclude_collections(
        context, (states_collection, unplaced_collection, areas_collection)
    )

    timings["meshes_and_objects"] = time.perf_counter() - phase_start
    phase_start = time.perf_counter()
    report(0.95)
    preview_counts = enable_bounded_native_material_previews(
        materials_by_token.values(),
        objects,
        include_write=import_textures,
        include_color_diagnostics=import_textures,
        compose_layers=import_textures and material_options.compose_layers,
        artist_fallback=import_textures and material_options.artist_fallback,
        has_zone_light=True,
    )
    if sky is not None:
        builder.finish_sky_materials(sky["killzone_sky_scale"])
    root_collection["killzone_unique_leaf_mesh_count"] = (
        builder.unique_mesh_count
    )
    visible_triangle_count = sum(
        len(obj.data.polygons)
        for obj in objects
        if obj["killzone_path"]
        not in ("alternate", "unplaced", "grass-model")
    )
    visible_triangle_count += builder.grass_triangle_count
    root_collection["killzone_visible_triangle_count"] = visible_triangle_count
    root_collection["killzone_grass_clump_count"] = sum(
        len(grass.clumps) for grass in level.grass
    )
    root_collection["killzone_light_count"] = area_counts["Lights"]
    root_collection["killzone_light_area_count"] = area_counts["Light Areas"]
    root_collection["killzone_fog_area_count"] = area_counts["Fog Areas"]
    root_collection["killzone_static_instance_owner_count"] = len(
        static_instance_objects
    )
    root_collection["killzone_collision_mesh_instance_owner_count"] = len(
        collision_instance_objects
    )
    root_collection["killzone_winding_corrections"] = (
        builder.winding_corrections
    )
    root_collection["killzone_decoded_image_count"] = len(images_by_token)
    root_collection["killzone_bounded_alphaadd_preview_count"] = (
        preview_counts["alphaadd"]
    )
    root_collection["killzone_composed_preview_count"] = (
        preview_counts.get("composed", 0)
    )
    root_collection["killzone_maskedwrite_foliage_preview_count"] = (
        preview_counts.get("maskedwrite", 0)
    )
    root_collection["killzone_write_preview_count"] = preview_counts["write"]
    root_collection["killzone_color_diagnostic_preview_count"] = (
        preview_counts.get("color", 0)
    )
    root_collection["killzone_visible_material_preview_count"] = sum(
        preview_counts.values()
    )
    root_collection["killzone_artist_fallback_preview_count"] = (
        preview_counts.get("fallback", 0)
    )
    timings["material_previews"] = time.perf_counter() - phase_start
    root_collection["killzone_import_timings_json"] = json.dumps(
        {name: round(value, 4) for name, value in timings.items()},
        separators=(",", ":"),
    )
    report(1.0)
    return NativeLevelImportResult(
        level=level,
        root_collection=root_collection,
        props_collection=props_collection,
        instance_collection=instance_collection,
        collision_instance_collection=collision_instance_collection,
        objects=tuple(objects),
        static_instance_objects=tuple(static_instance_objects),
        collision_instance_objects=tuple(collision_instance_objects),
        placed_objects=tuple(placed_objects),
        state_objects=tuple(state_objects),
        unplaced_objects=tuple(unplaced_objects),
        grass_objects=tuple(grass_objects),
        sky_collection=sky_collection,
        sky_object=sky,
        visible_triangle_count=visible_triangle_count,
        unique_mesh_count=builder.unique_mesh_count,
        winding_corrections=builder.winding_corrections,
        native_material_count=len(materials_by_token),
        decoded_image_count=len(images_by_token),
        material_preview_counts=preview_counts,
    )


def import_native_level(
    context: bpy.types.Context,
    source_path: str,
    level_path: str,
    *,
    import_textures: bool = True,
    material_options: NativeMaterialPreviewOptions | None = None,
    progress: Callable[[float], None] | None = None,
) -> NativeLevelImportResult:
    if progress is not None:
        progress(0.0)
    parse_start = time.perf_counter()
    level = load_native_level(
        source_path,
        level_path,
        include_textures=import_textures,
    )
    return import_native_level_data(
        context,
        level,
        level_path=level_path,
        source_path=source_path,
        import_textures=import_textures,
        material_options=material_options,
        progress=progress,
        timings={"parse_and_decode": time.perf_counter() - parse_start},
    )
