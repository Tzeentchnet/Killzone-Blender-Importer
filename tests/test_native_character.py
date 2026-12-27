# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import struct
import unittest
from unittest import mock

from io_scene_killzone.core import native_skinned_model
from io_scene_killzone.core.native_asset_catalog import (
    _character_names_by_token,
)
from io_scene_killzone.core.native_character import (
    NativeCharacter,
    discover_native_characters,
)
from io_scene_killzone.core.native_core_sections import (
    parse_native_core_sections,
)
from io_scene_killzone.core.native_skinned_model import (
    parse_native_skinned_model,
)
from tests.support import FixtureCore, FixtureRecords
from tests.test_native_weapons import (
    FIRST_PERSON_MODEL,
    WORLD_MODEL,
    make_weapon_core,
)

BODY, HEAD, SPEAKING_HEAD, EXPRESSIONS = 0x10, 0x20, 0x21, 0x30


def _character(
    core: FixtureCore, token: int, name: str, *, sets: int, hit_models: int
) -> None:
    core.add(
        "HumanoidActorResource",
        token,
        General__Name=name,
        General__BaseModel=BODY,
        General__Model_Sets=FixtureRecords(
            sets,
            bytes((255,)) * 16 * sets
            + struct.pack("<3I", EXPRESSIONS, HEAD, SPEAKING_HEAD),
        ),
        General__HitModel=FixtureRecords(hit_models, bytes(16 * hit_models)),
    )


class CharacterTests(unittest.TestCase):
    def test_finds_the_head_after_the_model_sets(self) -> None:
        core = FixtureCore()
        _character(core, 1, "ISA.3rd.NCO", sets=0, hit_models=0)
        _character(core, 2, "ISA.3rd.Hakha", sets=3, hit_models=0)
        _character(core, 3, "Player.1st.Hakha", sets=1, hit_models=2)
        header, sections = parse_native_core_sections(core.build(), 0)
        self.assertEqual(
            discover_native_characters(header, sections),
            (
                NativeCharacter("ISA.3rd.NCO", BODY, HEAD, SPEAKING_HEAD),
                NativeCharacter("ISA.3rd.Hakha", BODY, HEAD, SPEAKING_HEAD),
                NativeCharacter("Player.1st.Hakha", BODY),
            ),
        )

    def test_names_models_after_their_characters(self) -> None:
        self.assertEqual(
            _character_names_by_token(
                "lumps/menuscript.frontend.core",
                (
                    NativeCharacter("Helghast.3rd.Soldier.Variant2", BODY),
                    NativeCharacter("ISA.3rd.Hakha", BODY + 1, HEAD),
                    NativeCharacter("Hakha", BODY + 2),
                ),
            ),
            {
                BODY: "Helghast 3rd Soldier Variant 2",
                BODY + 1: "ISA 3rd Hakha",
                BODY + 2: "Menuscript Frontend Hakha",
                HEAD: "ISA 3rd Hakha Head",
            },
        )

    def test_a_model_comes_with_its_head(self) -> None:
        core, stream = make_weapon_core()

        def load(*characters: NativeCharacter):
            with mock.patch.object(
                native_skinned_model,
                "discover_native_characters",
                return_value=characters,
            ):
                return parse_native_skinned_model(
                    core, stream, root_token=FIRST_PERSON_MODEL
                )

        alone = load(NativeCharacter("Other", 0x99, WORLD_MODEL))
        self.assertEqual(alone.linked_parts, ())
        model = load(NativeCharacter("Hakha", FIRST_PERSON_MODEL, WORLD_MODEL))
        self.assertEqual(model.root_token, FIRST_PERSON_MODEL)
        self.assertEqual(model.selected_leaf_keys, alone.selected_leaf_keys)
        self.assertEqual(len(model.linked_parts), 1)
        self.assertGreater(model.triangle_count, alone.triangle_count)
        # Nothing says which of two different heads to take.
        both = load(
            NativeCharacter("Hakha", FIRST_PERSON_MODEL, WORLD_MODEL),
            NativeCharacter("Twin", FIRST_PERSON_MODEL, HEAD),
        )
        self.assertEqual(both.linked_parts, ())


if __name__ == "__main__":
    unittest.main()
