# SPDX-License-Identifier: GPL-3.0-or-later

"""Read the typed sections of a Core file, and object fields by name.

The body of a Core file is a chain of sections with nothing between them,
ended by the word ``0xFFFFFFFF``. That holds for all 653 Core files of the
NTSC-U disc, so anything else is an error and not something to skip::

    u32 data_offset       from the section to the word before the first object
    u32 type              string index
    u32 object_count
    u32 inheritance
    u32 property_count
    property[property_count]      name, kind, layout, unknown
    u32 has_identity, u32 has_streams
    entry[object_count]   size, token, [4 identity words],
                          [stream offset, size], [stream group start, end]
    zero padding, so that the objects start on a 16-byte boundary
    u32 0
    objects, back to back

An object is one element count for each of its array fields, followed by its
fields in the listed order, each aligned as its layout word says. The elements
of an array are in its place in that order. The size of a nested record is not
stored, so fields behind one cannot be found by name.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
import math
import struct

from .core_format import CoreHeader, core_header_prefix_size, parse_core_header
from .errors import CoreFormatError

_U32 = struct.Struct("<I")
_SECTION_HEADER = struct.Struct("<5I")
_PROPERTY = struct.Struct("<I4s2I")
_END = 0xFFFFFFFF

_MAX_SECTION_OBJECTS = 1_000_000
_MAX_SECTION_PROPERTIES = 10_000

# (has identity, has streams): the name of the layout, words for each object.
_DIRECTORY_KINDS = {
    (0, 0): ("compact", 2),
    (1, 0): ("bone-map", 6),
    (1, 1): ("expanded", 8),
}
# These also say which part of the CoreStream they own together with the
# objects that they are made of.
_STREAM_GROUP_TYPES = {"WeaponModelSetResource", "WeaponPickupResource"}

_IDENTITY_COLUMN = (0.0, 0.0, 0.0, 1.0)

CORE_STREAM_MAGIC = b"<CoreStreamData>"
_CORE_STREAM_HEADER_SIZE = 0x40


@dataclass(frozen=True, slots=True, order=True)
class NativeObjectKey:
    section_offset: int
    object_index: int


@dataclass(frozen=True, slots=True)
class NativeCoreObject:
    key: NativeObjectKey
    type_name: str
    object_id: int
    blob_offset: int
    blob: bytes
    identity_words: tuple[int, int, int, int] | None
    stream_offset: int
    stream_size: int
    stream_group: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True)
class NativeCoreProperty:
    """The serialized description of one field of a type."""

    name: str
    # For example ``FLT `` or ``STR ``. The top bits of the letters are flags.
    kind: bytes
    # Bytes of the value, or of one element of an array.
    size: int
    alignment: int
    is_array: bool
    is_record: bool


@dataclass(frozen=True, slots=True)
class NativeCoreSection:
    type_name: str
    offset: int
    end_offset: int
    data_offset: int
    inheritance_level: int
    property_count: int
    directory_kind: str
    objects: tuple[NativeCoreObject, ...]
    properties: tuple[NativeCoreProperty, ...] = ()


def _require_range(data: bytes, offset: int, size: int, label: str) -> None:
    if offset < 0 or size < 0 or offset > len(data) or size > len(data) - offset:
        raise CoreFormatError(f"{label} is truncated")


def _string(header: CoreHeader, index: int, label: str) -> str:
    if index >= len(header.strings):
        raise CoreFormatError(f"{label} has an invalid string index")
    value = header.strings[index].utf8
    if value is None:
        raise CoreFormatError(f"{label} name is not UTF-8")
    return value


def _parse_properties(
    body: bytes,
    offset: int,
    count: int,
    header: CoreHeader,
) -> tuple[NativeCoreProperty, ...]:
    label = "Core typed-section property descriptor"
    _require_range(body, offset, count * _PROPERTY.size, label + "s")
    result: list[NativeCoreProperty] = []
    for index in range(count):
        name, reversed_kind, layout, _ = _PROPERTY.unpack_from(
            body, offset + index * _PROPERTY.size
        )
        kind = reversed_kind[::-1]
        # A string, or a list of strings, is one index into the string table.
        is_string = layout == 0xFFFFFFFF
        result.append(
            NativeCoreProperty(
                name=_string(header, name, label),
                kind=kind,
                size=4 if is_string else layout & 0x0FFFFFFF,
                alignment=4 if is_string else max(1, layout >> 28),
                is_array=bool(kind[0] & 0x80) and not is_string,
                is_record=bool(kind[3] & 0x80),
            )
        )
    return tuple(result)


def _parse_section(
    body: bytes,
    offset: int,
    header: CoreHeader,
    corestream_size: int,
    properties_by_bytes: dict[bytes, tuple[NativeCoreProperty, ...]],
) -> NativeCoreSection:
    where = f"Core section at body offset 0x{offset:X}"
    _require_range(body, offset, _SECTION_HEADER.size, where)
    data_offset, type_index, object_count, inheritance, property_count = (
        _SECTION_HEADER.unpack_from(body, offset)
    )
    type_name = _string(header, type_index, where)
    if (
        object_count > _MAX_SECTION_OBJECTS
        or property_count > _MAX_SECTION_PROPERTIES
    ):
        raise CoreFormatError(f"{where} ({type_name}) has impossible counts")

    cursor = offset + _SECTION_HEADER.size
    descriptors = body[cursor : cursor + property_count * _PROPERTY.size]
    properties = properties_by_bytes.get(descriptors)
    if properties is None:
        properties = _parse_properties(body, cursor, property_count, header)
        properties_by_bytes[descriptors] = properties
    cursor += property_count * _PROPERTY.size

    _require_range(body, cursor, 8, f"{where} ({type_name}) flags")
    flags = struct.unpack_from("<2I", body, cursor)
    cursor += 8
    if flags not in _DIRECTORY_KINDS:
        raise CoreFormatError(
            f"{where} ({type_name}) has an unknown directory layout {flags}"
        )
    directory_kind, word_count = _DIRECTORY_KINDS[flags]
    has_group = type_name in _STREAM_GROUP_TYPES
    entry = struct.Struct(f"<{word_count + 2 * has_group}I")
    directory_end = cursor + object_count * entry.size
    _require_range(
        body,
        cursor,
        object_count * entry.size,
        f"{where} ({type_name}) directory",
    )
    entries = entry.iter_unpack(body[cursor:directory_end])

    # The word before the objects ends on a 16-byte boundary.
    start = ((directory_end - offset + 4 + 0x0F) & ~0x0F) + offset
    if data_offset != start - 4 - offset:
        raise CoreFormatError(
            f"{where} ({type_name}) objects do not follow its directory"
        )
    _require_range(
        body, directory_end, start - directory_end, f"{where} ({type_name})"
    )
    if any(body[directory_end:start]):
        raise CoreFormatError(f"{where} ({type_name}) has non-zero padding")

    blob_cursor = start
    objects: list[NativeCoreObject] = []
    for object_index, values in enumerate(entries):
        blob_size, object_id = values[:2]
        if blob_size > len(body) - blob_cursor:
            raise CoreFormatError(
                f"{where} ({type_name}) object {object_index} is truncated"
            )
        stream_offset = stream_size = 0
        if flags[1]:
            stream_offset, stream_size = values[6:8]
            if (
                stream_offset > corestream_size
                or stream_size > corestream_size - stream_offset
            ):
                raise CoreFormatError(
                    f"{where} ({type_name}) object {object_index} is outside "
                    "the CoreStream"
                )
        objects.append(
            NativeCoreObject(
                key=NativeObjectKey(offset, object_index),
                type_name=type_name,
                object_id=object_id,
                blob_offset=blob_cursor,
                blob=body[blob_cursor : blob_cursor + blob_size],
                identity_words=values[2:6] if flags[0] else None,
                stream_offset=stream_offset,
                stream_size=stream_size,
                stream_group=values[word_count:] if has_group else None,
            )
        )
        blob_cursor += blob_size

    return NativeCoreSection(
        type_name=type_name,
        offset=offset,
        end_offset=blob_cursor,
        data_offset=data_offset,
        inheritance_level=inheritance,
        property_count=property_count,
        directory_kind=directory_kind,
        objects=tuple(objects),
        properties=properties,
    )


def parse_native_core_sections(
    core_data: bytes,
    corestream_size: int,
) -> tuple[CoreHeader, tuple[NativeCoreSection, ...]]:
    """Return every section of a Core file, in file order.

    Offsets in the result count from the start of the body.
    """

    if len(core_data) < 24:
        raise CoreFormatError("Native Core header is truncated")
    required = core_header_prefix_size(core_data[:24], len(core_data))
    header = parse_core_header(core_data[:required], len(core_data))
    body = core_data[header.body_offset :]

    sections: list[NativeCoreSection] = []
    properties_by_bytes: dict[bytes, tuple[NativeCoreProperty, ...]] = {}
    cursor = 0
    while True:
        _require_range(body, cursor, 4, "Core section chain")
        if _U32.unpack_from(body, cursor)[0] == _END:
            if cursor + 4 != len(body):
                raise CoreFormatError("Core has data after its end marker")
            return header, tuple(sections)
        section = _parse_section(
            body, cursor, header, corestream_size, properties_by_bytes
        )
        sections.append(section)
        cursor = section.end_offset


def validate_native_corestream(
    header: CoreHeader, corestream_data: bytes
) -> None:
    """Check the start of the CoreStream that belongs to a Core file.

    Files of variant 1 have none. Their objects hold all of their pixels and
    vertices, right after the list of chunk sizes.
    """

    if header.variant == 1:
        if corestream_data:
            raise CoreFormatError("Core variant 1 has no CoreStream")
        return
    if not corestream_data:
        raise CoreFormatError("The paired CoreStream is missing")
    if len(corestream_data) < _CORE_STREAM_HEADER_SIZE:
        raise CoreFormatError("CoreStream header is truncated")
    if not corestream_data.startswith(CORE_STREAM_MAGIC):
        raise CoreFormatError("CoreStream magic is invalid")
    if any(corestream_data[len(CORE_STREAM_MAGIC) : _CORE_STREAM_HEADER_SIZE]):
        raise CoreFormatError("CoreStream reserved header bytes are non-zero")


class NativeCoreFields:
    """Read the fields of one object by name.

    Every getter raises ``CoreFormatError`` if the type has no such field, if
    it has another shape, or if it lies outside the object.
    """

    __slots__ = ("_header", "_object", "_offsets", "_properties")

    def __init__(
        self,
        header: CoreHeader,
        section: NativeCoreSection,
        obj: NativeCoreObject,
    ) -> None:
        self._header = header
        self._object = obj
        self._properties = section.properties
        self._offsets: dict[str, tuple[NativeCoreProperty, int, int]] | None
        self._offsets = None

    def _find(self, name: str) -> tuple[NativeCoreProperty, int, int]:
        """Return a field's description, offset, and number of elements."""

        if self._offsets is None:
            self._offsets = self._locate()
        try:
            return self._offsets[name]
        except KeyError:
            raise CoreFormatError(
                f"{self._object.type_name} 0x{self._object.object_id:X} has "
                f"no readable field {name!r}"
            ) from None

    def _locate(self) -> dict[str, tuple[NativeCoreProperty, int, int]]:
        blob = self._object.blob
        array_count = sum(item.is_array for item in self._properties)
        label = f"{self._object.type_name} array sizes"
        _require_range(blob, 0, array_count * 4, label)
        counts = iter(struct.unpack_from(f"<{array_count}I", blob))
        offsets: dict[str, tuple[NativeCoreProperty, int, int]] = {}
        cursor = array_count * 4
        for item in self._properties:
            cursor = -(-cursor // item.alignment) * item.alignment
            count = next(counts) if item.is_array else 1
            offsets.setdefault(item.name, (item, cursor, count))
            if item.is_record and count:
                break
            cursor += count * item.size
        return offsets

    def _value(self, name: str, size: int | None = None) -> bytes:
        item, offset, _ = self._find(name)
        if item.is_array or item.is_record or size not in (None, item.size):
            raise CoreFormatError(
                f"{self._object.type_name} field {name!r} has another shape"
            )
        _require_range(
            self._object.blob,
            offset,
            item.size,
            f"{self._object.type_name} field {name!r}",
        )
        return self._object.blob[offset : offset + item.size]

    def __contains__(self, name: str) -> bool:
        if self._offsets is None:
            self._offsets = self._locate()
        return name in self._offsets

    def word(self, name: str) -> int:
        """A whole number, a token, or any other value of up to four bytes."""

        value = self._value(name)
        if len(value) > 4:
            raise CoreFormatError(
                f"{self._object.type_name} field {name!r} is not one word"
            )
        return int.from_bytes(value, "little")

    def flag(self, name: str) -> bool:
        # Related switches can share a word, so anything but zero is on.
        return self.word(name) != 0

    def string(self, name: str) -> str:
        return _string(
            self._header,
            self.word(name),
            f"{self._object.type_name} field {name!r}",
        )

    def floats(self, name: str, count: int) -> tuple[float, ...]:
        values = struct.unpack(f"<{count}f", self._value(name, count * 4))
        if not all(math.isfinite(value) for value in values):
            raise CoreFormatError(
                f"{self._object.type_name} field {name!r} is not finite"
            )
        return values

    def float(self, name: str) -> float:
        return self.floats(name, 1)[0]

    def color(self, name: str) -> tuple[int, int, int, int]:
        """Red, green, blue, alpha. The file stores blue first."""

        blue, green, red, alpha = self._value(name, 4)
        return red, green, blue, alpha

    def matrix(self, name: str) -> tuple[float, ...]:
        """An affine matrix of row vectors, with the translation last."""

        values = self.floats(name, 16)
        if values[3::4] != _IDENTITY_COLUMN:
            raise CoreFormatError(
                f"{self._object.type_name} field {name!r} is not affine"
            )
        return values

    def array(self, name: str, format: str = "I") -> tuple[tuple, ...]:
        """The elements of an array, unpacked with a ``struct`` format."""

        item, offset, count = self._find(name)
        element = struct.Struct("<" + format)
        if not item.is_array or item.is_record or item.size != element.size:
            raise CoreFormatError(
                f"{self._object.type_name} field {name!r} has another shape"
            )
        size = count * element.size
        _require_range(
            self._object.blob,
            offset,
            size,
            f"{self._object.type_name} field {name!r}",
        )
        return tuple(
            element.iter_unpack(self._object.blob[offset : offset + size])
        )

    def tokens(self, name: str) -> tuple[int, ...]:
        """An array of references to other objects."""

        return tuple(value for (value,) in self.array(name))

    def records(self, name: str) -> tuple[int, int]:
        """Where nested records start in the object, and how many there are."""

        item, offset, count = self._find(name)
        if not item.is_record:
            raise CoreFormatError(
                f"{self._object.type_name} field {name!r} is not a record"
            )
        return offset, count


def iter_native_core_fields(
    header: CoreHeader,
    sections: tuple[NativeCoreSection, ...],
    type_name: str,
) -> Iterator[tuple[NativeCoreObject, NativeCoreFields]]:
    """Every object of a type with access to its fields, in file order."""

    for section in sections:
        if section.type_name == type_name:
            for obj in section.objects:
                yield obj, NativeCoreFields(header, section, obj)
