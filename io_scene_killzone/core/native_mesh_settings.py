# SPDX-License-Identifier: GPL-3.0-or-later

"""Read how the game draws each mesh: its order, light and distance."""

from __future__ import annotations

from dataclasses import dataclass

from .core_format import CoreHeader
from .errors import CoreFormatError
from .native_core_sections import (
    NativeCoreFields,
    NativeCoreSection,
    NativeObjectKey,
)

_TYPES = ("RegularStaticMeshResource", "RegularSkinnedMeshResource")


@dataclass(frozen=True, slots=True)
class NativeMeshSettings:
    # The game draws all meshes of one order before the next, and within an
    # order by mode: 0 as they come, 1 the nearest first, 2 the nearest last.
    sort_order: int
    sort_mode: int
    prelit: bool
    receives_dynamic_shadows: bool
    casts_static_shadows: bool
    casts_dynamic_shadows: bool
    # The game multiplies this by 1.4356 with its usual field of view.
    maximum_visible_distance: float


def parse_native_mesh_settings(
    header: CoreHeader,
    sections: tuple[NativeCoreSection, ...],
) -> dict[NativeObjectKey, NativeMeshSettings]:
    result = {}
    for section in sections:
        if section.type_name not in _TYPES:
            continue
        for obj in section.objects:
            fields = NativeCoreFields(header, section, obj)
            sort_mode = fields.word("Sorting.Sort Mode")
            if sort_mode > 2:
                raise CoreFormatError(
                    f"{section.type_name} 0x{obj.object_id:08X} has unknown "
                    f"sort mode {sort_mode}"
                )
            result[obj.key] = NativeMeshSettings(
                sort_order=fields.word("Sorting.Sort Order"),
                sort_mode=sort_mode,
                prelit=fields.flag("Lighting.Prelit"),
                receives_dynamic_shadows=fields.flag(
                    "Lighting.Receives Dynamic Shadows"
                ),
                casts_static_shadows=fields.flag(
                    "Lighting.Cast Static Shadows"
                ),
                casts_dynamic_shadows=fields.flag(
                    "Lighting.Cast Dynamic Shadows"
                ),
                maximum_visible_distance=fields.float(
                    "Visibility.Maximum visible distance"
                ),
            )
    return result
