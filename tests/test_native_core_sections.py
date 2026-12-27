# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

from dataclasses import replace
import struct
import unittest

from io_scene_killzone.core.errors import CoreFormatError
from io_scene_killzone.core.native_core_sections import (
    iter_native_core_fields,
    parse_native_core_sections,
    validate_native_corestream,
)
from tests.support import (
    create_fixture_core,
    create_fixture_core_body,
    create_fixture_section,
)

_STRINGS = (
    "RenderZone",
    "General.Points",
    "Fog.Color",
    "General.Name",
    "Zone 7",
    "General.Lights",
    "General.Height",
    "General.Shape",
    "General.Behind shape",
    "Fog.Enabled",
)
_STRING = 0xFFFFFFFF
_FLOAT = 0x464C4F41
_ARRAY = 0x80000000
_PROPERTIES = (
    (_STRINGS.index("Fog.Enabled"), 0x424F4F4C, 0x10000001),
    (_STRINGS.index("General.Points"), 0x434F4F52 | _ARRAY, 0x40000008),
    (_STRINGS.index("Fog.Color"), 0x434F4C52, 0x40000004),
    (_STRINGS.index("General.Name"), 0x53545220, _STRING),
    (_STRINGS.index("General.Lights"), 0x434FD245 | _ARRAY, 0x40000004),
    (_STRINGS.index("General.Height"), _FLOAT, 0x40000004),
    (_STRINGS.index("General.Shape"), 0x434F52C5, 0x40000004),
    (_STRINGS.index("General.Behind shape"), _FLOAT, 0x40000004),
)


def _blob(points: int, lights: tuple[int, ...]) -> bytes:
    return (
        # The number of elements of each array comes first.
        struct.pack("<2I", points, len(lights))
        + b"\x01\0\0\0"
        + b"".join(struct.pack("<2f", index, -index) for index in range(points))
        + bytes((10, 20, 30, 128))
        + struct.pack("<I", _STRINGS.index("Zone 7"))
        + struct.pack(f"<{len(lights)}I", *lights)
        + struct.pack("<f", 2.5)
        + struct.pack("<2f", 7.0, 8.0)
    )


def _core(*sections: bytes) -> bytes:
    return create_fixture_core(
        _STRINGS, body=create_fixture_core_body(*sections)
    )


def _zones() -> bytes:
    return create_fixture_section(
        0,
        ((0xA1, _blob(2, (5, 6, 7)), 0, 0), (0xA2, _blob(0, ()), 0, 0)),
        properties=_PROPERTIES,
        has_identity=False,
        has_streams=False,
    )


class CoreSectionTests(unittest.TestCase):
    def test_reads_every_section_in_order(self) -> None:
        streamed = create_fixture_section(0, ((0xB1, b"12345", 0x40, 8),))
        identified = create_fixture_section(
            0, ((0xC1, b"abc", 0, 0),), has_streams=False
        )
        _, sections = parse_native_core_sections(
            _core(_zones(), streamed, identified), 0x48
        )
        self.assertEqual(
            [section.directory_kind for section in sections],
            ["compact", "expanded", "bone-map"],
        )
        self.assertEqual(
            [obj.object_id for s in sections for obj in s.objects],
            [0xA1, 0xA2, 0xB1, 0xC1],
        )
        self.assertEqual(sections[1].objects[0].blob, b"12345")
        self.assertEqual(sections[1].objects[0].stream_size, 8)
        self.assertIsNone(sections[2].objects[0].stream_group)
        # There is no gap, and no object starts off a 16-byte boundary.
        for section, following in zip(sections, sections[1:]):
            self.assertEqual(section.end_offset, following.offset)
            self.assertEqual((section.data_offset + 4) % 16, 0)

    def test_rejects_what_the_chain_does_not_explain(self) -> None:
        zones = _zones()
        good = _core(zones)
        broken = {
            "after its end marker": good + b"\0",
            "chain is truncated": good[:-4],
            "do not follow its directory": _core(
                struct.pack("<I", struct.unpack_from("<I", zones)[0] + 4)
                + zones[4:]
            ),
            "outside the CoreStream": _core(
                create_fixture_section(0, ((1, b"", 0x40, 9),))
            ),
        }
        for message, core in broken.items():
            with self.subTest(message):
                with self.assertRaisesRegex(CoreFormatError, message):
                    parse_native_core_sections(core, 0x48)

    def test_reads_fields_by_name(self) -> None:
        header, sections = parse_native_core_sections(_core(_zones()), 0)
        first, second = (
            fields
            for _, fields in iter_native_core_fields(
                header, sections, "RenderZone"
            )
        )
        self.assertTrue(first.flag("Fog.Enabled"))
        self.assertEqual(
            first.array("General.Points", "2f"), ((0.0, 0.0), (1.0, -1.0))
        )
        self.assertEqual(first.color("Fog.Color"), (30, 20, 10, 128))
        self.assertEqual(first.string("General.Name"), "Zone 7")
        self.assertEqual(first.tokens("General.Lights"), (5, 6, 7))
        # Fields behind an array move with its number of elements.
        self.assertEqual(first.float("General.Height"), 2.5)
        self.assertEqual(second.float("General.Height"), 2.5)
        self.assertEqual(second.tokens("General.Lights"), ())

    def test_does_not_guess_behind_nested_records(self) -> None:
        header, sections = parse_native_core_sections(_core(_zones()), 0)
        _, fields = next(
            iter_native_core_fields(header, sections, "RenderZone")
        )
        self.assertEqual(fields.records("General.Shape")[1], 1)
        self.assertIn("General.Shape", fields)
        self.assertNotIn("General.Behind shape", fields)
        with self.assertRaisesRegex(CoreFormatError, "no readable field"):
            fields.float("General.Behind shape")
        with self.assertRaisesRegex(CoreFormatError, "another shape"):
            fields.word("General.Shape")

    def test_only_files_of_variant_1_have_no_stream(self) -> None:
        stream = b"<CoreStreamData>" + bytes(0x30)
        header, _ = parse_native_core_sections(_core(_zones()), 0)
        validate_native_corestream(header, stream)
        for damaged, message in (
            (b"", "missing"),
            (stream[:-1], "truncated"),
            (b"X" + stream[1:], "magic"),
            (stream[:-1] + b"X", "reserved"),
        ):
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(CoreFormatError, message),
            ):
                validate_native_corestream(header, damaged)
        alone = replace(header, variant=1)
        validate_native_corestream(alone, b"")
        with self.assertRaisesRegex(CoreFormatError, "has no CoreStream"):
            validate_native_corestream(alone, stream)


if __name__ == "__main__":
    unittest.main()
