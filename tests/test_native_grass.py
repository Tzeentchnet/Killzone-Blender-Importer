# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import math
import struct
import unittest

from io_scene_killzone.core.errors import CoreFormatError
from io_scene_killzone.core.native_core_sections import (
    parse_native_core_sections,
)
from io_scene_killzone.core.native_grass import (
    NativeClump,
    NativeGrass,
    parse_native_grass,
)
from tests.support import FixtureCore, FixtureRecords, create_fixture_grass

_CLUMP = (100, -50, 25, 128, 0, 0, 0, 127, 255, 51, 0)


def _parse(
    nodes: FixtureRecords, clump_count: int, *, is_drawn: bool = True
) -> tuple[NativeGrass, ...]:
    core = FixtureCore()
    core.add(
        "Grass",
        0x99,
        General__Name="Field",
        Sorting__Sort_Order=3,
        Sorting__Sort_Mode=2,
        Generated__Nodes=nodes,
        Generated__Clumps=FixtureRecords(
            clump_count, bytes((is_drawn,)) + bytes(15)
        ),
    )
    header, sections = parse_native_core_sections(core.build(), 0)
    return parse_native_grass(header, sections)


class GrassTests(unittest.TestCase):
    def _near(self, actual: object, expected: object) -> None:
        for first, second in zip(actual, expected, strict=True):
            self.assertAlmostEqual(first, second, places=5)

    def test_reads_clumps_and_what_follows_them(self) -> None:
        other = (0, 0, 0, 64, 255, 0, 127, 1, 0, 0, 0)
        (grass,) = _parse(create_fixture_grass(_CLUMP, other), 2)
        self.assertEqual(
            (grass.object_id, grass.name, grass.model_token),
            (0x99, "Field", 0x77),
        )
        self.assertEqual((grass.sort_order, grass.sort_mode), (3, 2))
        self.assertTrue(grass.is_drawn)
        self.assertEqual(grass.maximum_visible_distance, 60.0)
        self.assertEqual(grass.wind_distance, 15.0)
        self.assertAlmostEqual(grass.wind_angle, math.pi / 4)
        first, second = grass.clumps
        self._near(first.position, (2.0, -1.0, 0.5))
        self._near(first.color, (1.0, 0.2, 0.0))
        self.assertEqual((first.scale, first.angle), (2.0, 0.0))
        self.assertEqual(second.scale, 1.0)
        self.assertAlmostEqual(second.angle, math.tau)
        self._near(second.up, (0.0, 1.0, 1 / 127))

    def test_one_object_can_be_switched_off(self) -> None:
        nodes = create_fixture_grass(_CLUMP)
        self.assertFalse(_parse(nodes, 1, is_drawn=False)[0].is_drawn)

    def test_skips_objects_without_clumps(self) -> None:
        self.assertEqual(_parse(FixtureRecords(0, b""), 0), ())

    def test_rejects_what_cannot_be_a_clump(self) -> None:
        with self.assertRaisesRegex(CoreFormatError, "Grass 0x00000099.*trun"):
            _parse(create_fixture_grass(_CLUMP), 9)
        for index, value in ((3, 0), (7, 0), (7, -127)):
            clump = (*_CLUMP[:index], value, *_CLUMP[index + 1 :])
            with (
                self.subTest(clump=clump),
                self.assertRaisesRegex(CoreFormatError, "upright"),
            ):
                _parse(create_fixture_grass(clump), 1)
        damaged = create_fixture_grass(_CLUMP)
        data = damaged.data[:-4] + struct.pack("<f", math.nan)
        with self.assertRaisesRegex(CoreFormatError, "not finite"):
            _parse(FixtureRecords(damaged.count, data), 1)

    def test_stands_as_in_the_game(self) -> None:
        def matrix(angle: float, up=(0.0, 0.0, 1.0)) -> tuple[float, ...]:
            return NativeClump(
                (5.0, 6.0, 7.0), 2.0, angle, up, (1.0, 1.0, 1.0)
            ).matrix

        # Row vectors. The scale counts twice along the Y axis.
        self._near(
            matrix(0.0),
            (
                *(2.0, 0.0, 0.0, 0.0),
                *(0.0, 4.0, 0.0, 0.0),
                *(0.0, 0.0, 2.0, 0.0),
                *(5.0, 6.0, 7.0, 1.0),
            ),
        )
        # A larger angle turns it clockwise, seen from above.
        self._near(matrix(math.tau / 4 + 1e-6)[:3], (0.0, -2.0, 0.0))
        self._near(matrix(math.tau / 2 + 1e-6)[:3], (-2.0, 0.0, 0.0))
        self._near(matrix(math.tau * 3 / 4 + 1e-6)[:3], (0.0, 2.0, 0.0))
        # On a slope, X stays level and Z follows the slope.
        sloped = matrix(0.0, (0.0, 0.6, 0.8))
        self._near(sloped[:3], (2.0, 0.0, 0.0))
        self._near(sloped[4:7], (0.0, 3.2, -2.4))
        self._near(sloped[8:11], (0.0, 1.2, 1.6))


if __name__ == "__main__":
    unittest.main()
