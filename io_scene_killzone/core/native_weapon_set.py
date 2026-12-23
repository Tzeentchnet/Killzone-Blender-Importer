# SPDX-License-Identifier: GPL-3.0-or-later

"""Read weapon names from ``WeaponModelSetResource`` compound sections."""

from __future__ import annotations

from dataclasses import dataclass
import struct

from .core_format import CoreHeader

_TYPE_NAME = "WeaponModelSetResource"
_SECTION_HEADER = struct.Struct("<5I")
_PROPERTY = struct.Struct("<4I")
# One 48-byte compound directory entry follows the (1, 1) section prefix.
_DIRECTORY_SIZE = 0x30
# The serialized object starts after a zero word and seven link words.
_OBJECT_DELTA = 0x20
_NAME_OFFSET = 0x10
_MODEL_OFFSET = 0x14
_FIRST_PERSON_OFFSET = 0x30
_MAX_PROPERTIES = 256


@dataclass(frozen=True, slots=True)
class NativeWeaponModelSet:
    name: str
    model_token: int
    first_person: bool


def discover_native_weapon_model_sets(
    core_data: bytes,
    header: CoreHeader,
) -> tuple[NativeWeaponModelSet, ...]:
    """Return every named weapon model set with a non-null model.

    These names only label models, so a section outside the validated framing
    is skipped instead of failing the caller.
    """

    names = tuple(value.utf8 for value in header.strings)
    type_indices = {
        index for index, name in enumerate(names) if name == _TYPE_NAME
    }
    if not type_indices:
        return ()
    body = core_data[header.body_offset :]
    result: list[NativeWeaponModelSet] = []
    for offset in range(0, len(body) - _SECTION_HEADER.size + 1, 4):
        data_offset, type_index, object_count, _, property_count = (
            _SECTION_HEADER.unpack_from(body, offset)
        )
        descriptors = offset + _SECTION_HEADER.size
        prefix = descriptors + property_count * _PROPERTY.size
        if (
            type_index not in type_indices
            or object_count != 1
            or not 0 < property_count <= _MAX_PROPERTIES
            or data_offset
            != prefix + 8 + _DIRECTORY_SIZE - offset
        ):
            continue
        start = offset + data_offset + _OBJECT_DELTA
        if start + _FIRST_PERSON_OFFSET >= len(body):
            continue
        offsets: dict[str | None, int] = {}
        for index in range(property_count):
            name_index, _, _, field_offset = _PROPERTY.unpack_from(
                body, descriptors + index * _PROPERTY.size
            )
            if name_index < len(names):
                offsets[names[name_index]] = field_offset
        if (
            struct.unpack_from("<2I", body, prefix) != (1, 1)
            or offsets.get("General.Model") != _MODEL_OFFSET
            or offsets.get("General.First person") != _FIRST_PERSON_OFFSET
        ):
            continue
        name_index, model_token = struct.unpack_from(
            "<2I", body, start + _NAME_OFFSET
        )
        first_person = body[start + _FIRST_PERSON_OFFSET]
        name = names[name_index] if name_index < len(names) else None
        if not name or model_token == 0 or first_person not in (0, 1):
            continue
        result.append(
            NativeWeaponModelSet(name, model_token, bool(first_person))
        )
    return tuple(result)
