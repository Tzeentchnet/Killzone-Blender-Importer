# SPDX-License-Identifier: GPL-3.0-or-later

"""Regression tests for the ``allweapons.default.core`` model structures.

The fixture reproduces, without game data, what kept every retail weapon out
of the model list: byte-identical meshes repeated under one token, weapons
whose only geometry is a LinkedStaticMeshResource, and named model sets.
"""

from __future__ import annotations

from pathlib import PurePosixPath
import struct
from types import SimpleNamespace
import unittest
from unittest import mock

from io_scene_killzone.core import native_asset_catalog
from io_scene_killzone.core.errors import CoreFormatError
from io_scene_killzone.core.native_level import (
    NativeCoreObject,
    NativeObjectKey,
    collapse_equivalent_mesh_resources,
    parse_native_core_sections,
)
from io_scene_killzone.core.native_skinned_model import (
    discover_native_skinned_model_roots,
    parse_native_skinned_model,
)
from io_scene_killzone.core.native_static_model import (
    parse_native_static_model,
)
from io_scene_killzone.core.native_weapon_set import (
    discover_native_weapon_model_sets,
)
from tests.support import (
    create_fixture_core,
    create_fixture_core_body,
    create_fixture_menu_core,
    create_fixture_section,
)
from tests.test_native_level import _make_packet
from tests.test_native_skinned import (
    _make_regular_resource,
    _make_skeleton_blob,
)

SKELETON = 0x4444
SKINNED_LEAF = 0x3333
STATIC_LEAF = 0x2222
STATIC_MULTI = 0x2223
LINK = 0x6601
WORLD_MODEL = 0x6602
FIRST_PERSON_MODEL = 0x6603
FACE_MODEL = 0x6604
FACE = 0x6605
CORE_PATH = "localcache.ps2/lumps/allweapons.default.core"

_STRINGS = (
    "WeaponModelSetResource",
    "Material",
    "Skeleton",
    "RegularStaticMeshResource",
    "MultiStaticMeshResource",
    "LinkedStaticMeshResource",
    "RegularSkinnedMeshResource",
    "MultiSkinnedMeshResource",
    "SkinnedBlendShapeResource",
    "Child",
    "M82",
    "General.Name",
    "General.Model",
    "General.First person",
)
_IDENTITY = (
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
)  # fmt: skip


def _static_resource() -> tuple[bytes, bytes]:
    packet = _make_packet((0x69, 0x6F, 0x65))
    bounds = (-1, -1, 0, 1, 1, 0)
    stream = bytearray(0x20 + len(packet))
    struct.pack_into("<I6hB", stream, 0, 0x20, *bounds, 0)
    stream[0x20:] = packet
    blob = bytearray(0x40)
    blob += struct.pack("<3I", 1, len(stream), 1)
    blob += struct.pack("<IIHBB6h", 0x5556, 2, 1, 1, 0, *bounds)
    blob += bytes(4)
    blob += struct.pack("<16f4f", *_IDENTITY, 1.0, 1.0, 1.0, 1.0)
    return bytes(blob), bytes(stream)


def _linked_static(bone_name_index: int) -> bytes:
    blob = bytearray(0x80)
    struct.pack_into("<2I", blob, 0x24, SKELETON, STATIC_LEAF)
    struct.pack_into("<16f", blob, 0x2C, *_IDENTITY)
    struct.pack_into("<2I", blob, 0x6C, bone_name_index, 1)
    return bytes(blob)


def _multi_skinned(*children: int) -> bytes:
    blob = bytearray(0x2C)
    struct.pack_into("<I", blob, 0, len(children))
    struct.pack_into("<I", blob, 0x28, SKELETON)
    return bytes(blob) + struct.pack(f"<{len(children)}I", *children)


def _expanded_section(
    type_name: str,
    objects: tuple[tuple[int, bytes, int, int], ...],
) -> bytes:
    return create_fixture_section(_STRINGS.index(type_name), objects)


def _weapon_set_section(
    name: str, model_token: int, *, first_person: bool
) -> bytes:
    return create_fixture_section(
        _STRINGS.index("WeaponModelSetResource"),
        (
            (
                0x7000 + model_token,
                struct.pack(
                    "<2I?3x", _STRINGS.index(name), model_token, first_person
                ),
                0,
                0,
            ),
        ),
        properties=(
            (_STRINGS.index("General.Name"), 0x53545220, 0xFFFFFFFF),
            (_STRINGS.index("General.Model"), 0x434FD245, 0x40000004),
            (_STRINGS.index("General.First person"), 0x424F4F4C, 0x10000001),
        ),
        has_stream_group=True,
    )


