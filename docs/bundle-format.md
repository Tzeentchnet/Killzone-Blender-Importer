# Killzone Asset Bundle format

[Back to the project overview](../README.md) |
[Architecture](./architecture.md)

A Killzone Asset Bundle is a folder of meshes that this project can import into
Blender, edit, and export again. The format, including its `.kzm` mesh files,
belongs to this project. It is **not** a native Killzone format, and a bundle
cannot be loaded by the game.

The import and export buttons are hidden in the add-on while the workflow is
refined. The Python functions still work and are covered by the Blender smoke
test; see [Using bundles from Python](#using-bundles-from-python).

## Folder layout

```text
bundle/
  manifest.json
  meshes/
    example.kzm
  original/
    example.mss
```

`original/` holds optional copies of the game files a mesh came from. The
add-on never interprets these files. It checks their digests and copies them
unchanged.

Export writes `manifest.json` last, so an interrupted export is not presented
as a complete bundle.

## Manifest, version 1

```json
{
  "format": "killzone-asset-bundle",
  "version": 1,
  "generator": "example",
  "coordinate_system": {
    "handedness": "right",
    "up_axis": "Z",
    "forward_axis": "-Y",
    "unit_scale_meters": 1.0
  },
  "assets": {
    "meshes": [
      {
        "id": "example",
        "name": "Example",
        "mesh": {
          "path": "meshes/example.kzm",
          "sha256": "<64 lowercase hex digits>"
        },
        "materials": [
          {
            "name": "Metal",
            "properties": { "base_color": [0.5, 0.5, 0.5, 1.0] }
          }
        ],
        "source": {
          "path": "original/example.mss",
          "sha256": "<64 lowercase hex digits>",
          "format": "mss"
        }
      }
    ]
  }
}
```

| Field | Rule |
|---|---|
| `format`, `version` | Must be exactly `killzone-asset-bundle` and `1` |
| `coordinate_system` | Must match the values above exactly |
| `id` | Unique; starts with a letter or digit, then up to 127 letters, digits, `_`, `.`, or `-` |
| `name` | Non-empty; becomes the Blender object name |
| `mesh` | Required path and SHA-256 digest |
| `materials` | Optional. Each needs a `name`; `properties` is a free-form JSON object. |
| `source` | Optional. If present, `path`, `sha256`, and `format` are all required. |
| `generator` | Informational; not checked |

Paths are relative to the manifest, use forward slashes, and must resolve to an
existing file inside the bundle. The manifest is UTF-8 JSON of at most 4 MiB,
and duplicate keys are rejected.

A `base_color` property of four numbers sets the material's viewport color.
Other properties are kept but have no effect in Blender.

Export also writes:

| Field | Values |
|---|---|
| `edit_state` | `unchanged` or `modified` |
| `source.mode` | `passthrough-only` |
| `source.status` | `unchanged`, or `preserved-original-not-reencoded` when the mesh was edited |

## `.kzm` mesh, version 1.0

All values are little-endian. A file is a 12-byte header followed by chunks.

```text
Header
  char[4]  magic          "KZMI"
  u16      major          1
  u16      minor          0
  u32      chunk_count

Chunk
  char[4]  tag
  u32      payload_size   excludes padding
  u8[]     payload
  u8[]     zero padding to a 4-byte boundary
```

Exactly one `VERT` and one `TRIS` chunk are required.

```text
VERT payload
  u32      vertex_count
  vertex[vertex_count]    36 bytes each
    f32[3] position
    f32[3] normal
    f32[2] uv             Blender orientation, V up
    u8[4]  color          RGBA

TRIS payload
  u32      triangle_count
  triangle[triangle_count]    16 bytes each
    u32[3] vertex indices
    u32    material index
```

Any other tag is an opaque chunk. Opaque chunks survive editing and export
unchanged.

The parser rejects non-finite numbers, out-of-range indices, non-zero padding,
and trailing bytes. A material index must be lower than the number of materials
in the manifest entry, or `0` when the entry has none.

| Limit | Value |
|---|---:|
| File size | 512 MiB |
| Vertices | 10,000,000 |
| Triangles | 10,000,000 |
| Chunks | 1,024 |

## What export preserves

- An unedited mesh is written back byte for byte.
- An edited mesh is written as a new `.kzm` that keeps the original opaque
  chunks.
- An original game file is always copied unchanged. Editing the mesh does not
  update it.

Export has these limits:

- Only meshes that were imported from a bundle can be exported, and the bundle
  they came from must still exist at the same path.
- Object location, rotation, scale, and modifiers are ignored. Apply them to the
  mesh first.
- Polygons are exported as triangles.
- Loose vertices cause an error.
- Only the active UV map is written. Colors come from the attribute named
  `Color`, or from the active color attribute if there is none.

## Using bundles from Python

Run this in Blender with the add-on enabled:

```python
import bpy
from bl_ext.user_default.io_scene_killzone.scene_io import (
    export_bundle,
    import_bundle,
)

objects = import_bundle(bpy.context, r"D:\bundles\example\manifest.json")
# Edit the meshes, then export them to a new folder.
export_bundle(bpy.context, r"D:\bundles\example-edited\manifest.json", objects)
```

`user_default` is the repository that **Install from Disk** uses by default.
Change it if you installed the extension into another repository. Without the
`objects` argument, `export_bundle` exports the selected objects.
