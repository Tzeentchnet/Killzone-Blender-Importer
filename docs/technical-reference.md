# Killzone Asset Tools Technical Reference

[Back to the project overview](../README.md) |
[Architecture](./architecture.md) |
[Companion tools](./companion-tools.md)

This document records the measured native-format contracts, corpus results,
runtime evidence, importer policies, diagnostic commands, and unresolved
boundaries behind Killzone Asset Tools. Commands are shown relative to the
repository root.

The project targets **Blender 5.2 or later** and keeps Blender-facing code separate
from game-format parsers.

## Implementation coverage

- Import and export version 1 Killzone Asset Bundles.
- Static triangle meshes, split normals, UVs, vertex colors, material slots,
  and JSON material metadata.
- Strict manifest validation, bounded binary parsing, SHA-256 verification,
  and bundle path containment.
- Byte-identical export of an unchanged interchange mesh.
- Byte-identical passthrough of an attached original game blob.
- Preservation of unknown interchange chunks when an edited mesh is exported.
- Read-only ISO 9660 discovery, hashing, and extraction of the game's five
  native data containers.
- Strict parsing and deterministic JSON reporting of the native `FILES.DAT`
  name and entry catalog.
- Weapon, character, and menu picture names read from their resources.
- Strict, read-only import of the 19 loading screens and 137 named pictures of
  the main menu from an authorized ISO or extracted DAT directory.
- Strict, read-only import of everything that the 47 native levels place, at the
  first level of detail: scenery, pickups, destructible, animated, and other
  objects, grass, lights, light and fog areas, and the sky.
- Strict parsing of all 13,891 variant-5 Texture definitions and 13,718
  Core-local logical tokens across all 111 Texture-bearing Cores, plus all 85
  level AnimatedTextures and the 12,342 Materials that the objects of the levels
  use.
- Structural native Material assignment in Blender with variable-length layer
  parsing; exact `INDEX_4`, `INDEX_8`, `ALPHA_4`, and `ALPHA_8` indexed
  decoding; `GLOW_8` with the game's palette; packed `RGBA_8888` and
  `RGB_888`; and explicit unresolved nodes for invalid resources.
- Map and model imports combine all layers of a Material with the game's blend
  equations, including the light of the object, vertex colors, blend weights,
  alpha tests, and fog. Layers that cannot be shown are listed with the reason.
- Corpus-verified DMA/VIF decoding of 9,327 regular static resources and
  164,630 packets across all 18 packet-tail shapes, including signed
  positions, packed normals/ADC, UV0/UV1, V4-8 vertex data, and preserved
  terminal auxiliary bytes.
- Host-corrected static and skinned UV import preserves direct UV layers and
  authored repeat-tile offsets, with the serialized six-float material
  transform.
- Independently reproduced format evidence for generic Core typed sections,
  object-owned CoreStream ranges, material references, 29,680 skinned DMA/VIF
  packets, exact skinned quantization, direct selector-to-bone lookup, packed
  Skeleton hierarchy, and live matrix-palette construction.
- Strict, read-only standalone skinned-model import with Multi expansion,
  LOD0 selection, packed Skeleton parsing, one source-order bone influence at
  weight `1.0` per target, armature modifiers, selected native Materials, and
  packed decoded textures. Static meshes linked to a bone, such as weapons, are
  imported with the model. Serialized temporary transforms are consumed as
  global inverse-bind matrices and inverted to form the Blender rest pose.
- Strict packed-animation block and track parsing with all nine time modes,
  exact fixed/adaptive translation decoding, exact scale decoding, bounded
  decoding for all quaternion codecs, retail VU0 approximate interpolation,
  fixed-axis angle wrapping, BoneMap/clip object loading, explicit Skeleton
  binding, native direct-local pose evaluation, and Blender 5.2 slotted Action
  baking with decomposition residual checks.
- Strict parsing of all 11 shared `DecalResource` definitions, plus pure
  helpers for the proven projector footprints, capacity policy, fade/alpha
  updates, ring submission, queue keys, and sort-descriptor packing.
- Runtime-verified static dual-UV routing, cubic-light vertex RGB, and exact GS
  state for one attribution-bounded three-pass material family.
- A verified level render-resource graph with 21,762 ordinary static instances,
  11,970 collision-backed visual instances, and 3,307 other placed objects. 11
  of 5,896 resource roots have no object that places them.
- Headless tests against Blender 5.2, run in continuous integration.

The bundle coordinate convention is right-handed, Z-up, -Y-forward, in meters.
The `.kzm` file is a versioned interchange format owned by this project; it is
not claimed to be a native Killzone file format.

## Important native-format boundary

The native catalog, Core header, generic typed-section framing, object
directories, object-owned CoreStream ranges, standalone and embedded Texture
layouts, regular static material bindings, embedded static meshes, and regular
skinned packet topology are now measured. The implemented add-on imports the
proven standalone textures and everything that the 47 level Cores place, with
shared Blender meshes for repeated leaves, and exposes a standalone read-only
skinned-model and animation importer. Selected native Materials are assigned per
face; their serialized layers and texture dependencies are represented as
inspectable nodes.

The skinned geometry kernel, quantization, normals, one-weight transform-group
semantics, direct selector-to-source-bone lookup, Skeleton hierarchy, and live
pose-matrix palette construction are now instruction- and corpus-verified.
Multi/LOD wrappers, placement instances, BoneMaps, and animation-track
boundaries are also bounded. Packed-track framing, time selection, translation,
scale, every rotation codec, retail quaternion interpolation, and category
scatter are implemented. The importer enforces the retail selector domains,
12/24/6 Hz variable-time mapping, big-endian sparse translation, adaptive
descriptor bounds, and the measured `R=8`, `R=9`, and `P=5` invariants.
Variant-5 clip fields, BoneMaps, direct Q/QT/QTS locals, hierarchy
accumulation, inverse-bind deformation, and Blender Action conversion follow
the corpus/runtime contract documented by the recomp project.
All 11 shared decal policies are preserved from
`custom.materialeffects.core`, but decal marks, receiver groups, and generated
vertices are runtime state rather than serialized level objects. Native level
imports therefore do not fabricate projected decals. Static card-like meshes
in a level import are not evidence of the runtime decal system.
Generated coordinate equations and reflections, the expressions of faces, the
semantic role of serialized temporary transforms, portals and visibility,
collision relationships, and general edited-object serialization remain
unresolved. The standalone skinned importer treats the
temporary transforms as row-vector global inverse-bind matrices, transposes
and inverts them for a candidate Blender rest pose, and records that
interpretation on the armature; this is a diagnostic conversion rather than a
claim about the final runtime bind equation. The static importer uses a
normal-guided winding correction. Most triangles need it: where the game draws
both sides, the stored direction is close to random. Visible materials are
labeled as complete, incomplete, artist approximations, or unresolved. This
add-on does **not** invent missing
conversions, animation data, or native encoders.

An original blob referenced by a bundle is verified and copied unchanged. If a
mesh is edited, export writes the edited `.kzm` and marks the original blob as
`preserved-original-not-reencoded`. A verified native adapter must be added
before an edited game blob can be produced.

## Verified native container evidence

The local NTSC-U executable contains the path `cdrom0:FILES.DAT`. The recomp's
evidence log identifies all offline game data containers as:

- `FILES.DAT`
- `FILES01.DAT`
- `FILES02.DAT`
- `FILES03.DAT`
- `FILES04.DAT`

The native catalog contains 8,704 `.mss` entries and no `.zone` or `.col`
entries. The latter names therefore remain runtime or resource-class
hypotheses rather than independently cataloged asset files.

Inventory an authorized disc image without extracting its contents:

```powershell
python .\tools\kz_asset_probe.py 'D:\private\Killzone.iso' `
  --hash `
  --output '.\probe-output\disc-report.json'
```

To make private working copies of only the five containers:

```powershell
python .\tools\kz_asset_probe.py 'D:\private\Killzone.iso' `
  --extract-to 'D:\private\Killzone-containers' `
  --output '.\probe-output\disc-report.json'
```

The probe validates ISO 9660 redundant endian fields, extents, paths, record
counts, directory depth, and sector boundaries. Its report includes sizes,
locations, prefixes, sample entropy, and optional SHA-256 hashes. Game data,
disc images, and default probe output are excluded by [.gitignore](../.gitignore)
and must not be packaged with the add-on.

### Native catalog

Validate the archive catalog without extracting game data:

```powershell
python .\tools\kz_catalog.py 'D:\private\Killzone.iso' `
  --output '.\probe-output\catalog-summary.json'
