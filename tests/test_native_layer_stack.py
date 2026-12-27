# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import unittest

from io_scene_killzone.core.native_layer_stack import (
    native_material_is_culled,
    plan_native_layers,
)


_WRITE, _ALPHAMUL, _ALPHAADD, _WRITEMASK, _MASKEDWRITE = 0, 3, 5, 7, 8
_LMC, _LMI, _DOT3, _SHADOW, _STENCIL = 11, 13, 18, 19, 20


def _layer(index: int, operation: int, **changes: object) -> dict[str, object]:
    document: dict[str, object] = {
        "index": index,
        "kind": "texture",
        "operation": operation,
        "culling_mode": 0,
        "z_write": 1,
        "framebuffer_selector": 1,
        "alpha_test": 7,
        "alpha_reference": 0,
        "texture_enabled": 1,
        "color_source_mode": 0,
        "alpha_source_mode": 0,
        "coordinate_selector": 0,
        "alpha_scalar": 255,
        "fade_mode": 0,
        "pixel_format": "INDEX_8",
    }
    document.update(changes)
    return document


def _plan(*layers: dict[str, object], **options: object):
    settings = {
        "image_layers": range(len(layers)),
        "has_vertex_colors": True,
        "weight_count": 3,
    }
    settings.update(options)
    return plan_native_layers(layers, **settings)


class NativeLayerStackTests(unittest.TestCase):
    def test_baked_light_multiplies_by_double_texture_alpha(self) -> None:
        plan = _plan(_layer(0, _WRITE), _layer(1, _DOT3, alpha_scalar=51))
        base, light = plan.steps
        self.assertEqual((base.action, base.amount), ("paint", "full"))
        self.assertEqual((light.action, light.amount), ("multiply", "alpha"))
        self.assertEqual(light.texture_alpha, "double")
        # The operation ignores the layer's own alpha.
        self.assertEqual(light.alpha_scale, 1.0)
        self.assertEqual(plan.skipped, ())

    def test_light_and_alpha_sources_are_separate(self) -> None:
        for source, uses_color in (
            (0, False), (1, True), (2, False), (3, True), (4, True), (5, False),
        ):
            plan = _plan(_layer(0, _WRITE, color_source_mode=source))
            self.assertEqual(plan.steps[0].uses_vertex_color, uses_color)
            self.assertEqual(plan.steps[0].alpha_source, "one")
            without = _plan(
                _layer(0, _WRITE, color_source_mode=source),
                has_vertex_colors=False,
            )
            self.assertFalse(without.steps[0].uses_vertex_color)
        # The culling byte has nothing to do with light.
        plan = _plan(_layer(0, _WRITE, culling_mode=1, color_source_mode=0))
        self.assertFalse(plan.steps[0].uses_vertex_color)

    def test_transparent_write_ignores_its_texture_alpha(self) -> None:
        (step,) = _plan(_layer(0, _WRITE, alpha_scalar=51)).steps
        self.assertEqual((step.amount, step.texture_alpha), ("alpha", "none"))
        self.assertAlmostEqual(step.alpha_scale, 0.2)

    def test_leaves_out_what_cannot_be_shown(self) -> None:
        plan = _plan(
            _layer(0, _WRITE),
            _layer(1, _LMI, coordinate_selector=10),
            _layer(2, _STENCIL),
            _layer(3, _ALPHAADD, alpha_source_mode=6),
            _layer(4, _MASKEDWRITE, pixel_format="RGB_888"),
            _layer(5, _ALPHAADD, pixel_format="GLOW_8"),
            _layer(6, _DOT3),
            image_layers=(0, 1, 2, 3, 4, 6),
            weight_count=2,
        )
        self.assertEqual([step.index for step in plan.steps], [0, 6])
        self.assertEqual(
            plan.skipped,
            (
                (1, "generated-coordinates"),
                (2, "shadow-operation"),
                (3, "no-blend-weights"),
                (4, "texture-without-alpha"),
                (5, "glow-palette"),
            ),
        )

    def test_drops_layers_below_an_opaque_one(self) -> None:
        plan = _plan(
            _layer(0, _ALPHAADD, alpha_source_mode=4),
            _layer(1, _WRITE),
            _layer(2, _DOT3),
        )
        self.assertEqual([step.index for step in plan.steps], [1, 2])
        self.assertEqual(plan.skipped, ((0, "covered"),))

    def test_a_surface_that_only_reflects_is_clear(self) -> None:
        plan = _plan(
            _layer(0, _LMC), _layer(1, _LMI, coordinate_selector=8)
        )
        self.assertEqual([step.action for step in plan.steps], ["store"])
        self.assertEqual(plan.skipped, ((1, "generated-coordinates"),))
        plan = _plan(_layer(0, _ALPHAADD, coordinate_selector=9))
        self.assertEqual(plan.steps, ())
        plan = _plan(_layer(0, _MASKEDWRITE, pixel_format="RGB_888"))
        self.assertEqual(plan.steps, ())
        (step,) = _plan(_layer(0, _SHADOW)).steps
        self.assertEqual((step.action, step.stores_alpha), ("store", True))

    def test_a_missing_layer_that_covers_everything_is_not_clear(self) -> None:
        self.assertIsNone(_plan(_layer(0, _WRITE, coordinate_selector=8)))
        self.assertIsNone(_plan(_layer(0, _ALPHAADD), image_layers=()))
        self.assertIsNone(_plan(_layer(0, _STENCIL)))

    def test_a_material_without_all_fields_has_no_plan(self) -> None:
        self.assertIsNone(_plan())
        incomplete = _layer(0, _WRITE)
        del incomplete["culling_mode"]
        self.assertIsNone(_plan(incomplete))

    def test_game_culls_only_what_covers_nothing(self) -> None:
        opaque = _layer(0, _WRITE, culling_mode=1)
        tested = _layer(0, _WRITE, culling_mode=1, alpha_test=4)
        self.assertFalse(native_material_is_culled((opaque,)))
        self.assertTrue(native_material_is_culled((tested,)))
        self.assertFalse(
            native_material_is_culled((_layer(0, _WRITE, alpha_test=4),))
        )
        # Layers for both sides are culled even if they are opaque.
        other = _layer(1, _WRITE, culling_mode=2)
        self.assertTrue(native_material_is_culled((opaque, other)))

        self.assertTrue(_plan(tested).backface_culling)
        self.assertFalse(_plan(opaque).backface_culling)
        plan = _plan(opaque, other)
        self.assertFalse(plan.backface_culling)
        self.assertEqual([s.side for s in plan.steps], ["front", "back"])

    def test_reports_approximations(self) -> None:
        plan = _plan(
            _layer(0, _WRITE, color_source_mode=4),
            _layer(1, _ALPHAADD, fade_mode=2, kind="animated_texture"),
            _layer(2, _WRITEMASK, color_source_mode=2),
        )
        self.assertEqual(
            plan.approximations,
            (
                "distance-fade-shown-complete",
                "first-frame-of-animated-texture",
                "light-zone-brightness-shown-as-1",
            ),
        )

    def test_adding_a_full_color_does_not_read_alpha(self) -> None:
        (step,) = _plan(
            _layer(0, _ALPHAMUL, framebuffer_selector=0)
        ).steps
        self.assertEqual((step.action, step.amount), ("add", "full"))
        self.assertFalse(step.reads_alpha)


if __name__ == "__main__":
    unittest.main()