def make_weapon_core(
    *,
    bone_scale: float = 1.0,
    bone_name: str = "Child",
    conflicting_copy: bool = False,
    has_stream: bool = True,
    has_face: bool = False,
) -> tuple[bytes, bytes]:
    """Build a two-weapon Core with every leaf mesh serialized twice.

    Without a stream, the meshes hold what it has otherwise.
    """

    skeleton = bytearray(_make_skeleton_blob())
    # The child's inverse-bind basis follows the 0x30 block offset, the 0x40
    # packed header, and the root transform.
    basis = [bone_scale if index % 4 == 0 else 0.0 for index in range(9)]
    struct.pack_into("<9f", skeleton, 0xA0, *basis)
    material = bytes(0x18) + struct.pack("<2I", 0x12345678, 0)
    stream = bytearray(b"<CoreStreamData>" + bytes(0x30))

    def mesh(
        token: int, blob: bytes, payload: bytes
    ) -> tuple[int, bytes, int, int]:
        if not has_stream:
            # Behind the number of chunks, and the size of the only one.
            return token, blob[:0x48] + payload + blob[0x48:], 0, 0
        stream.extend(bytes((-len(stream)) & 0xF))
        offset = len(stream)
        stream.extend(payload)
        return token, blob, offset, len(payload)

    static_blob, static_stream = _static_resource()
    skinned_blob, skinned_stream = _make_regular_resource()
    repeated_stream = bytearray(static_stream)
    if conflicting_copy:
        # Differs only in the owned CoreStream bytes, not in the definition.
        repeated_stream[-0x20] ^= 0x01
    sections = (
        _weapon_set_section("M82", WORLD_MODEL, first_person=False),
        _weapon_set_section("M82", FIRST_PERSON_MODEL, first_person=True),
        _weapon_set_section("M82", 0, first_person=True),
        _expanded_section(
            "Material",
            ((0x5555, material, 0, 0), (0x5556, material, 0, 0)),
        ),
        _expanded_section("Skeleton", ((SKELETON, bytes(skeleton), 0, 0),)),
        _expanded_section(
            "RegularStaticMeshResource",
            (mesh(STATIC_LEAF, static_blob, static_stream),),
        ),
        _expanded_section(
            "RegularSkinnedMeshResource",
            (mesh(SKINNED_LEAF, skinned_blob, skinned_stream),),
        ),
        _expanded_section(
            "RegularStaticMeshResource",
            (mesh(STATIC_LEAF, static_blob, bytes(repeated_stream)),),
        ),
        _expanded_section(
            "RegularSkinnedMeshResource",
            (mesh(SKINNED_LEAF, skinned_blob, skinned_stream),),
        ),
        _expanded_section(
            "MultiStaticMeshResource",
            (
                (
                    STATIC_MULTI,
                    struct.pack("<I", 1)
                    + bytes(0x24)
                    + struct.pack("<I", STATIC_LEAF),
                    0,
                    0,
                ),
            ),
        ),
        _expanded_section(
            "LinkedStaticMeshResource",
            ((LINK, _linked_static(_STRINGS.index(bone_name)), 0, 0),),
        ),
        _expanded_section(
            "MultiSkinnedMeshResource",
            (
                (WORLD_MODEL, _multi_skinned(LINK), 0, 0),
                (FIRST_PERSON_MODEL, _multi_skinned(SKINNED_LEAF), 0, 0),
            ),
        ),
    )
    if has_face:
        face = bytes(0x24) + struct.pack("<2I", SKELETON, SKINNED_LEAF)
        sections += (
            _expanded_section(
                "SkinnedBlendShapeResource",
                # What follows are the expressions, which are not read.
                ((FACE, face + bytes(range(1, 17)), 0, 0),),
            ),
            _expanded_section(
                "MultiSkinnedMeshResource",
                ((FACE_MODEL, _multi_skinned(FACE), 0, 0),),
            ),
        )
    core = create_fixture_core(
        _STRINGS,
        variant=5 if has_stream else 1,
        trailing_padding=8 if has_stream else 0,
        body=create_fixture_core_body(*sections),
    )
    return core, bytes(stream) if has_stream else b""


def _reader(stream: bytes):
    return lambda offset, size: stream[offset : offset + size]