```

Add `--full` to include all file and directory records. The parser validates:

- the fixed header, zero-reserved fields, and bounded metadata size;
- the null-terminated ASCII name table;
- every recursive 12-byte directory/file record exactly once;
- package selection from bits 23-27;
- every offset and size against its referenced DAT container;
- declared file count, case-colliding paths, cycles, orphan records, and
  unknown file flags.

The authorized NTSC-U catalog used for development validates with:

| Measurement | Value |
|---|---:|
| Files | 11,569 |
| Directories | 1,163 |
| Name table | 199,408 bytes |
| Entry table | 152,788 bytes |
| `.mss` records | 8,704 |
| `.dat` records | 1,595 |
| `.core` records | 653 |
| `.corestream` records | 514 |
| `.pss` records | 66 |

All `.mss` records begin with `MCSS`, all `.core` records begin with
`Core<1.79><PSX2>`, and all `.corestream` records begin with
`<CoreStreamData>`. The two nonzero catalog header words at offsets `0x08` and
`0x0C`, plus directory flag bits beyond the directory marker, remain explicitly
unknown.

### Core resources

Validate every Core header without extracting game data:

```powershell
python .\tools\kz_core_scan.py 'D:\private\Killzone.iso' `
  --full `
  --output '.\probe-output\core-scan-full.json'
```

The authorized NTSC-U catalog validates all 653 Core resources:

| Variant | Core files | Paired `.corestream` |
|---:|---:|---:|
| 1 | 139 | 0 |
| 5 | 514 | 514 |

The string table stores a count followed by length-prefixed, four-byte-aligned
byte strings. Some non-leading symbols are not UTF-8, so the parser preserves
raw bytes as authoritative and only exposes optional UTF-8 text. The first
string names the first serialized type, not a dependable file-wide root type.
Several compound lumps begin with whichever object happened to be serialized
first. The observed leading serialized types are:

| Leading serialized type | Count |
|---|---:|
| `SkeletonAnimationResource` | 199 |
| `AITalkStateImmediate` | 101 |
| `KillZoneScript` | 95 |
| `SoundResource` | 95 |
| `Texture` | 48 |
| `RadioMessage` | 46 |
| `WeaponPickupResource` | 42 |
| `Font` | 12 |
| `RegularStaticMeshResource` | 7 |
| Other measured leading types | 8 |

These counts classify only the first serialized object and are not object or
mesh counts. The reader described next returns all 21,673 sections with their 189
types. Objects of types that no parser needs remain opaque.

### Generic Core object directories

The sections of a Core follow each other with nothing in between, and the word
`0xFFFFFFFF` ends the last one. `parse_native_core_sections` starts at the first
and goes from each section's end to the next, so a gap is an error. Each starts
with:

```text
u32 data_offset
u32 type_string_index
u32 object_count
u32 inheritance_level_candidate
u32 property_count
property_descriptor property[property_count]   # 16 bytes each
u32 has_identity                               # 0 or 1
u32 has_streams                                # 0 or 1
object_directory_entry object[object_count]
zero padding                                   # first object starts at a
                                               # multiple of 16 bytes
serialized object blobs
```

`data_offset` counts from the word after it, so the first blob is at
`data_offset + 4` from the start of the section. A directory entry holds the size
of the blob and the object ID, then four identity words if `has_identity` is set,
then a CoreStream offset and size if `has_streams` is set.
`WeaponModelSetResource` and `WeaponPickupResource` have two more words, the range
in the stream that the weapon and all its parts own together.

The CoreStream offset is absolute, and the declared range is the object's
ownership bound; DMA-looking signatures outside it must not be consumed. Object IDs are scoped
to a Core and are not safe global primary keys.

#### Fields by name

The property descriptors say how the objects of a section are laid out:

```text
u32 name        string index
u32 kind        four letters, stored back to front: BOOL, FLOA, INT, STR, ...
u32 layout      top 4 bits: alignment, other 28 bits: size in bytes;
                0xFFFFFFFF for strings
u32 unknown
```

An object starts with one `u32` element count for each array field, whose kind
has the top bit of its first letter set. All fields follow in the order of the
descriptors, each at the next multiple of its alignment, with the elements of an
array in the array's place. A string is a string index, and a reference to
another object is its ID. A list of strings has the array bit but no layout, and
is stored as one string.

The size of a nested record is not stored. Fields after one cannot be found this
way, which affects 29 types, among them `Material`, `LightZone`, and `Grass`.
`NativeCoreFields` reads fields by name and raises an error for those instead of
guessing.

#### Files without a CoreStream

The 139 variant-1 Cores have the same sections. Their objects hold the pixels,
vertices, and tracks themselves, right after the list of chunk sizes, even where
`General.No streaming` is 0. The frontend Core `menuscript.frontend.core` holds 5
static meshes, 4 characters, 2 pistols, and 17 clips. Besides the 19 loading
screens, these files have 200 textures: 103 in the frontend Core, 76 in
`menuscript.online.core`, and 21 in three others. 146 of them have a name of
their own (`General.Name is identifier`). 9 of these are empty, and the other 137
are pictures of the menu.

#### Objects in the paired files

The retail string tables contain regular-mesh class names in 102 Cores: 101
paired variant-5 model-bearing Cores and the frontend Core. Strictly parsed
objects in the paired set total:

| Object type | Objects | Mesh records | Packets | Stored triangles |
|---|---:|---:|---:|---:|
| `RegularStaticMeshResource` | 9,461 | 20,848 | 165,781 | 4,604,047 |
| `RegularSkinnedMeshResource` | 1,244 | 2,386 | 29,680 | 1,029,286 |
| `Skeleton` | 416 | | | |
| `Material` | 16,854 | | | |

These totals span all 101 paired model-bearing Cores. The separate strict
level-only pass covers the 47 level Cores and validates 9,327 of those regular
static resources, 164,630 packets, and 4,567,004 stored triangles.

All 23,234 regular-mesh record tokens resolve to `Material` objects in the
same Core. Of the 1,244 regular skinned objects, 1,233 reference a same-Core
`Skeleton` and 11 carry a null Skeleton token.

### Native static-mesh packet evidence

The seven files whose leading type is `RegularStaticMeshResource` share one
identical leading-object schema. Runtime loader traces and all seven authorized
samples establish the following bounded, read-only layout. This small leading
corpus remains the standalone scanner's focused subset and the reference
corpus for raw static vertex decoding; the level importer applies the same
validated invariants to every regular static resource in the 47 level Cores.

Every CoreStream has a 64-byte header containing `<CoreStreamData>` and 48 zero
reserved bytes. The leading static-mesh custom data declares one or more
object-owned stream chunk sizes followed by an array of 24-byte mesh records:

```text
+0x00  u32     Material object ID/reference token
+0x04  u32     emitted triangle count
+0x08  u16     packet count
+0x0A  u8      unknown flag; 1 in all nine records
+0x0B  u8      attribute flags; bit 0x10 enables V4-8
+0x0C  s16[3]  quantized record minimum
+0x12  s16[3]  quantized record maximum
```

For each record, the first stream chunk contains parallel packet-directory
arrays:

```text
u32    packet_relative_offset[packet_count]
s16    packet_bounds[packet_count][6]
u8     packet_chunk_index[packet_count]
```

The loader relocates each offset against its selected stream chunk. All 17
measured offsets select chunk zero, are unique, are 16-byte aligned, and remain
inside the declared chunk. Each directory bound exactly matches the extrema of
that packet's decoded positions. Each record bound exactly matches the
aggregate extrema of its packets.

Inspect the implemented directory and bounds scanner without extracting game
data:

```powershell
python .\tools\kz_static_mesh_scan.py 'D:\private\Killzone.iso' `
  --output '.\probe-output\static-mesh-scan-full.json'
```

The leading validation corpus contains:

| Measurement | Value |
|---|---:|
| Leading resources | 7 |
| Mesh records | 9 |
| DMA/VIF packets | 17 |
| Strip vertices | 709 |
| ADC-clear emitted triangles | 415 |
| Packets with optional V4-8 | 3 |

Each packet is a VIF1 DMA `RET` subchain with this fixed preamble:

```text
+0x00  0x60000000 | QWC
+0x04  0x80000000
+0x08  0x01000404        STCYCL 4,4
+0x0C  0x6C02C1D9        UNPACK V4-32, count 2
```

The transfer ends at `packet_offset + 0x10 + QWC * 0x10`. Bytes from that
endpoint to the next directory-bounded packet are zero allocation padding.
The two unpacked header vectors describe the vertex count, aligned attribute
sizes, and VU addresses:

