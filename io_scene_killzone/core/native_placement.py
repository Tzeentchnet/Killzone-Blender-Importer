# SPDX-License-Identifier: GPL-3.0-or-later

"""Find what a level places besides plain scenery, and where.

Pickups, destructible objects, doors, flags and similar objects hold a matrix
of their own. Most name a resource, which in turn names the model. Plain
scenery (``StaticMeshInstance`` and ``CollisionMeshInstance``) has its own
parsers in ``native_level``.
"""

from __future__ import annotations

from dataclasses import dataclass

from .core_format import CoreHeader
from .errors import CoreFormatError
from .native_core_sections import (
    NativeCoreFields,
    NativeCoreObject,
    NativeCoreSection,
    NativeObjectKey,
)

_MATRIX = "General.Orientation"


@dataclass(frozen=True, slots=True)
class NativePlacer:
    """How one type names its models.

    ``model`` is a field of the placed object, or of the resource that the
    object names. ``alternates`` are models of the same resource for other
    states, which the game shows in place of the first.
    """

    role: str
    model: str
    through_resource: bool = False
    alternates: tuple[tuple[str, str], ...] = ()


_DESTRUCTIBLE = NativePlacer(
    "destructible",
    "General.Normal Mesh Resource",
    True,
    (("destroyed", "General.Destructed Mesh Resource"),),
)
_SENSOR = NativePlacer("sensor", "Resources.Model", True)

NATIVE_PLACERS = {
    "PickupAmmo": NativePlacer("pickup", "Data.Mesh Resource"),
    "PickupHandGrenades": NativePlacer("pickup", "Data.Mesh Resource"),
    "PickupHealth": NativePlacer("pickup", "Data.Mesh Resource"),
    "WeaponPickupInstance": NativePlacer(
        "pickup", "Settings.Mesh Resource", True
    ),
    "DestructibleObjectInstance": _DESTRUCTIBLE,
    "DestructibleObjectiveInstance": _DESTRUCTIBLE,
    "PhysicsObjectInstance": NativePlacer(
        "physics", "General.Mesh Resource", True
    ),
    "FlagInstance": NativePlacer(
        "flag",
        "Neutral Resources.Mesh",
        True,
        (
            ("isa", "ISA Resources.Mesh Standing"),
            ("helghast", "Helghast Resources.Mesh Standing"),
        ),
    ),
    "DominationSwitchInstance": NativePlacer(
        "control-point",
        "Resources.Neutral Mesh",
        True,
        (
            ("isa", "Resources.ISA Mesh"),
            ("helghast", "Resources.Helghast Mesh"),
        ),
    ),
    "LaserSensorInstance": _SENSOR,
    "ProximitySensorInstance": _SENSOR,
    "SimpleAnimatingSkinnedMeshInstance": NativePlacer(
        "animated", "General.Resource"
    ),
    "ToggleObject": NativePlacer("toggle", "General.Resource"),
}


@dataclass(frozen=True, slots=True)
class NativePlacedModel:
    key: NativeObjectKey
    object_id: int
    type_name: str
    role: str
    name: str
    # Empty for the state that a level starts with.
    state: str
    model_token: int
    # The clip that the game plays from the start of the level, or 0.
    default_animation_token: int
    parent_token: int
    # Row vectors with the translation last, with the parent's included.
    matrix: tuple[float, ...]


def _multiply(
    first: tuple[float, ...], second: tuple[float, ...]
) -> tuple[float, ...]:
    """The matrix that applies ``first`` and then ``second``."""

    return tuple(
        sum(first[row + i] * second[i * 4 + column] for i in range(4))
        for row in range(0, 16, 4)
        for column in range(4)
    )


def parse_native_placed_models(
    header: CoreHeader,
    sections: tuple[NativeCoreSection, ...],
) -> tuple[NativePlacedModel, ...]:
    """Return every placed model in file order, alternates after their first.

    An object without a model is left out.
    """

    owners: dict[int, list[tuple[NativeCoreSection, NativeCoreObject]]] = {}
    for section in sections:
        for obj in section.objects:
            owners.setdefault(obj.object_id, []).append((section, obj))

    def fields_of(token: int, label: str) -> NativeCoreFields:
        matches = owners.get(token, ())
        if len(matches) != 1:
            raise CoreFormatError(
                f"{label} token 0x{token:08X} resolves to {len(matches)} "
                "objects"
            )
        return NativeCoreFields(header, *matches[0])

    result: list[NativePlacedModel] = []
    for section in sections:
        placer = NATIVE_PLACERS.get(section.type_name)
        if placer is None:
            continue
        for obj in section.objects:
            label = f"{section.type_name} 0x{obj.object_id:08X}"
            fields = NativeCoreFields(header, section, obj)
            models = fields
            if placer.through_resource:
                resource = fields.word("General.Resource")
                if resource == 0:
                    continue
                models = fields_of(resource, f"{label} resource")
            states = [("", models.word(placer.model))] + [
                (state, models.word(name)) for state, name in placer.alternates
            ]
            if not any(token for _, token in states):
                continue

            # A control point stands in the middle of the area around it, and
            # has no matrix of its own.
            place = (
                fields_of(
                    fields.word("General.TriggerArea"), f"{label} area"
                )
                if section.type_name == "DominationSwitchInstance"
                else fields
            )
            matrix = place.matrix(_MATRIX)
            parent = fields.word("General.Parent")
            if parent:
                # The object is stored relative to the one it is attached to.
                matrix = _multiply(
                    matrix, fields_of(parent, f"{label} parent").matrix(_MATRIX)
                )
            animation = (
                fields.word("Animation.Default Animation")
                if "Animation.Default Animation" in fields
                else 0
            )
            name = fields.string("General.Name")
            result.extend(
                NativePlacedModel(
                    key=obj.key,
                    object_id=obj.object_id,
                    type_name=section.type_name,
                    role=placer.role,
                    name=name,
                    state=state,
                    model_token=token,
                    default_animation_token=animation,
                    parent_token=parent,
                    matrix=matrix,
                )
                for state, token in states
                if token
            )
    return tuple(result)