class RepeatedMeshResourceTests(unittest.TestCase):
    def _object(
        self,
        index: int,
        *,
        blob: bytes = b"definition",
        offset: int = 0,
        type_name: str = "RegularStaticMeshResource",
    ) -> NativeCoreObject:
        return NativeCoreObject(
            key=NativeObjectKey(0x100 * (index + 1), 0),
            type_name=type_name,
            object_id=STATIC_LEAF,
            blob_offset=0,
            blob=blob,
            identity_words=None,
            stream_offset=offset,
            stream_size=4,
        )

    def test_keeps_first_of_byte_identical_copies(self) -> None:
        objects = (self._object(0), self._object(1, offset=4))
        self.assertEqual(
            collapse_equivalent_mesh_resources(objects, _reader(b"AAAAAAAA")),
            objects[:1],
        )

    def test_keeps_copies_with_different_stream_or_definition(self) -> None:
        streams = (self._object(0), self._object(1, offset=4))
        self.assertEqual(
            collapse_equivalent_mesh_resources(streams, _reader(b"AAAABBBB")),
            streams,
        )
        blobs = (self._object(0), self._object(1, blob=b"other"))
        self.assertEqual(
            collapse_equivalent_mesh_resources(blobs, _reader(b"AAAA")),
            blobs,
        )

    def test_leaves_other_types_alone(self) -> None:
        objects = tuple(
            self._object(index, type_name="Texture") for index in range(2)
        )
        self.assertEqual(
            collapse_equivalent_mesh_resources(objects, _reader(b"AAAA")),
            objects,
        )


class WeaponModelTests(unittest.TestCase):
    def test_repeated_tokens_need_verified_stream_bytes(self) -> None:
        core, stream = make_weapon_core()
        _, sections = parse_native_core_sections(core, len(stream))
        with self.assertRaisesRegex(CoreFormatError, "resolves to 2"):
            discover_native_skinned_model_roots(sections)
        roots = discover_native_skinned_model_roots(
            sections, read_stream=_reader(stream)
        )
        self.assertEqual(
            [root.object_id for root in roots],
            [WORLD_MODEL, FIRST_PERSON_MODEL],
        )
        self.assertEqual(roots[0].linked_static_tokens, (STATIC_LEAF,))
        self.assertEqual(roots[1].linked_static_tokens, ())

    def test_loads_repeated_skinned_and_static_leaves(self) -> None:
        core, stream = make_weapon_core()
        skinned = parse_native_skinned_model(
            core, stream, root_token=FIRST_PERSON_MODEL
        )
        self.assertEqual(skinned.triangle_count, 1)
        self.assertEqual(skinned.linked_parts, ())
        static = parse_native_static_model(
            core, stream, root_token=STATIC_MULTI
        )
        self.assertEqual(static.triangle_count, 2)

    def _geometry(self, model) -> list[object]:
        return [
            (packet.vertices, packet.triangles)
            for node in model.resources
            if node.regular is not None
            for packet in node.regular.packets
        ]

    def test_loads_meshes_from_a_file_without_a_stream(self) -> None:
        for parse, token in (
            (parse_native_static_model, STATIC_MULTI),
            (parse_native_skinned_model, FIRST_PERSON_MODEL),
        ):
            with self.subTest(parse=parse.__name__):
                usual = parse(*make_weapon_core(), root_token=token)
                own = parse(
                    *make_weapon_core(has_stream=False), root_token=token
                )
                self.assertGreater(own.triangle_count, 0)
                self.assertEqual(self._geometry(own), self._geometry(usual))

    def test_a_face_is_its_plain_mesh(self) -> None:
        core, stream = make_weapon_core(has_face=True)
        face = parse_native_skinned_model(core, stream, root_token=FACE_MODEL)
        plain = parse_native_skinned_model(
            core, stream, root_token=FIRST_PERSON_MODEL
        )
        self.assertEqual(face.selected_leaf_keys, plain.selected_leaf_keys)
        self.assertEqual(face.triangle_count, plain.triangle_count)

    def test_loads_linked_static_weapon(self) -> None:
        core, stream = make_weapon_core()
        model = parse_native_skinned_model(
            core, stream, root_token=WORLD_MODEL
        )
        self.assertEqual(model.selected_leaf_keys, ())
        (part,) = model.linked_parts
        self.assertEqual((part.bone_name, part.bone_index), ("Child", 1))
        self.assertEqual(part.static_token, STATIC_LEAF)
        self.assertEqual(part.local_matrix, _IDENTITY)
        self.assertEqual(
            [leaf.object_id for leaf in part.leaves], [STATIC_LEAF]
        )
        # Linked geometry counts toward the model and brings its Material.
        self.assertEqual(model.triangle_count, 2)
        self.assertEqual(model.vertex_count, 4)
        self.assertEqual(
            [material.object_id for material in model.materials], [0x5556]
        )

    def test_rejects_conflicting_repeated_mesh(self) -> None:
        core, stream = make_weapon_core(conflicting_copy=True)
        with self.assertRaisesRegex(CoreFormatError, "resolves to 2"):
            parse_native_skinned_model(core, stream, root_token=WORLD_MODEL)
        with self.assertRaisesRegex(CoreFormatError, "resolves to 2"):
            parse_native_static_model(core, stream, root_token=STATIC_MULTI)

    def test_rejects_unknown_linked_bone(self) -> None:
        core, stream = make_weapon_core(bone_name="M82")
        with self.assertRaisesRegex(CoreFormatError, "0 Skeleton bones"):
            parse_native_skinned_model(core, stream, root_token=WORLD_MODEL)

    def test_reads_weapon_names_and_skips_null_models(self) -> None:
        core, stream = make_weapon_core()
        header, sections = parse_native_core_sections(core, len(stream))
        self.assertEqual(
            [
                (value.name, value.model_token, value.first_person)
                for value in discover_native_weapon_model_sets(
                    header, sections
                )
            ],
            [
                ("M82", WORLD_MODEL, False),
                ("M82", FIRST_PERSON_MODEL, True),
            ],
        )