```text
header_a = {vertex_count, 3 * vertex_count,
            3 * align_up(vertex_count, 4), end_of_attribute_arrays}
header_b = {position_addr, normal_adc_addr, color_or_uv_addr, uv_addr}
```

`position_addr` is `0xB7` in every sample. Static attribute streams use the
following command forms, with every payload aligned to four bytes. The
original 17-packet corpus uses V2-16 only; the full level corpus also uses
V4-16 and optional terminal byte-packed commands:

| VIF command | Per vertex | Interpretation |
|---|---:|---|
| `0x69 UNPACK V3-16` | 6 bytes | signed quantized XYZ |
| `0x6F UNPACK V4-5` | 2 bytes | packed normal XYZ plus ADC |
| `0x6E UNPACK V4-8` | 4 bytes | optional unsigned vertex diffuse RGBA |
| `0x65 UNPACK V2-16` | 4 bytes | signed 4.12 UV0 |
| `0x6D UNPACK V4-16` | 8 bytes | variant carrying signed 4.12 UV0 and UV1 |

The strict all-level pass validates 9,327 regular static resources, 164,630
physical packets, and 4,567,004 physically stored triangles. All packets obey:

```text
V3-16 position
V4-5  normal/ADC
[ V4-8 unsigned color ]
{ V2-16 | V4-16 }*
[ V1-8 | V2-8 | V3-8 ]
```

This produces 18 packet-tail shapes. Only 65,884 packets end in V2-16;
requiring that original-corpus layout incorrectly rejects the other 98,746.
The dominant shape, present in 67,038 packets, is
`V3-16,V4-5,V4-8,V4-16`. Zero coordinate commands are legal for generated
coordinate material paths. The optional terminal byte-packed stream follows
the coordinate arrays. Its one to three bytes per vertex are blend weights, where
128 means 1.0. A Material layer uses one of them as its alpha, for example to
paint grass over dirt. In all 20,682 mesh parts of the levels, a part has exactly
as many as its Material needs, and none is above 128. In Blender they are the
color attribute `Native Blend Weights`.

In the original 17-packet corpus, zero-valued VIF NOP padding after the aligned
UV payload is absent in eight packets, eight bytes in seven, and twelve bytes
in two. The last transfer word of every packet is `0x6501C1EE`, a one-element
V2-16 unpack to VU address `0x1EE`; its data is supplied by the caller outside
the `RET` packet. These packets are therefore callable subchains rather than
self-contained VIF programs.

The former 64-byte opaque block is a 4x4 position scale/translation matrix, and
the following 16-byte block contains `{sx, sy, sz, 0}`. The position decode is
strongly supported as:

```text
x = raw_x * sx + tx
y = raw_y * sy + ty
z = raw_z * sz + tz
```

Stored matrix values remain authoritative; exact runtime rounding still needs
comparison. Packed normals have three 5-bit channels with the high bit used as
ADC. The exporter centered them on 15: on 1.28 million triangles that lie flat
along an axis, the normal is within 0.08 degrees (median) of the triangle's own
that way. The game reads them as `(n - 15.5) / 15.5` (`0x00407E90`) and does not
normalize them, which turns them by up to 3 degrees. Mesh normals in Blender use
15.

The normals are not one unit long on the disc either: over 8.2 million vertices,
`|n - 15| / 15` is 0.89 to 1, with a median of 0.95. That matters for the light of
an object, which grows with the square. The importer stores how much shorter than 1
each normal is as the attribute `Native Normal Shortness`, and computes the light
with the normal that the game reads.

