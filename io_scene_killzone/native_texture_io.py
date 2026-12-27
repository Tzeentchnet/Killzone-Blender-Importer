# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import hashlib
from pathlib import Path, PurePosixPath

import bpy

from .core.archive_source import KillzoneArchiveSource
from .core.errors import CoreFormatError
from .core.native_core_files import read_native_core_files
from .core.native_core_sections import (
    parse_native_core_sections,
    validate_native_corestream,
)
from .core.native_level_material import (
    decode_level_texture_pixels,
    parse_level_textures,
)
from .core.native_texture import NativeTexture, parse_native_texture
from .native_blender_data import create_packed_rgba_image


def create_native_texture_image(
    texture: NativeTexture,
    *,
    source_path: str | Path,
    asset_path: str,
) -> bpy.types.Image:
    image_name = PurePosixPath(asset_path).stem or texture.name
    image = create_packed_rgba_image(
        image_name,
        texture.rgba,
        texture.width,
        texture.height,
        colorspace="sRGB",
    )
    image.use_fake_user = True
    image["kz_archive_source"] = str(Path(source_path).resolve())
    image["kz_archive_path"] = PurePosixPath(asset_path).as_posix()
    image["kz_core_variant"] = texture.header.variant
    image["kz_native_encoding"] = "core-v1-psmt8-csm1"
    image["kz_native_export_supported"] = False
    image["kz_original_core_sha256"] = texture.source_sha256
    image["kz_decoded_rgba_sha256"] = hashlib.sha256(
        texture.rgba
    ).hexdigest()
    image["kz_pixels_packed"] = True
    return image


def _import_core_texture(
    source_path: str | Path,
    asset_path: str,
    name: str,
    token: int,
) -> bpy.types.Image:
    files = read_native_core_files(source_path, asset_path)
    header, sections = parse_native_core_sections(
        files.core, len(files.corestream)
    )
    validate_native_corestream(header, files.corestream)
    _, textures = parse_level_textures(
        (
            obj
            for section in sections
            for obj in section.objects
            if obj.type_name == "Texture" and obj.object_id == token
        ),
        files.corestream,
        decode_pixels=False,
    )
    if not textures:
        raise CoreFormatError(f"{asset_path} has no texture 0x{token:08X}")
    texture = decode_level_texture_pixels(
        textures[0],
        include_complement=False,
        glow_palette=files.glow_palette,
    )
    if texture.base_rgba is None:
        raise CoreFormatError(f"Texture {name!r} has no picture")
    image = create_packed_rgba_image(
        name,
        texture.base_rgba,
        texture.width,
        texture.height,
        colorspace="sRGB",
    )
    image.use_fake_user = True
    image["kz_archive_source"] = str(Path(source_path).resolve())
    image["kz_archive_path"] = PurePosixPath(asset_path).as_posix()
    image["kz_texture_token"] = f"0x{token:08X}"
    image["kz_core_variant"] = header.variant
    image["kz_native_encoding"] = texture.pixel_format_name
    image["kz_native_export_supported"] = False
    image["kz_original_core_sha256"] = hashlib.sha256(files.core).hexdigest()
    image["kz_decoded_rgba_sha256"] = hashlib.sha256(
        texture.base_rgba
    ).hexdigest()
    image["kz_pixels_packed"] = True
    return image


def import_native_texture(
    source_path: str | Path,
    asset_path: str,
    *,
    texture_name: str = "",
    texture_token: int = 0,
) -> bpy.types.Image:
    """Import a file that is one texture, or one of several in a file."""

    if texture_token:
        return _import_core_texture(
            source_path, asset_path, texture_name, texture_token
        )
    with KillzoneArchiveSource(source_path) as source:
        entry = source.load_catalog().entry_by_path(asset_path)
        texture = parse_native_texture(
            source.read_entry_range(entry, 0, entry.size)
        )
        resolved_source = source.source_path
    return create_native_texture_image(
        texture,
        source_path=resolved_source,
        asset_path=asset_path,
    )
