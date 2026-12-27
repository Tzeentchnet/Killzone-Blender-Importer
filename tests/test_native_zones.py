# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

from dataclasses import replace
import math
import struct
import unittest

from io_scene_killzone.core.errors import CoreFormatError
from io_scene_killzone.core.native_core_sections import (
    NativeObjectKey,
    parse_native_core_sections,
)
from io_scene_killzone.core.native_zones import (
    NativeLight,
    NativeLightBox,
    NativeLightZone,
    NativeRenderZone,
    NativeZones,
    native_light_at,
    native_lights_at,
    native_view_at,
    parse_native_zones,
)
from tests.support import FixtureCore, FixtureRecords


_IDENTITY = (
    *(1.0, 0.0, 0.0, 0.0),
    *(0.0, 1.0, 0.0, 0.0),
    *(0.0, 0.0, 1.0, 0.0),
    *(0.0, 0.0, 0.0, 1.0),
)
_AXES = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
_KEY = NativeObjectKey(0, 0)


def _light(kind: str, color: int, intensity: float = 1.0) -> NativeLight:
    return NativeLight(
        key=_KEY,
        object_id=1,
        name="",
        kind=kind,
        matrix=_IDENTITY,
        diffuse=(color, 0, 0, 0),
        ambient=(0, color, 0, 0),
        intensity=intensity,
        falloff="none",
    )


def _light_zone(
    half_extent: float, priority: int, *lights: int
) -> NativeLightZone:
    return NativeLightZone(
        key=_KEY,
        object_id=2,
        name="",
        boxes=(
            NativeLightBox(
                axes=_AXES, center=(0.0,) * 3, half_extents=(half_extent,) * 3
            ),
        ),
        lights=lights,
        fade_distance=2.0,
        priority=priority,
    )


def _render_zone(size: float, priority: int, **changes) -> NativeRenderZone:
    zone = NativeRenderZone(
        key=_KEY,
        object_id=3,
        name="",
        outline=((-size, -size), (size, -size), (size, size), (-size, size)),
        height=1.0,
        # Reaches from 0 to 100 upwards.
        matrix=(*_IDENTITY[:10], 100.0, *_IDENTITY[11:]),
        far_plane=100.0,
        fog_enabled=True,
        fog_start=10.0,
        fog_end=50.0,
        fog_start_density=0.0,
        fog_end_density=1.0,
        fog_color=(100, 50, 0, 128),
        fade_distance=4.0,
        priority=priority,
        filter_name="",
    )
    return replace(zone, **changes)


class ZoneParserTests(unittest.TestCase):
    @staticmethod
    def _core(shape: int = 0, light: int = 0x10) -> bytes:
        core = FixtureCore()
        core.add(
            "DirectionalLight",
            0x10,
            General__Name="Sun",
            General__Orientation=_IDENTITY,
            # The file stores blue first.
            Color__Diffuse=bytes((1, 2, 3, 4)),
            Color__Ambient=bytes((5, 6, 7, 8)),
            Color__Intensity=0.5,
            General__Falloff_Type=2,
        )
        core.add(
            "LightZone",
            0x20,
            General__Name="Hall",
            General__Shapes=FixtureRecords(
                1,
                struct.pack(
                    "<I15f",
                    shape,
                    *(value for axis in _AXES for value in axis),
                    *(1.0, 2.0, 3.0),
                    *(4.0, 5.0, 6.0),
                ),
            ),
            General__Lights=[light],
            General__Fade_distance=1.5,
            General__Priority=0xFFFFFFFD,
        )
        core.add(
            "SkyScene",
            0x30,
            Objects__Nonmoving_objects=[0x40, 0x41],
            Objects__Moving_objects=[0x42],
            Camera__Near_plane=1.0,
            Camera__Far_plane=2000.0,
        )
        return core.build()

    def test_reads_lights_areas_and_sky(self) -> None:
        zones = parse_native_zones(*parse_native_core_sections(self._core(), 0))
        (light,) = zones.lights
        self.assertEqual((light.kind, light.name), ("directional", "Sun"))
        self.assertEqual(light.diffuse, (3, 2, 1, 4))
        self.assertEqual(light.ambient, (7, 6, 5, 8))
        self.assertEqual(light.falloff, "square")
        self.assertEqual(light.direction, (0.0, 1.0, 0.0))
        (area,) = zones.light_zones
        self.assertEqual((area.name, area.lights), ("Hall", (0,)))
        self.assertEqual((area.fade_distance, area.priority), (1.5, -3))
        self.assertEqual(area.boxes[0].center, (1.0, 2.0, 3.0))
        self.assertEqual(area.boxes[0].half_extents, (4.0, 5.0, 6.0))
        self.assertEqual(zones.sky.around_camera_tokens, (0x40, 0x41))
        self.assertEqual(zones.sky.in_level_tokens, (0x42,))

    def test_rejects_unknown_shapes_and_missing_lights(self) -> None:
        for changes, message in (
            ({"shape": 1}, "unknown shape"),
            ({"light": 0x11}, "names a missing light"),
        ):
            with self.subTest(message):
                with self.assertRaisesRegex(CoreFormatError, message):
                    parse_native_zones(
                        *parse_native_core_sections(self._core(**changes), 0)
                    )