class WeaponCatalogTests(unittest.TestCase):
    def _scan(self, core: bytes, stream: bytes):
        path = PurePosixPath(CORE_PATH)
        payloads = {path: core}
        if stream:
            payloads[path.with_suffix(".corestream")] = stream
        entries = tuple(
            SimpleNamespace(path=key, size=len(value))
            for key, value in payloads.items()
        )

        def read_range(entry, offset: int, size: int) -> bytes:
            return payloads[entry.path][offset : offset + size]

        source = mock.MagicMock()
        source.__enter__.return_value = source
        source.source_path = "synthetic.iso"
        source.source_type = "iso9660"
        source.containers = ()
        source.load_catalog.return_value = SimpleNamespace(entries=entries)
        source.read_entry_range.side_effect = read_range
        source.read_entry_prefix.side_effect = (
            lambda entry, size: read_range(entry, 0, size)
        )
        with mock.patch.object(
            native_asset_catalog,
            "KillzoneArchiveSource",
            return_value=source,
        ):
            return native_asset_catalog.scan_native_asset_catalog("unused")

    def test_scan_lists_every_weapon_by_name(self) -> None:
        catalog = self._scan(*make_weapon_core())
        self.assertEqual(catalog.issues, ())
        self.assertEqual(
            {(m.kind, m.root_token, m.display_name) for m in catalog.models},
            {
                (
                    "skinned",
                    WORLD_MODEL,
                    f"Weapon M82 World (Skinned, 0x{WORLD_MODEL:08X})",
                ),
                (
                    "skinned",
                    FIRST_PERSON_MODEL,
                    "Weapon M82 1st Person "
                    f"(Skinned, 0x{FIRST_PERSON_MODEL:08X})",
                ),
                ("static", STATIC_MULTI, "Allweapons Default (Static)"),
            },
        )

    def test_scan_lists_files_without_a_stream(self) -> None:
        usual = self._scan(*make_weapon_core())
        own = self._scan(*make_weapon_core(has_stream=False))
        self.assertEqual(own.issues, ())
        self.assertEqual(
            [model.display_name for model in own.models],
            [model.display_name for model in usual.models],
        )
        self.assertEqual(
            {model.corestream_path for model in own.models}, {""}
        )

    def test_scan_lists_pictures_that_have_a_name(self) -> None:
        catalog = self._scan(create_fixture_menu_core(), b"")
        self.assertEqual(catalog.issues, ())
        self.assertEqual(
            [
                (value.display_name, value.texture_name, value.texture_token)
                for value in catalog.textures
            ],
            [
                ("Allweapons Default: level_01", "level_01", 0x201),
                ("Allweapons Default: level_02", "level_02", 0x204),
            ],
        )

    def test_scan_reports_conflicting_copies(self) -> None:
        catalog = self._scan(*make_weapon_core(conflicting_copy=True))
        self.assertTrue(catalog.issues)
        self.assertIn("resolves to 2", catalog.issues[0].message)


if __name__ == "__main__":
    unittest.main()