ADC topology is verified for this subset. The first two vertices of every
packet have ADC set. A later set ADC bit suppresses the current triangle
without removing that vertex from strip parity, and each record's stored
triangle count equals its number of ADC-clear vertices. No separate index
array exists in the validated subset. Triangles run counter-clockwise when seen
from the side their normals point to, but only where the game culls (see
[Combined layers](#combined-layers)): there, 1,025,163 triangles agree with
their normals and 4,874 do not. Over all static triangles, 56% do. The importer
therefore compares each triangle normal with its averaged decoded vertex normal
and flips disagreeing triangles, and preserves the correction count as metadata.

Coordinate lanes are signed 4.12 fixed point divided by 4096. V2-16 carries
UV0; in the validated V4-16 variant, XY is UV0 and ZW is an independent UV1.
The serialized selector is routed unchanged into the renderer: 0/1 select
UV0/UV1, 2/3 select UV2/UV3, 4-7 use the direct UV implementation, 8 selects
generated environment coordinates, 9/10 select generated reflection
coordinates, and 11 carries a serialized 4x4 matrix. 12 gives a coordinate that
is 1 where the surface faces the camera and 0 at its edges. Large UV0 ranges paired
with captured repeat/repeat state prove intentional tiling.

Direct STQ retains source V. Core decoders preserve those source-space values,
including authored repeat-tile offsets. Source row zero is at the top and V
points down, while Blender mesh UV V points up. Images are packed as PNG
files with the source rows in top-first order, which Blender loads into its
bottom-up pixel storage. Mesh creation converts each direct coordinate with
`(u, 1-v)`. No modulo
normalization or extra half-texel bias is applied. The optional six-float
transform `t` is applied in source space, with V pointing down, as
`u' = t0*u + t2*v + t4` and `v' = t1*u + t3*v + t5`, and then converted to host
V-up coordinates before wrap policy.

#### Embedded static resources

The static custom block is relative to each serialized object and starts at
object offset `+0x40`. The generic object directory therefore discovers static
resources even when they are not the first serialized type and bounds their
chunks without scanning a CoreStream for signatures.

As a focused cross-check, `level.11.sdplatform_templar` contains 40 embedded
regular static objects with 357 records, 2,251 packets, 114,912 strip vertices,
and 62,014 emitted triangles. Every record resolves to a Material, and the
same packet bounds, position extrema, attributes, ADC topology, and triangle
count invariants used by the seven leading resources hold. The level importer
resolves Multi/LOD wrappers, selects LOD child zero, transposes source
row-vector instance matrices for Blender, and imports otherwise unreferenced
graph roots at identity.

#### Runtime material and GS-state evidence

Serialized and runtime material layouts are distinct. Serialized layers begin
at `+0x18` and contain a fixed `0x40` record, followed by a `0x40` matrix when
coordinate selector 11 is used and a six-float `0x18` transform when flag
`0x20` is set. Flag `0x40` selects a default transform without serialized
payload bytes. Runtime `Material::Layer` embeds a `HwLayer`; its
`HwLayer+0x58` field is a 64-byte transform object, not a second texture
reference.

One repeated SDDocking family has an exact three-pass capture:

| Pass | Serialized layer | Runtime texture | Blend equation | Established role |
|---:|---:|---|---|---|
| 0 | 0 | PSMT8 256x128, TBW 4 | `(Cs - 0) * FIX + 0`, FIX 128 | base/replacement |
| 1 | 1 | PSMT8 32x32, TBW 2 | `(Cs - 0) * Ad + Cd` | view-dependent detail/environment |
| 2 | 2 | PSMT4 256x128, TBW 4 | `(Cd - 0) * As + 0` | scalar alpha-mask modulation |

All three passes use modulate RGBA, PSMCT32 CLUTs in CSM1 with CSA 0 and CLD
1, repeat/repeat addressing, linear texel filtering, no active mip levels, no
alpha test, and `GEQUAL` depth testing. Persistent `TEXA` is zero. Serialized
coordinate selector bytes `{0, 10, 1}` route to
`{UV0, reflection, UV1}` for the three respective roles.

Attribution remains deliberately bounded. Within the captured SDDocking Core,
the family is structurally consistent with material `0x061763EA`, but material
`0x060E9986` has the same first two textures and packet group counts. Only
their third serialized texture differs, and the captured PSMT4 upload matches
neither one. Report the runtime family as a candidate for one of those two
materials, not as a proven capture of either. Object IDs are Core-local, so a
matching numeric ID in another Core does not inherit this attribution.

The four Street2 targets are now proven serialized `INDEX_4` textures sampled
as PSMT4 and selected by instanced geometry:

```text
0x01F70928
0x01F49D6C
0x01F49D86
0x00570004
```

None appears in the bounded 154-upload capture, its 15 target-sized payloads,
or its 19 candidate CLUT uploads. Independent corpus validation now proves
the serialized plane mapping, low-nibble-first PSMT4 decoding, row-major native
8x8 mips, and both complementary-alpha palette banks. All seven selected
Street2 references use `ALPHAADD`, so they select the normal palette bank.
Material `0x01F450D2` is one of those seven references and uses texture
`0x01F70928` through direct UV0. Its bounded Blender preview applies the
decoded texture and Native V4-8 color/alpha with the PS2 `128 == 1.0` scale,
then represents operation 5's source-over equation with an unlit Emission
surface mixed with a Transparent shader and rendered as `BLENDED`.

Street2 object `Instance 0118 0x0608B5EC` resolves from
`StaticMeshInstance` object `0x0608B58C` to one 585-triangle regular resource.
Its five records use the same single-layer direct-UV0 `ALPHAADD`, normal
palette, scalar-255, MODULATE, source-over state and all carry Native V4-8:

| Material | Texture | Format | Fade mode | Triangles |
|---|---|---|---:|---:|
| `0x060B062E` | `0x01F49CEA` | `INDEX_8` | 0 | 6 |
| `0x01F450D2` | `0x01F70928` | `INDEX_4` | 2 | 106 |
| `0x01F6C9FC` | `0x01F49D1E` | `INDEX_8` | 2 | 365 |
| `0x01F483DA` | `0x01F49D6C` | `INDEX_4` | 2 | 56 |
| `0x06083ACE` | `0x01F49D38` | `INDEX_8` | 2 | 52 |

The same bounded shader now covers all five records. `INDEX_8` admission is
limited to the matching serialized depth/alpha/TFX/framebuffer/VU state and
fade modes 0 or 2; unrelated operation-5 Materials are not enabled merely
because they use an indexed texture.

Street2 Material `0x01F7E8D4` is one documented `INDEX_8` member of that
bounded family. It is one Core-local Material definition reused by 11
instanced regular-static meshes, not two definitions despite a repeated
Blender display name. Its single layer resolves to 256x256 PSMT8 Texture
`0x01F70942`, direct UV0, the normal CSM1 palette, operation 5 `ALPHAADD`,
lighting mode 1, disabled Z-write, `GEQUAL` depth, alpha test `ALWAYS`,
repeat/repeat addressing, filter policy 4, scalar 255, and fade mode 2 with
values `(15, 0.5, 0.5, 20)`.

The decoded image is a graffiti/poster atlas with 24,157 zero-alpha, 22,268
partial-alpha, and 19,111 full-alpha texels across 110 distinct alpha values.
Its 11 users contribute 404 triangle occurrences. Every target mesh carries
Native V4-8; target-face RGB spans 0..128 and alpha is 121 or 128. The bounded
node graph therefore applies:

```text
decoded INDEX_8 RGBA * Native V4-8 RGBA * (255 / 128)
```

and uses the resulting alpha to mix unlit Emission with a Transparent shader in
Blender's `BLENDED` mode, which approximates the proven source-over GS equation.
The RGB product is evaluated in display-gamma space and saturated at 1.0.
Material custom properties record `single-layer-index8-alphaadd-v4-8`,
`INDEX_8`, and the PS2 color-one value 128. Retail lighting mode 1 is not
reconstructed.

These meshes are serialized static graffiti/poster overlays. They are not
runtime `DecalResource` projections and remain part of the level's static
resource graph independently of runtime decal support.

### Native skinned-mesh and Skeleton evidence

The serialized `RegularSkinnedMeshResource` stores a nullable Skeleton object
ID at `+0x24`; its PS2 custom block starts at `+0x40`. Each 16-byte mesh record
contains a stream-directory offset and flags, packet count, emitted triangle
count, and Material object ID. Declared chunks exactly fill the stream range
owned by the enclosing object-directory entry.

The independently reproduced retail corpus contains:

| Measurement | Value |
|---|---:|
| Regular skinned objects | 1,244 |
| Mesh records | 2,386 |
| DMA/VIF packets | 29,680 |
| Transform records | 11,322 |
| Packet transform groups / palette bytes | 52,249 |
| Logical position/normal pairs | 1,374,527 |
| Output strip vertices | 1,661,564 |
| Emitted triangles | 1,029,286 |
| Skeletons / source-order bones | 416 / 18,037 |

Each record directory stores packet keys, chunk-relative offsets, chunk
indices, and two still-unknown metadata arrays. Every packet index and offset
selects a bounded, 16-byte-aligned DMA `RET` packet in the declared object
chunk. Zero-packet records are retained as empty, non-renderable records
without dereferencing their nested directory offsets. Packets share the static
callable DMA prefix, then use:

1. a masked unsigned S8 stream of transform-group sizes;
2. signed V3-8 vectors;
3. masked unsigned S16 control words targeting the same VU address;
4. zero or more signed V2-16 or V4-16 tail attributes;
5. optional unsigned V4-8 vertex diffuse/color data with
   continuation-dependent treatment.

For every packet, if `G` is the group count and `M` is the number of V3/S16
entries:

```text
M = 2 * sum(group_size[0:G])
raw_control = control & 0xFFFF
target = (raw_control & 0x7FFF) / 3
adc = (raw_control & 0x8000) != 0
```

Each packet group consumes one palette byte that selects a 32-byte transform
record. That record's selector is the zero-based source-order bone index in the
resolved Skeleton. All 11,322 selectors are bounded by the packed Skeleton's
bone count, including the 26 records belonging to meshes whose direct Skeleton
token is null and whose wrapper supplies the Skeleton. Runtime EE code indexes
the live matrix array directly as:

```text
selected = matrix_base + 0x40 * transform_record.selector
```

There is no mesh-local remap or indirection. Each logical position/normal pair
uses exactly one selected matrix with implicit weight `1.0`; repeated output
targets implement strip or attribute-seam duplication rather than weighted
skin accumulation. With quantization-box center `A`, full extent `B`, signed
position bytes `p`, and selected affine columns `C0..C3`, the exact position
decode is:

```text
local = A + B * ((float(p) + 0.5) / 255.0)
position = C0 * local.x + C1 * local.y + C2 * local.z + C3
```

The normal path applies the selected matrix's three linear columns to signed
normal bytes divided by 127, then removes one uniform scale measured from
`C0`. Interpreter replay matches the documented position and normal equations.
The control low bits are always divisible by three, coalesced targets cover
every output vertex exactly once or twice, and each record's triangle count
equals its unique ADC-clear target count.

Packed Skeleton parent indices establish one indexed hierarchy per Skeleton:
bone zero is the sole root, each other parent precedes its child, and every
chain reaches the root. Animation-local matrices arrive in category-major
order, are scattered back to source-bone order, and are accumulated as:

```text
G[i] = L[i]                         if parent[i] == 0xFF
G[i] = G[parent[i]] * L[i]          otherwise

selected = G[transform_record.selector]
clip = K * Object * selected * decoded_local_position
```

The completed `G` array is copied directly to the allocation used by the draw
path. The serialized temporary 48-byte transforms are interned into a separate
global pool; the active selector path does not read that pool or apply a
post-hierarchy inverse-bind multiply. Those matrices strongly resemble
row-vector global inverse-bind transforms, but their semantic role remains
unverified.

The packet tails contain zero through four signed coordinate pairs. The first
pair is verified fixed-point texture data divided by 4096; later pairs still
need material-layer names. Optional V4-8 RGB reaches vertex color in some
material continuations, while RGB/alpha behavior remains material-dependent.

#### Standalone skinned-model import

The Blender add-on discovers uniquely selectable static and skinned graph
roots during the cached asset scan. In **KZ Tools > Import Model**, a skinned
root imports its selected LOD0 leaves, source-order Skeleton, rigid vertex
groups, native Materials, and packed images. Cache schema 4 records each
bank's lightweight clip identity and duration, allowing a multi-select clip
list without decoding payloads during UI changes. Model-Core clips and, when a
shared bank is chosen, that bank's clips are selected by default, with
**All** and **None** controls. **Search Banks...** filters all 353 cached
banks by exact `.core` filename or friendly label. A likely third-person
character with no model-Core clips shows a bounded hint to try
`allweapons.default.core`; vehicle and turret paths are excluded from that
heuristic.

A clip is admitted only when its binding covers every source Skeleton bone.
Extra unmatched bank tracks are preserved in Action metadata. The optimized
writer constructs layered FCurves directly with vectorized coordinates and
linear interpolation, reducing exactly constant channels to one key. The
original per-bone `keyframe_insert` writer remains visible and is the automatic
fallback for optimized Blender-writing failures. Decode and decomposition
failures do not fall back. Writer selection, fallback policy, and the
decomposition tolerance are persistent add-on preferences; the tolerance
defaults to `0.05`.

A `LinkedStaticMeshResource` attaches a static mesh to one named Skeleton
bone; the third-person weapons in `allweapons.default.core` use it. The
importer builds that mesh at the bone's rest transform and gives it a
full-weight vertex group and an Armature modifier, so Actions move it with the
bone. Retail `gun_bone` records have an inverse-bind scale of 0.05, which would
show the unanimated weapon 20 times too large. The importer cancels this by
setting the starting scale of the pose bone. Mesh data keeps the serialized
rest scale, which is recorded in `killzone_linked_bone_rest_scale`.

That Core also stores six mesh tokens more than once. Copies are treated as one
resource only when their object bytes and CoreStream bytes are identical.

The parser reads these `LinkedStaticMeshResource` fields. The object must be at
least `0x78` bytes long, and every byte after the visibility flag must be zero:

| Offset | Type | Meaning |
|---:|---|---|
| `0x24` | `u32` | Skeleton token; must not be null |
| `0x28` | `u32` | Static mesh token; must not be null |
| `0x2C` | `f32[16]` | Row-vector affine matrix relative to the bone |
| `0x6C` | `u32` | Core string index of the bone name |
| `0x70` | `u32` | Preserved, meaning unknown |
| `0x74` | `u8` | Hierarchical visibility flag (`0` or `1`) |

The bone name must match exactly one bone in the Skeleton.

#### Weapon names

Weapon labels come from the fields `General.Name`, `General.Model`, and
`General.First person` of `WeaponModelSetResource` objects. Objects without these
fields, or with a null model, are skipped because the names are labels only. The
static mesh linked to a named weapon gets the same label with **Mesh** added.

#### Characters and heads

`HumanoidActorResource` objects have the name of a character in `General.Name`
and its body in `General.BaseModel`. For 13 characters, `General.Head Normal` is
a second model with the head, and `General.Head Facial Animation` a third with a
head for expressions. Without the second, these characters have no head.

Both fields come after two lists of nested records and cannot be found by name.
Each record of the first list, `General.Model Sets`, takes 16 bytes. If the second
list, `General.HitModel`, is empty, the next three words are the expressions, the
usual head, and the head for expressions.

A head has a Skeleton of its own with the same 94 bones in the same order. The
bones that the heads use rest within 0.07 mm of the body's, so the importer joins
the head to the body and uses the body's Skeleton and clips for both.
`MenuCharacterSelectResource` names the four characters of the main menu.

A head for expressions contains a `SkinnedBlendShapeResource`, with a Skeleton at
`+0x24` and a plain `RegularSkinnedMeshResource` as its fallback at `+0x28`. There
are 20 on the disc. The importer reads the plain mesh and not the shapes. These
heads are separate entries in the model list.

Standalone static roots use the same Multi expansion, LOD0 selection, packet
decoder, material construction, and packed-image path without creating an
Armature.

[tools/kz_skinned_preview.py](../tools/kz_skinned_preview.py) imports one
selected skinned graph from an authorized Core/CoreStream pair. It expands all
Multi children, selects LOD child zero, builds the packed Skeleton in
source-bone order, converts every target to one normalized vertex-group
assignment, attaches Armature modifiers, creates native Material nodes, packs
the selected decoded textures, performs a controlled deformation check, and
saves a reusable `.blend`.

When a Core has multiple appearance roots, pass the desired object token
explicitly:

```powershell
& 'D:\Blender Foundation\Blender 5.2\blender.exe' `
  --background --factory-startup `
  --python '.\tools\kz_skinned_preview.py' -- `
  'D:\private\Killzone.iso' `
  'localcache.ps2/lumps/entity.helghast.3rd.soldier.core' `
  --root-token 0x0053D442 `
  --blend '.\probe-output\helghast-soldier-rigged-textured.blend' `
  --png '.\probe-output\helghast-soldier-rigged-textured.png' `
  --report '.\probe-output\helghast-soldier-rigged-textured.json'
```

The report rejects unweighted vertices, multiple assignments, non-unit
weights, out-of-range selectors, triangle-count mismatches, unpacked selected
images, or a controlled bone rotation that fails to move its assigned
vertices independently.

To bind a clip from the same Core or a shared animation bank to the selected
model Skeleton, add an animation path and an unambiguous clip selector:

```powershell
& 'D:\Blender Foundation\Blender 5.2\blender.exe' `
  --background --factory-startup `
  --python '.\tools\kz_skinned_preview.py' -- `
  'D:\private\Killzone.iso' `
  'localcache.ps2/lumps/entity.example.core' `
  --root-token 0x01234567 `
  --animation-path 'localcache.ps2/lumps/animation.example.core' `
  --animation-token 0x07654321 `
  --blend '.\probe-output\example-animated.blend' `
  --report '.\probe-output\example-animated.json'
```

Use repeated `--animation-token` arguments to bake multiple uniquely keyed
tokens. If a bank legally repeats a token, select its directory identity with
`--animation-key 0xSECTION_OFFSET:OBJECT_INDEX`. A one-clip bank needs no
selector. The default policy keeps sampled track motion only; opt into the
separately evidenced Total Distance reconstruction with
`--reconstruct-root-trajectory`.

The Action baker rejects pose matrices whose shear cannot be represented by
Blender location/quaternion/scale channels. Its strict default decomposition
residual is `1e-5`. For a retail clip with intentional affine deformation,
pass an explicit approximation limit such as
`--animation-residual-tolerance 0.05`; the measured maximum remains recorded
in both the JSON report and the Action's
`killzone_decomposition_residual_max` custom property.

#### Packed animation tracks

Packed `SkeletonAnimationResource` data begins with a track count and packed
byte size, followed by sequential two-byte track headers and zero alignment
padding. The pure parser reproduces the bounded track walk for both 16-byte
inline and 64-byte streamed forms. It supports short and extended sample
counts and enforces the serialized payload order:

Retail inline clips retain a zero-length CoreStream directory range whose
nonzero offset is the current 64-byte-aligned stream cursor. Storage selection
therefore follows the generic flags and range size; an empty aligned anchor is
valid and does not make the inline clip streamed.

```text
time -> rotation -> translation -> scale
```

All nine time modes are decoded, including normalized 16-bit keys, explicit
24 Hz byte keys, implicit 6/12/24 Hz keys, and least-significant-bit-first
variable deltas at the retail 12/24/6 Hz rates. Exact translation support
includes mantissa-truncated float vectors, fixed 10:10:10 vectors, big-endian
sparse signed 14-bit vectors, and both adaptive metadata forms with per-axis
dequantization. Constant and keyed mantissa-truncated scale vectors are also
decoded and can be linearly sampled.

Rotation codecs 0 through 9 are decoded and sampled. This includes packed-u16
components, 10:10:10 reconstruction with its strict unit-sphere branch,
adaptive reconstructed-component quaternions with an optional W sign,
adaptive three-angle `qz*qy*qx` composition, and both fixed-axis encodings.
Fixed-axis keyed angles use the retail wrap logic, including its asymmetric
negative-delta branch.

Keyed codecs 2, 4, 7, and 8 use the documented VU0 `0x520` shortest-path
approximation. The implementation preserves its polynomial acos/sine/cosecant
paths and its unnormalized linear fallback for nearly identical endpoints;
it does not replace them with a host SLERP.

The 24-byte `SkeletonAnimationBoneMap` directory, inline/streamed clip
objects, authoritative duration, playback mode, event token, Compensate Root,
Total Distance, and BoneMap reference are preserved. Track names bind to the
first case-insensitive Skeleton-name match. Shared banks never select a
co-resident Skeleton implicitly; the caller supplies the model Skeleton.

The native evaluator resets category records, samples direct Q/QT/QTS locals,
uses static translation for category zero, applies category-two scale by
rotation column, and accumulates `parent_global * local`. The Blender writer
uses the serialized global inverse bind and actual edit-bone rest matrix,
rejects non-decomposable matrix bases above a declared residual tolerance,
maintains quaternion hemisphere continuity, and writes one `OBJECT`-slot
Action. Curves are baked at the requested rate, mapped through the scene frame
rate, and made linear; VU0 interpolation is exact at baked samples rather than
between sparse host keys. Repeat and held one-shot policy, clip/event identity,
root policy, basis, digests, and decoder status are retained as Action
metadata. A one-clip library receives a semantic Action name only when its
serialized `skelet_<name>` Skeleton identity agrees with the uniquely bound
`<name>_joint` root track. This names the heavy-hovertank clip
`Collapsing_tank` without assigning a shared root-bone name to all clips in a
multi-clip bank. Otherwise the source path, token, and directory key remain
the Action title. The requested and final names, rule provenance, and former
coded title are retained in `killzone_action_name_requested`,
`killzone_action_name`, `killzone_action_name_source`, and
`killzone_legacy_action_name`.

### Native Texture import

Nineteen variant-1 `Texture` resources use one identical, self-contained
layout: a 512x512 PSMT8 indexed image, eight 32 KiB image chunks, a palette
chunk of `0x500` bytes, and a preserved 120-byte footer. Like every other palette
of 256 colors on the disc, the CSM1 RGBA palette follows a 16-byte header of
zeros. Version 0.16.0 read the header as colors, which scrambled the pictures.
Standard PS2 PSMT8 unswizzling and CSM1 palette remapping were validated across
all 19 authorized-disc samples.

The standalone decoder produces a persistent Blender Image with its archive
path, source Core SHA-256, decoded RGBA SHA-256, and encoding recorded as
custom properties. These are the loading screens. The **Import Texture** panel
lists them together with 137 pictures of the main menu, which are found by their
token in Cores that hold several (see
[Files without a CoreStream](#files-without-a-corestream)). Map and model imports
create their referenced images automatically. The original Core bytes and
unknown regions remain authoritative. Edited-image native export is
deliberately unavailable until an encoder and game-side round-trip are
proven.

#### Embedded textures and level materials

A complete pass over all 653 catalogued Cores finds 111 variant-5 Cores that
declare an exact `Texture` type. Their 6,907 Texture sections contain 13,891
physical definitions, 13,718 logical Core-local tokens, and 305,231,104
payload bytes. The 47-level subset accounts for 12,613 physical definitions,
12,566 logical tokens, and 273,141,504 bytes. Only byte-equivalent duplicate
definitions are collapsed logically; every physical definition remains
represented for validation and future round-trip work.

The corrected embedded Texture header stores width, height, pixel format, mip
count, and chunk count at `+0x20` through `+0x34`; `+0x38` begins the chunk-size
array. The parser validates combined `0x100`-aligned mip storage, zero padding,
palette framing, every directory-owned CoreStream range, and all 22 inline
objects. Those inline objects comprise ten `INDEX_8`, six `ALPHA_8`, and six
`RGBA_8888` definitions; Street1 remains the sole level-inline case. The
matching ELF pixel-format descriptor table begins at VA `0x00519CD8`, file
offset `0x003DACD8`; file offset `0x003DAD00` is record zero's name pointer,
not the table base.

| Format | Physical | Logical | Blender policy |
|---|---:|---:|---|
| `INDEX_4` | 3,175 | 3,120 | exact PSMT4 image plus normal/complement palette variants |
| `INDEX_8` | 7,383 | 7,275 | exact PSMT8/CSM1 image |
| `ALPHA_4` | 496 | 496 | exact white-RGB normal/complement alpha ramps |
| `ALPHA_8` | 2,579 | 2,579 | exact white-RGB normal/complement alpha ramps |
| `GLOW_8` | 32 | 32 | exact PSMT8 image with the palette below |
| `RGBA_8888` | 186 | 176 | packed RGBA base image |
| `RGB_888` | 36 | 36 | packed RGB base image with host-only opaque alpha |
| `INVALID_PIXELFORMAT` | 4 | 4 | explicit missing-texture node |

The first bytes of a Texture are the switches `General.No streaming` at `+0x00`
and `General.Linear storage` at `+0x01`, and `General.Parent` at `+0x04`. All three
are 0 on every embedded texture.

`GLOW_8` textures share one palette, which the game makes from
`effects/glow/glow-palette.act` on the disc (`0x0015E800`, `0x0015E738`). That file
is an Adobe color table with 256 colors of three bytes. Palette entries 0 to 127
are empty. Entry `128 + i` has color `127 - i` of the file and alpha `128 + i`.

Images are marked as `CHANNEL_PACKED` in Blender. Most opaque textures hold 0 as
alpha, or a mask for another layer, and Blender would otherwise multiply their
colors by it.

Imports decode pixels only for textures that the selected Materials use. The
complement bank is decoded only for layers whose palette policy can select it.

No other code in the 23-entry engine enum occurs anywhere in the complete
catalog. The add-on intentionally rejects those 15 descriptor-only formats
instead of guessing serialized layouts from names or channel masks.

After each Texture's palette word, the parser validates 36,752 serialized
span records as two identical halves. The 18,376 first-half runtime records
reconstruct every valid raw mip prefix byte-for-byte, including 2,209
multi-span textures and 3,084 serialized records with nonzero offsets.

At the first level of detail, the 47 levels use 12,342 Materials with 31,749
variable-sized layers: 31,568 Texture providers, 134 AnimatedTexture providers,
and 47 null providers. The parser consumes all 1,676 flag-`0x20` transforms without
creating any opaque/procedural providers. All 85 AnimatedTextures and their
1,302 ordered frames and positive durations are validated.

After the last frame of an AnimatedTexture follows its speed, 1.0 on all of them.
The game adds the frame time times this speed to a clock that starts with the
level, and shows the frame that the clock modulo the total duration falls into
(`0x0032EEB8`, `0x0032EF50`). Durations are therefore in seconds.

The word after a Material's last layer is `General.MaterialType`, which says what
the surface is made of. `custom.materialeffects.core` has the names of 25 of these
numbers, such as 1 Concrete, 6 MetalHard, and 56 Glass. The importer keeps the
number and the name, and adds the name to the Material's.

#### Combined layers

The game draws every layer over the result of the one before. The rules come from
the executable: `0x00152800` turns an operation into a blend equation, and
`0x00153D28` picks the vertex programs for light and alpha.
`core/native_layer_stack.py` turns the layers into steps by these rules, and
`native_layer_nodes.py` builds the steps as shader nodes. All colors are
display-encoded, and an alpha of 1.0 is the console's byte 128. `C` is the color
so far, and `S` is the layer's texture times its light.

| Operations | Equation |
|---|---|
| `WRITE`, `ALPHAADD`, `LIGHTMAPCOLOR2X` | `C + (S - C) * alpha` |
| `ALPHAMUL`, `MASKEDWRITE`, `LIGHTMAPINTENSITY` | `C + S * alpha` |
| `ALPHAMUL2X`, `MASKEDADD`, `LIGHTMAPINTENSITY2X` | `C - S * alpha` |
| `MUL2X`, `ALPHABLEND`, `WRITEMASK`, `GLOW`, `LAYERBUMPEMBOSS`, `LAYERBUMPDOT3` | `C * alpha` |
| `ALPHASUB`, `MASKEDSUB`, `LAYERBUMPEMBOSSINV` | `C * (1 - alpha)` |
| `LIGHTMAPCOLOR`, `PROJECTIVESHADOW` | `C`; only stores its alpha for a later layer |

`LIGHTMAPCOLOR2X`, `LIGHTMAPINTENSITY`, and `LIGHTMAPINTENSITY2X` use the alpha that
an earlier layer stored. `LAYERBUMPDOT3` multiplies by the texture's alpha divided
by 128 and nothing else, so it usually darkens. Version 0.16.0 added 63 to it.

These settings of a layer were misunderstood before, or not known:

| Offset | Name | Meaning |
|---:|---|---|
| `0x0D` | `culling_mode` | 0 draws both sides, 1 leaves out one side, 2 the other. It was called `lighting_mode`. |
| `0x18` | `color_source_mode` | Where the light comes from: 0 constant 128, 1 vertex color, 2 the light of the object, 3 vertex color plus omni lights, 4 the light of the object times vertex color, 5 one color for the whole object. It was called `tfx_policy`. |
| `0x19` | `alpha_source_mode` | 0 constant 1.0, 1 vertex alpha, 2 one where the surface faces the camera and zero at its edges, 3 the reverse, 4 to 7 blend weights |
| `0x1B` | `fade_mode` | 1 fades in between the first and the last distance, 2 fades out between them, 3 fades in between the first two and out between the last two |
| `0x3E` | | 1: the layer ignores fog |
| `0x3F` | | 1: light reaches both sides of the surface |

- **Culling.** The game draws both sides of a surface as soon as one layer covers
  everything behind it: `WRITE` with alpha 255, no fade, and alpha test `ALWAYS`.
  The exception is a Material with layers for both sides (`0x00337F30`). The
  importer turns on **Backface Culling** by the same rule.
- **Alpha tests** compare a byte of which 128 is 1.0 with half of the reference. A
  decoded texture has 255 for 1.0, so the reference itself is the limit there.
- **24-bit textures** have no alpha, and the console reads 0.
- **Left out** are generated coordinates, which means reflections, and layers
  without an image or without the blend weight that they ask for. The Material
  lists them in `killzone_preview_skipped_layers_json`. A surface with no other
  layer is clear, such as the shine over an eye, unless the missing layer would
  cover it. The latter happens on no Material of the levels, and on one of the 258
  models: a part of the missile launcher in the first-person view.
- **Distance fades** are shown complete.

With **Compose Material Layers** off, the older policies show a single layer. They
are listed in
[Architecture](./architecture.md#112-single-layer-policies).

Between surfaces, Blender blends in linear light. This matters most for light that
is added, as in a sky with up to 14 layers: there the glow would be much too weak.
For a layer that lets a share `t` of the background through and adds the light `P`,
both display-encoded, the importer therefore uses

```text
added light = P^g
filter      = ((t * C0 + P)^g - P^g) / C0^g        g = 2.2, C0 = 0.5
```

which is exact over black and over a background of `C0`. The filter can exceed 1.
In the skies of eight levels, compared with the console's order and equation, the
mean error falls from 0.033 to 0.015, and the largest from 0.116 to 0.045, with
white as 1. Layers that paint over the background are left as Blender blends them:
the same fit makes them worse.

Pictures of ten levels, taken from the same viewpoints as those of the KillzoneBevy
renderer, differ in reflections, in the bloom that the game adds to the finished
picture, in scenery beyond the far plane, which the game does not draw, and
slightly in skies of many layers.

### Runtime decal evidence

The authorized NTSC-U catalog contains one shared
`localcache.ps2/lumps/custom.materialeffects.core` library with 11
`DecalResource` objects. No Core header contains a serialized
`DecalInstance`; level Cores also contain neither decal type name. The
instance, receiver groups, circular generated-vertex buffers, and individual
marks are created and maintained at runtime.

The parser preserves each resource's sort mode/order, per-receiver triangle
capacity and soft threshold, Random Rotation property, size range, fade-in
and fade time, clipping selection, Material token, identity words, and raw
serialized blob. The shipped resources all select BackToFront order 11 and
clipped projection, while capacities, thresholds, size ranges, fade times,
and Materials vary.

Pure runtime helpers reproduce the instruction-verified behavior that can be
used without guessing missing receiver data:

- one random scalar controls both size and angle, regardless of the reflected
  Random Rotation value on the traced retail path;
- unclipped marks use the oversized three-vertex
  `(-1,-1)/(3,-1)/(-1,3)` projector and `(0,0)/(2,0)/(0,2)` UVs;
- clipped footprints switch from that triangle to a square at `size == 0.2`,
  and the asymmetric back-side rejection accepts exactly `q == -0.5`;
- provisional budgets, approximately 1.5x capacity growth, the
  per-receiver `3*MaxDecals` cap, soft-pressure prefix selection, fade
  updates, RGB-preserving alpha replacement, wrapped ring spans, 48 queue
  buckets, signed depth keys, and descriptor bits are reproduced.

Projected geometry is deliberately not added to native level scenes because
the required live mark position/direction, random scalar, receiver/submesh
tag, receiver polygons, and lifecycle state are absent. Decal spans use the
ordinary multi-layer Material renderer; the add-on does not substitute a
hard-coded alpha-blend/no-Z-write preset. Street2 diagnostics now record the
11 shared resources and explicitly label runtime decal geometry as
unreconstructed.

Validate and inspect the shared resource policies without extracting them:

```powershell
python .\tools\kz_decal_probe.py 'D:\private\Killzone.iso' `
  --output '.\probe-output\decal-resources.json'
```

### Native level evidence

The catalog contains 47 paired `level.*.core` / `.corestream` resources: 39
campaign sublevels and 8 multiplayer levels. All 47 Core metadata files are in
`FILES03.DAT` and total 64,378,700 bytes; all 47 streams are in `FILES04.DAT`
and total 456,126,272 bytes. A further 41 self-contained variant-1
`*.missionscript.core` resources carry compiled or serialized mission scripts
separately from the spatial level lumps.

Level string tables identify zones, portals, render and light zones, static
and skinned instances, LODs, collision, paths, AI areas, lights, sounds,
effects, entities, and other gameplay objects. A native level is therefore a
compound Core object graph, not a geometry-only file.

#### Placement

No level has geometry that is placed without an object. Every model that is
visible in the game belongs to an object with a matrix. Version 0.16.0 and older
knew only two types of these, and showed the models of all others at the origin
as "direct world" geometry.

Build a directed graph of regular, Multi, and LOD static resources using
wrapper-child references. Across the 47 level Cores:

| Measure | Count |
|---|---:|
| Regular static leaves | 9,327 |
| Multi-static wrappers | 137 |
| LOD-static wrappers | 2,793 |
| Resource roots | 5,896 |
| Roots used by `StaticMeshInstance` | 3,158 |
| Roots used by `CollisionMeshInstance` | 1,985 |
| Roots used only by other placed objects, as they are at the start | 595 |
| Roots used only for another state of these | 137 |
| Roots used only by `Grass` | 10 |
| Roots that nothing uses | 11 |

Import every reference by recursively expanding all Multi children, selecting LOD
child zero, and applying the object's matrix. Do not import the regular leaves on
their own: that duplicates wrapper children and other levels of detail. Two static
targets and three collision-mesh targets are legal wrapper children rather than
roots and must still be processed. No resource is the target of both
`StaticMeshInstance` and `CollisionMeshInstance`.

| Objects | Leaf occurrences | Packet occurrences | Triangle occurrences |
|---|---:|---:|---:|
| `StaticMeshInstance` | 22,109 | 91,913 | 2,326,919 |
| `CollisionMeshInstance` | 15,928 | 236,641 | 7,259,592 |
| Other placed objects with a static model | 2,319 | 19,063 | 566,484 |

These are draw occurrences rather than physical storage totals because instances
repeat resources and unselected LOD children remain stored. Most of the visible
geometry is in the collision-mesh instances.

The other placed objects are:

| Type | Objects | Model |
|---|---:|---|
| `PickupAmmo`, `PickupHealth`, `PickupHandGrenades`, `WeaponPickupInstance` | 1,089 | `Data.Mesh Resource`, or `Settings.Mesh Resource` of the resource |
| `DestructibleObjectInstance`, `DestructibleObjectiveInstance` | 998 | `General.Normal Mesh Resource` of the resource |
| `SimpleAnimatingSkinnedMeshInstance` | 656 | `General.Resource` |
| `ToggleObject` | 343 | `General.Resource` |
| `PhysicsObjectInstance` | 86 | `General.Mesh Resource` of the resource |
| `LaserSensorInstance`, `ProximitySensorInstance` | 80 | `Resources.Model` of the resource |
| `DominationSwitchInstance` | 30 | `Resources.Neutral Mesh` of the resource |
| `FlagInstance` | 25 | `Neutral Resources.Mesh` of the resource |

"The resource" is the object that `General.Resource` names. Objects without a model
are not counted.

- The matrix is `General.Orientation`. If `General.Parent` is set, it is relative to
  that object.
- A `DominationSwitchInstance` has no matrix. It stands at the middle of the object
  that `General.TriggerArea` names.
- Destructible objects, flags, and control points name more models, for their
  other states: 572 destroyed ones, 50 flags, and 60 control points. The importer
  puts them at the same place, in a collection that is turned off.
- The 11 models that nothing uses are in `5.fields2` and in five multiplayer
  levels. The importer keeps them at the origin, also turned off.

#### Animated objects

`SimpleAnimatingSkinnedMeshInstance` and `ToggleObject` name the clip with which the
game starts them, in `Animation.Default Animation`. A clip that plays once leaves the
object in its last pose, and a clip that repeats starts with its first. The importer
applies that pose to the mesh. 302 of the 999 objects look different from the resting
pose: open doors, or soldiers who lie on the ground. The level collection gets no
armature for them. The clip is stored as `killzone_pose_animation_token`.

#### Grass

A `Grass` object places one model many times. 11 of the 14 objects have clumps, 60,422
in total. The importer reads this layout:

```text
u32 node_count
u32 clump_count
...                     fields by name: General.Name, the sorting fields
Generated.Nodes         node_count * 8 bytes, aligned to 8: a tree of boxes
clumps                  clump_count * 16 bytes
  i16[3] position       steps of 0.02
  u8     scale          / 64; counts twice along the clump's Y axis
  u8     angle          2 pi / 255, around the up axis
  i8[3]  up             / 127
  u8     unused
  u8[3]  color          / 255; the clump's only light
  u8     unused
rest                    offsets from the end of the clumps
  +48 u32 model token
  +64 f32 maximum view distance
  +68 f32 maximum distance at which the wind moves clumps
  +88 f32 maximum wind angle in degrees
```

The first of an object's last 16 bytes says whether the game draws it. This is off for
one object with 9,077 clumps, `0x01F082A4` in `7.1`, which the importer puts with the
other states.

#### Lights, light areas, and fog areas

The 47 levels have 258 `DirectionalLight` and 155 `OmniLight` objects, 205 `LightZone`
and 93 `RenderZone` areas.

**Light.** An object has one light for its whole mesh, from the area around the middle
of the mesh. The area with the highest priority counts. Nearer to its edge than its
fade distance, it is mixed with the next one, or with all lights of the level if there
is none. Each light of the area adds this to the six directions `d` along the axes:

```text
side(d) += (ambient + diffuse * max(0, dot(light direction, -d))) * intensity
```

A directional light shines along its own +Y. An omni light adds only its ambient
color. A surface mixes the three sides that it faces by the squares of its normal's
components. 1.0 leaves a texture as it is. The importer stores the six colors on the
object, and the materials look them up. Compared with the formula, a picture is off by
at most 0.0004.

**Fog.** A `RenderZone` is an outline in its own X and Y, from 0 to its height along its
own Z. The area around the camera counts, by the same rules for priority and edges.
Fog grows evenly from the start to the end distance, where it hides everything. The
color applies to everything except layers with the byte at `0x3E` set. The far plane
of the area is where the game stops drawing.

Areas with the same priority are ranked by the order in which the game's quicksort
leaves them, which `native_zones.py` repeats.

#### Sky

`SkyScene` lists the placed objects that are the sky, in 43 levels. The game draws them
before everything else. It moves the ones under `Objects.Nonmoving objects` along with
the camera, and leaves those under `Objects.Moving objects` in place. The first kind can
be as small as 8 meters, so the importer makes it larger until it is behind all of the
scenery. The layers of a sky share one origin. Their order comes from
`Sorting.Sort Order` of the meshes, 0 to 15, and the importer creates the objects in
that order.

#### Importing a level

1. In the add-on preferences, choose an authorized ISO or a directory
   containing `FILES.DAT` and `FILES01-04.DAT`.
2. Select **Scan / Rescan Importable Assets**. The persistent cache orders
   campaign chapters numerically, labels them with their retail chapter name
   and human-readable area, then lists the eight retail multiplayer maps.
3. Open **3D View > Sidebar > KZ Tools**.
4. Under **Import Map**, select a map and choose **Import Map**.

**Import Map Textures** is enabled by default. Disabling it bypasses native
Texture, AnimatedTexture, and Material decoding and imports geometry with the
diagnostic fallback material. The collections are described in
[Usage](./usage.md#what-is-in-the-collections).

An occurrence that selects one regular leaf is a transformed mesh object keyed by
its compact-directory identity. Null static instances and occurrences that expand
to multiple Multi children use an owner Empty; selected leaves are identity-local
children so the source placement matrix is applied exactly once. Repeated
occurrences remain distinct objects while sharing one mesh datablock per exact
regular-resource directory object.

The map root collection records the import product/operator, add-on version, counts
of all objects and occurrences, and the number of unique leaf meshes. Collision
occurrences also retain the collision group, enabled state, collision resource
token/type/directory key, visual mesh token/key, footer, and source matrix. This
metadata does not imply that collision geometry has been decoded. Standalone
static-model roots are explicitly marked as definition previews with
`killzone_level_placement_context_loaded = false`.

Objects retain the Core-local name index and flag, object/reference tokens, opaque
footer, exact directory identity, and all 16 source matrix values plus their
original `f32` bit pattern.

Each static mesh can contain `Native UV0`, `Native UV1`, `Native V4-8`,
`killzone_adc`, and `killzone_material_id` data when present in the source, and
has `Native Normal Shortness`.
The `Native UV*` Blender layers contain `(u, 1-v)` host coordinates while the
core parser retains the original source values. Native Materials are assigned
per face, and exactly decoded selected textures become persistent packed
Blender Images. Packing is required so decoded pixel buffers survive saving and
reopening a `.blend`.

Materials combine their layers as described in
[Combined layers](#combined-layers). Source archive paths, Core/CoreStream hashes,
packet counts, triangle counts, graph totals, texture formats, and decoding status
are stored as custom properties.

For a reproducible headless preview plus a per-texture investigation log, run
[tools/kz_level_preview.py](../tools/kz_level_preview.py) from the workspace
root:

```powershell
& 'D:\Blender Foundation\Blender 5.2\blender.exe' `
  --background --factory-startup `
  --python '.\tools\kz_level_preview.py' -- `
  'D:\private\Killzone.iso' `
  'localcache.ps2/lumps/level.10.mountainpass.core' `
  --blend '.\probe-output\level10-mountainpass-complete-static-preview.blend' `
  --png '.\probe-output\level10-mountainpass-complete-static-preview.png' `
  --overview-png '.\probe-output\level10-mountainpass-complete-static-overview.png' `
  --material-png '.\probe-output\level10-mountainpass-material-diagnostic.png' `
  --report '.\probe-output\level10-mountainpass-complete-static-diagnostics.json' `
  --texture-log '.\probe-output\level10-mountainpass-texture-investigation.json'
```

See [Companion tools](./companion-tools.md#kz_level_previewpy) for all options
and texture-log statuses.

#### Validation

All 47 levels import in Blender 5.2 without an error. All 12,342 Materials that they
use are shown with combined layers, although some of them without a reflection. No mesh
has an empty material slot, and the number of clumps in Blender is the number in the
files.

Some Materials served as examples in earlier versions of this document, and are now
shown like this:

| Level | Material | Shown |
|---|---|---|
| Mountain Pass | `0x00FB0B4A`, the foliage on 411 static instances | `LIGHTMAPCOLOR` with alpha `GREATER 204`, then `ALPHAADD` over it. The first layer only stores alpha. |
| Mountain Pass | `0x00FB09EA` | `ALPHAADD`, without the `ALPHAMUL` reflection |
| Mountain Pass | `0x005436FE`, sandbags and rock | Its one `ALPHAADD` layer. The 14 meshes belong to collision-mesh instances. |
| HQ Grounds | `0x0054515A`, `0x005450C0` | `ALPHAADD`, then baked light with `LAYERBUMPDOT3` |
| HQ Grounds | `0x0053C0AC`, which has no texture | A plain color with the object's light |
| Approach | `0x060C4C60`, foliage on 49 instances | `MASKEDWRITE` with alpha `GREATER 204`, then `ALPHAADD` over it |
| Approach | `0x060C35C8`, water | The first frame of its two animated layers, without the two reflections |

Mountain Pass uses 301 textures: 232 `ALPHA_8`, 48 `INDEX_8`, 18 `INDEX_4`, two
`RGBA_8888`, and one `RGB_888`. None is missing.

The model `0x00566D60`, once shown as `Direct 0001` at the origin of Mountain Pass, is
the rock face `KillzoneEntity_RockFace`, a destructible object.

Not imported are collision geometry, portals and visibility, paths, AI, effects,
characters that a script creates, other levels of detail, and the logic of the
gameplay objects. There is no native export.

## Bundle layout

See [Killzone Asset Bundle format](./bundle-format.md) for the folder layout,
manifest fields, and `.kzm` binary layout.

## Next evidence gate

Everything that a level places is imported at its first level of detail, and Materials
combine their layers. The next native milestones are:

1. Reconstruct reflections and other generated coordinates. They depend on the camera,
   so they need shader nodes instead of a UV layer. They are the largest difference left
   between a picture of an import and one of the game.
2. Read the expressions of faces (`SkinnedBlendShapeResource`) as shape keys.
3. Portals and visibility between zones, which say what the game does not draw from a
   place. The normal of a portal points into its front zone.
4. Wind for grass, and AnimatedTextures that play their frames. All values for both are
   stored.
5. Validate selected retail clips against runtime poses. Complex events, crossfades,
   partial-body masks, and additive/reference-removal ordering remain separate
   evidence gates.
6. Capture live decal marks and receiver polygons/tags before connecting the
   proven projection, clipping, lifecycle, and ordinary Material submission
   path to Blender geometry.
7. Decode collision geometry and add other level semantics only after their
   resource layouts and coordinate transforms are independently validated.
8. Keep native export blocked until unchanged parse/serialize identity,
   edited-data encoding, archive repacking, and game-side acceptance are
   demonstrated.
