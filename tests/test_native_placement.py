# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import unittest

from io_scene_killzone.core.errors import CoreFormatError
from io_scene_killzone.core.native_core_sections import (
    parse_native_core_sections,
)
from io_scene_killzone.core.native_mesh_settings import (
    parse_native_mesh_settings,
)
from io_scene_killzone.core.native_placement import (
    parse_native_placed_models,
)
from tests.support import FixtureCore


def _at(x: float, y: float, z: float, turned: bool = False) -> tuple:
    first, second = (
        ((0.0, 1.0, 0.0, 0.0), (-1.0, 0.0, 0.0, 0.0))
        if turned
        else ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0))
    )
    return (*first, *second, 0.0, 0.0, 1.0, 0.0, x, y, z, 1.0)


def _pickup(core: FixtureCore, token: int, **changes: object) -> None:
    fields = {
        "Data__Mesh_Resource": 0x100,
        "General__Orientation": _at(1.0, 2.0, 3.0),
        "General__Parent": 0,
        "General__Name": "Ammo",
    }
    core.add("PickupAmmo", token, **(fields | changes))


def _placed(core: FixtureCore) -> tuple:
    return parse_native_placed_models(
        *parse_native_core_sections(core.build(), 0)
    )


class PlacementTests(unittest.TestCase):
    def test_finds_a_model_on_the_object_itself(self) -> None:
        core = FixtureCore()
        _pickup(core, 0x10)
        _pickup(core, 0x11, Data__Mesh_Resource=0)
        (pickup,) = _placed(core)
        self.assertEqual(
            (pickup.role, pickup.name, pickup.model_token, pickup.state),
            ("pickup", "Ammo", 0x100, ""),
        )
        self.assertEqual(pickup.matrix, _at(1.0, 2.0, 3.0))

    def test_finds_models_for_other_states_through_the_resource(self) -> None:
        core = FixtureCore()
        core.add(
            "DestructibleObjectInstance",
            0x20,
            General__Resource=0x21,
            General__Orientation=_at(0.0, 0.0, 0.0),
            General__Parent=0,
            General__Name="Crate",
        )
        core.add(
            "DestructibleObjectResource",
            0x21,
            General__Normal_Mesh_Resource=0x101,
            General__Destructed_Mesh_Resource=0x102,
        )
        self.assertEqual(
            [(entry.state, entry.model_token) for entry in _placed(core)],
            [("", 0x101), ("destroyed", 0x102)],
        )

    def test_a_control_point_stands_in_its_area(self) -> None:
        core = FixtureCore()
        core.add(
            "DominationSwitchInstance",
            0x30,
            General__Resource=0x31,
            General__TriggerArea=0x32,
            General__Parent=0,
            General__Name="Point",
        )
        core.add(
            "DominationSwitchResource",
            0x31,
            Resources__Neutral_Mesh=0x101,
            Resources__ISA_Mesh=0x102,
            Resources__Helghast_Mesh=0x103,
        )
        core.add(
            "TriggerArea", 0x32, General__Orientation=_at(7.0, 8.0, 9.0)
        )
        placed = _placed(core)
        self.assertEqual(
            [entry.state for entry in placed], ["", "isa", "helghast"]
        )
        self.assertEqual(
            {entry.matrix for entry in placed}, {_at(7.0, 8.0, 9.0)}
        )

    def test_moves_an_object_along_with_its_parent(self) -> None:
        core = FixtureCore()
        _pickup(core, 0x10, General__Parent=0x40)
        core.add("Elevator", 0x40, General__Orientation=_at(10.0, 0, 0, True))
        (pickup,) = _placed(core)
        # The parent turns X into Y and Y into -X, and then moves.
        self.assertEqual(pickup.matrix, _at(8.0, 1.0, 3.0, True))

    def test_reads_the_clip_that_a_level_starts_with(self) -> None:
        core = FixtureCore()
        core.add(
            "SimpleAnimatingSkinnedMeshInstance",
            0x50,
            General__Resource=0x100,
            General__Orientation=_at(0.0, 0.0, 0.0),
            General__Parent=0,
            General__Name="",
            Animation__Default_Animation=0x200,
        )
        (door,) = _placed(core)
        self.assertEqual(door.role, "animated")
        self.assertEqual(door.default_animation_token, 0x200)

    def test_rejects_a_missing_resource(self) -> None:
        core = FixtureCore()
        core.add(
            "WeaponPickupInstance",
            0x60,
            General__Resource=0x61,
            General__Orientation=_at(0.0, 0.0, 0.0),
            General__Parent=0,
            General__Name="Rifle",
        )
        with self.assertRaisesRegex(CoreFormatError, "resolves to 0 objects"):
            _placed(core)


class MeshSettingsTests(unittest.TestCase):
    @staticmethod
    def _settings(sort_mode: int) -> dict:
        core = FixtureCore()
        core.add(
            "RegularStaticMeshResource",
            0x10,
            Sorting__Sort_Order=7,
            Lighting__Prelit=True,
            Lighting__Receives_Dynamic_Shadows=True,
            Lighting__Cast_Static_Shadows=False,
            Lighting__Cast_Dynamic_Shadows=False,
            Sorting__Sort_Mode=sort_mode,
            Visibility__Maximum_visible_distance=120.0,
        )
        return parse_native_mesh_settings(
            *parse_native_core_sections(core.build(), 0)
        )

    def test_reads_order_light_and_distance(self) -> None:
        (settings,) = self._settings(2).values()
        self.assertEqual((settings.sort_order, settings.sort_mode), (7, 2))
        self.assertTrue(settings.prelit)
        self.assertTrue(settings.receives_dynamic_shadows)
        self.assertFalse(settings.casts_dynamic_shadows)
        self.assertEqual(settings.maximum_visible_distance, 120.0)

    def test_rejects_an_unknown_sort_mode(self) -> None:
        with self.assertRaisesRegex(CoreFormatError, "sort mode 3"):
            self._settings(3)


if __name__ == "__main__":
    unittest.main()
