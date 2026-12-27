# SPDX-License-Identifier: GPL-3.0-or-later

"""Read the names and the heads of characters."""

from __future__ import annotations

from dataclasses import dataclass
import struct

from .core_format import CoreHeader
from .errors import CoreFormatError
from .native_core_sections import (
    NativeCoreFields,
    NativeCoreObject,
    NativeCoreSection,
    iter_native_core_fields,
)

# The second one is for the characters that the menu shows.
_TYPE_NAMES = ("HumanoidActorResource", "MenuCharacterSelectResource")
_MODEL_SET_SIZE = 16


@dataclass(frozen=True, slots=True)
class NativeCharacter:
    name: str
    model_token: int
    # 0 if the head is a part of the model, or the character has none. The
    # game swaps it for the second one while the face moves.
    head_token: int = 0
    expressive_head_token: int = 0


def discover_native_characters(
    header: CoreHeader,
    sections: tuple[NativeCoreSection, ...],
) -> tuple[NativeCharacter, ...]:
    """Return every named character that has a model."""

    result: list[NativeCharacter] = []
    for type_name in _TYPE_NAMES:
        for obj, fields in iter_native_core_fields(
            header, sections, type_name
        ):
            name = fields.string("General.Name")
            model_token = fields.word("General.BaseModel")
            if name and model_token:
                result.append(
                    NativeCharacter(
                        name,
                        model_token,
                        *(
                            _heads(obj, fields)
                            if type_name == _TYPE_NAMES[0]
                            else ()
                        ),
                    )
                )
    return tuple(result)


def _heads(
    obj: NativeCoreObject, fields: NativeCoreFields
) -> tuple[int, int]:
    """What follows the first list of records, which has no names.

    That is the expressions, the usual head, and one that can show them. Only
    characters that the player sees from the inside have a second list, and
    those have no head.
    """

    offset, count = fields.records("General.Model Sets")
    (hit_model_count,) = struct.unpack_from("<I", obj.blob, 4)
    if hit_model_count:
        return 0, 0
    offset = -(-(offset + count * _MODEL_SET_SIZE) // 4) * 4
    if offset + 12 > len(obj.blob):
        raise CoreFormatError(
            f"{obj.type_name} 0x{obj.object_id:08X} is truncated"
        )
    _, head, expressive_head = struct.unpack_from("<3I", obj.blob, offset)
    return head, expressive_head
