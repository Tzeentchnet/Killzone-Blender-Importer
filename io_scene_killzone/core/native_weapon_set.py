# SPDX-License-Identifier: GPL-3.0-or-later

"""Read weapon names from ``WeaponModelSetResource`` objects."""

from __future__ import annotations

from dataclasses import dataclass

from .core_format import CoreHeader
from .errors import CoreFormatError
from .native_core_sections import NativeCoreSection, iter_native_core_fields

_TYPE_NAME = "WeaponModelSetResource"


@dataclass(frozen=True, slots=True)
class NativeWeaponModelSet:
    name: str
    model_token: int
    first_person: bool


def discover_native_weapon_model_sets(
    header: CoreHeader,
    sections: tuple[NativeCoreSection, ...],
) -> tuple[NativeWeaponModelSet, ...]:
    """Return every named weapon model set with a non-null model.

    These names only label models, so an object without the expected fields is
    skipped instead of failing the caller.
    """

    result: list[NativeWeaponModelSet] = []
    for _, fields in iter_native_core_fields(header, sections, _TYPE_NAME):
        try:
            name = fields.string("General.Name")
            model_token = fields.word("General.Model")
            first_person = fields.flag("General.First person")
        except CoreFormatError:
            continue
        if name and model_token:
            result.append(
                NativeWeaponModelSet(name, model_token, first_person)
            )
    return tuple(result)