class LightTests(unittest.TestCase):
    def test_light_depends_on_the_side(self) -> None:
        # It shines along +Y, so on surfaces that face -Y.
        zones = NativeZones(lights=(_light("directional", 255, 0.5),))
        light = native_light_at(zones, (0.0, 0.0, 0.0))
        self.assertEqual(light[2], (0.5, 0.5, 0.0))
        for side in (0, 1, 3, 4, 5):
            self.assertEqual(light[side], (0.0, 0.5, 0.0))

    def test_an_omni_light_only_has_an_ambient_color(self) -> None:
        zones = NativeZones(lights=(_light("omni", 255),))
        self.assertEqual(
            native_light_at(zones, (0.0, 0.0, 0.0)), ((0.0, 1.0, 0.0),) * 6
        )

    def test_no_side_gets_more_than_all_light(self) -> None:
        zones = NativeZones(lights=(_light("omni", 255),) * 3)
        self.assertEqual(
            native_light_at(zones, (0.0, 0.0, 0.0))[0], (0.0, 1.0, 0.0)
        )

    def test_the_highest_priority_counts_and_fades_at_its_edge(self) -> None:
        zones = NativeZones(
            lights=(_light("omni", 10), _light("omni", 20)),
            light_zones=(_light_zone(20.0, 1, 0), _light_zone(5.0, 2, 1)),
        )
        for x, expected in (
            (0.0, ((1, 1.0),)),
            (4.0, ((1, 0.5), (0, 0.5))),
            (10.0, ((0, 1.0),)),
            # Outside of all areas, every light of the level counts.
            (90.0, ((0, 1.0), (1, 1.0))),
        ):
            with self.subTest(x=x):
                self.assertEqual(
                    native_lights_at(zones, (x, 0.0, 0.0)), expected
                )


class FogTests(unittest.TestCase):
    def test_fog_follows_the_area(self) -> None:
        zones = NativeZones(
            render_zones=(
                _render_zone(50.0, 1, fog_end=90.0, far_plane=200.0),
                _render_zone(10.0, 2, fog_color=(200, 150, 0, 128)),
            )
        )
        view = native_view_at(zones, (0.0, 0.0, 50.0))
        self.assertEqual(view.far_plane, 100.0)
        self.assertEqual((view.fog.start, view.fog.end), (10.0, 50.0))

        # One of four metres inside the smaller area.
        view = native_view_at(zones, (9.0, 0.0, 50.0))
        self.assertAlmostEqual(view.far_plane, 175.0)
        self.assertAlmostEqual(view.fog.end, 80.0)
        self.assertEqual(
            tuple(round(value, 4) for value in view.fog.color),
            (125.0, 75.0, 0.0),
        )

        # Above all areas.
        view = native_view_at(zones, (0.0, 0.0, 101.0))
        self.assertEqual((view.far_plane, view.fog), (80.0, None))

    def test_looks_in_the_axes_of_the_area(self) -> None:
        half = math.sqrt(0.5)
        turned = (
            *(half, half, 0.0, 0.0),
            *(-half, half, 0.0, 0.0),
            *(0.0, 0.0, 100.0, 0.0),
            *(500.0, 0.0, 0.0, 1.0),
        )
        zones = NativeZones(render_zones=(_render_zone(10.0, 1, matrix=turned),))
        # The corner of the turned square points along X.
        self.assertIsNotNone(native_view_at(zones, (513.0, 0.0, 50.0)).fog)
        self.assertIsNone(native_view_at(zones, (508.0, 8.0, 50.0)).fog)
        self.assertIsNone(native_view_at(zones, (13.0, 0.0, 50.0)).fog)

    def test_an_area_can_be_clear(self) -> None:
        zones = NativeZones(
            render_zones=(_render_zone(10.0, 1, fog_enabled=False),)
        )
        view = native_view_at(zones, (0.0, 0.0, 50.0))
        self.assertEqual((view.far_plane, view.fog), (100.0, None))


if __name__ == "__main__":
    unittest.main()
