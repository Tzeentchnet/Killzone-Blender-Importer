# Killzone Asset Tools Architecture

[Back to the project overview](../README.md)

This document describes the implemented architecture of Killzone Asset Tools
after version 0.16.0, as it is in this repository. The changes since then are
not released yet.

Format layouts, corpus measurements, decoding equations, and detailed runtime
evidence belong in the [technical reference](./technical-reference.md). This
document focuses on how the software is organized and why its boundaries
exist.

## 1. Scope

Killzone Asset Tools is a Blender 5.2 extension and a set of companion Python
tools for read-only inspection and import of authorized Killzone disc data.

The implemented product supports:

- direct ISO 9660 and extracted DAT access;
- strict `FILES.DAT` catalog parsing;
- persistent discovery of importable maps, models, textures, and animation
  banks;
- default-LOD map import with every object that the level places, its lights,
  light and fog areas, sky, and grass;
- standalone static-model import;
- standalone skinned-model, Skeleton, and rigid-weight import, including
  static meshes linked to a bone and the heads of characters;
- compatible native animation baking to Blender Actions;
- standalone texture import as packed Images;
- exact decoding of the proven native texture families;
- structural native Material nodes, and visible materials that combine all
  layers with the game's blend equations;
- a project-owned asset bundle format for controlled interchange tests.

The project does not currently support:

- writing edited Blender data back into native Killzone resources;
- rebuilding or repacking `FILES*.DAT`;
- collision geometry, AI, gameplay, path, effect, or sound import;
- reflections, moving textures, and the game's effects on the finished picture;
- the expressions of faces;
- runtime-generated decals, or actors that a level's scripts create;
- game or recomp mod injection.

These are architectural boundaries, not hidden or partially enabled features.

## 2. Superseded assumptions

The original plan predated direct corpus and runtime evidence. The following
assumptions have been removed:

| Legacy assumption | Current evidence and decision |
|---|---|
| Assets would be loose files or use an unknown PAK/BIG archive | The disc uses `FILES.DAT` plus `FILES01-04.DAT`; catalog paths are virtual records inside those containers. |
| A separate C++ or Rust dumper was required before Blender integration | The pure-Python core reads authorized ISOs and DAT directories directly with bounded random access. |
| A generated interchange bundle would be the primary native workflow | Native read-only import is direct. The project-owned bundle remains separate and its UI is currently hidden. |
| Blender 3.6 LTS was the target | The minimum is Blender 5.2. The extension manifest sets no maximum version; 5.2.2 and 5.3.0 are tested. |
| Native import and export would be developed together | Native parsing is read-only. Native encoding remains blocked by explicit evidence gates. |
| Recomp asset overrides and mod packages were part of the add-on architecture | Recomp integration is outside the current product boundary. Runtime evidence may inform parsers without creating an injection pipeline. |
| Static levels could be reconstructed from `StaticMeshInstance` records alone | Levels also have collision-backed visual occurrences, and 3,307 other objects with a place of their own. |
| Models that no instance refers to are world geometry at the origin (until 0.16.0) | All 753 of them belong to pickups, destructible objects, and similar types, which say where they go. Nothing is placed at identity without such an object. |
| A decoded texture was equivalent to final game shading | Textures are providers in a larger material and runtime pipeline. The visible Blender shader combines all layers, and each material lists what it leaves out. |
| Materials had to stay unlit without the game running (until 0.16.0) | The light of a surface comes from the light areas of the level, and can be computed from the file. |

Calendar estimates, staffing tables, hypothetical format structures, and
unimplemented exporter sketches were intentionally removed.

## 3. Architectural principles

### 3.1 Evidence before conversion

Every native conversion must be supported by at least one of:

- corpus-wide structural validation;
- executable or recomp behavior;
- runtime capture;
- independently reproducible decoding output.

Unknown fields are preserved or reported. The importer does not invent
semantics to make an asset appear more complete.

### 3.2 Strict, bounded parsing

Native parsers validate:

- declared sizes and offsets;
- count limits and integer ranges;
- alignment and section boundaries;
- catalog/container containment;
- duplicate and ambiguous identities;
- string indices and optional UTF-8 decoding;
- finite numeric values;
- exact packet and payload framing.

Malformed archive structure is fatal. Unsupported per-asset candidates may be
recorded as scan issues so other independently valid assets remain available.

### 3.3 Native formats are read-only

No native serializer is registered. An imported mesh, image, Action, or
Material cannot be exported to `Core`, `CoreStream`, or `FILES*.DAT`.

The project-owned bundle format is not a native Killzone format. Its
round-trip guarantees do not imply native encoder support.

### 3.4 Blender isolation

Modules under `io_scene_killzone/core/` do not import `bpy`. They return
immutable Python data structures and explicit errors.

Blender-facing adapters live at the package root:

- `native_level_io.py` (map import and materials)
- `native_level_objects.py` (the objects of a map, and their light)
- `native_level_view.py` (fog and sky for a viewpoint)
- `native_layer_nodes.py` (shader nodes for combined layers)
- `native_grass_nodes.py` (geometry nodes for grass)
- `native_model_meshes.py` (meshes of static and skinned models)
- `native_static_io.py`
- `native_skinned_io.py`
- `native_animation_io.py`
- `native_texture_io.py`
- `native_blender_data.py` (shared bulk mesh and packed-image builders)
- `scene_io.py`

This separation keeps format tests runnable under ordinary Python.

### 3.5 Preserve source identity

Imported datablocks retain source paths, object tokens, directory identities,
hashes, format names, counts, and policy decisions as custom properties.
Packed images and fake-user Actions survive saving and reopening a `.blend`.
An image that no material node samples gets a fake user, and importing the
same asset again must not clear it.

## 4. System context

```text
Authorized ISO or extracted DAT directory
                    |
                    v
        ISO 9660 / DAT archive source
                    |
                    v
          FILES.DAT virtual catalog
                    |
          +---------+----------+
          |                    |
          v                    v
 Persistent asset cache   Direct asset loaders
          |                    |
          v                    v
   KZ Tools selectors     Pure native parsers
          |                    |
          +---------+----------+
                    |
                    v
              Blender adapters
                    |
                    v
 Collections, Meshes, Armatures, Materials,
 packed Images, Lights, Empties, and slotted Actions
```

Most companion command-line tools use the same pure core without Blender. The
two preview tools run inside Blender and also use the adapters.

## 5. Dependency direction

```text
operators.py
    |
    +--> native_*_io.py / scene_io.py
    |          |
    |          +--> core/*
    |
    +--> core/native_asset_catalog.py
    +--> core/native_animation_resource.py

tools/kz_level_preview.py, tools/kz_skinned_preview.py
    |
    +--> native_*_io.py
    +--> core/*

other tools/*
    |
    +--> core/*

tests/test_*.py --> core/*
tests/blender_smoke.py --> Blender adapters + core/*
```

The core must never depend on Blender adapters or operators. Tools must not
duplicate parser logic that belongs in the core.

## 6. Archive and container layer

### 6.1 ISO 9660

[`iso9660.py`](../io_scene_killzone/core/iso9660.py) provides bounded ISO 9660
record discovery and file-range reads. It validates redundant endian fields,
logical block sizes, volume bounds, directory depth, record counts, and file
extents.

The parser does not mount or extract the whole disc.

### 6.2 DAT catalog

[`killzone_dat.py`](../io_scene_killzone/core/killzone_dat.py) parses the
recursive metadata stored at the start of `FILES.DAT`. It resolves each
virtual path to:

- package index;
- container name;
- byte offset;
- byte size;
- raw catalog flags.

Path collisions, cycles, orphan records, unsafe names, and out-of-container
ranges are rejected.

### 6.3 Unified archive source

[`archive_source.py`](../io_scene_killzone/core/archive_source.py) exposes the
same interface for:

- an ISO containing all five containers; or
- a directory containing `FILES.DAT` and `FILES01-04.DAT`.

Consumers request catalog entries or bounded ranges. They do not need to know
whether bytes came from an ISO extent or an extracted file.

## 7. Persistent asset discovery

[`native_asset_catalog.py`](../io_scene_killzone/core/native_asset_catalog.py)
performs the manual first scan exposed in add-on preferences.

The cache stores:

- resolved source path and source type;
- container sizes;
- naturally ordered map entries and display labels;
- standalone texture entries: files that are one texture, and textures with a
  name of their own inside other files;
- uniquely selectable static and skinned model roots, with the names of weapons
  and characters where a `WeaponModelSetResource`, `HumanoidActorResource`, or
  `MenuCharacterSelectResource` supplies one;
- animation-bank paths, clip counts, and lightweight clip identities,
  durations, and playback modes;
- explicit issues for unsupported candidates.

The cache is serialized as versioned JSON in `AddonPreferences`. It is reused
across Blender files. Changing the configured source path invalidates the
active cache until the user rescans.

The validated NTSC-U scan produces:

| Cached category | Count |
|---|---:|
| Maps | 47 |
| Standalone textures | 156 |
| Static model roots | 93 |
| Skinned model roots | 165 |
| Total model roots | 258 |
| Animation banks | 353 |
| Unsupported model-graph issues | 0 |

The textures are the 19 loading screens and 137 pictures of the main menu. Of
the model roots, 136 come from `allweapons.default.core`, which repeats six
mesh tokens. Copies are collapsed only when their object and CoreStream bytes
match; a conflicting copy is still reported as an issue.

Counts are corpus-dependent and are not hard-coded admission requirements.

### 7.1 Map naming and ordering

Campaign maps are sorted by numeric chapter and then area, so chapter 10 does
not appear after chapter 1. Display labels combine the retail chapter name
with a human-readable internal area name.

Multiplayer maps follow campaign maps and use the eight retail map names.

### 7.2 Model-root discovery

A Core can contain multiple model roots. Cache entries therefore identify a
model by:

- archive path;
- model kind;
- root object token;
- section offset;
- object index.

Root tokens that remain duplicated after identical copies are collapsed are
not selectable. A `SkinnedBlendShapeResource` stands for a face with
expressions, and is read as the plain mesh that it names as its fallback.

[`native_weapon_set.py`](../io_scene_killzone/core/native_weapon_set.py) reads
weapon names from `WeaponModelSetResource` records. The names only label
entries, so an unrecognized record is skipped instead of failing the scan.

[`native_character.py`](../io_scene_killzone/core/native_character.py) reads the
name of each character with its body and heads. Different appearances in one
character Core have different names, such as `Helghast 3rd Soldier Variant 3`.

## 8. Generic Core framing

[`core_format.py`](../io_scene_killzone/core/core_format.py) validates the
fixed Core header and string table. Strings retain raw bytes because not every
entry is valid UTF-8.

[`native_core_sections.py`](../io_scene_killzone/core/native_core_sections.py)
reads the sections of a Core in order, without searching for type names. Each
section says where the next one begins, how its object directory is laid out,
and which fields its objects have. `NativeCoreFields` uses that description to
read fields by name. A section that does not lead to the next one, or to the end
of the file, is an error.

Files of variant 1 have no CoreStream. Their objects hold the pixels, vertices,
and tracks themselves, right after the list of chunk sizes. All readers accept
both. [`native_core_files.py`](../io_scene_killzone/core/native_core_files.py)
reads a Core with its CoreStream and the palette of the glow textures.

`NativeObjectKey(section_offset, object_index)` is the stable directory
identity. A 32-bit object token alone is not always unique.

The current validated corpus contains:

| Structure | Count |
|---|---:|
| Catalog files | 11,569 |
| Catalog directories | 1,163 |
| Core resources | 653 |
| Paired CoreStream resources | 514 |
| Variant-1 self-contained Cores | 139 |

## 9. Domain parsers

### 9.1 Static geometry

[`native_static_geometry.py`](../io_scene_killzone/core/native_static_geometry.py)
decodes the verified DMA/VIF packet families into positions, normals, ADC
state, UV sets, optional V4-8 color, auxiliary bytes, and triangle strips.

[`native_mesh_settings.py`](../io_scene_killzone/core/native_mesh_settings.py)
reads how the game draws a mesh: its place in the drawing order, its shadows,
and the largest distance at which it is visible.

[`native_level.py`](../io_scene_killzone/core/native_level.py) builds graphs of:

- `RegularStaticMeshResource`;
- `MultiStaticMeshResource`;
- `LodStaticMeshResource`.

Multi nodes expand all children. LOD nodes select child zero under the current
default-LOD policy.

The measured level corpus contains 9,327 regular resources and 164,630 packets
across 18 packet-tail shapes.

[`native_static_mesh.py`](../io_scene_killzone/core/native_static_mesh.py)
retains the earlier narrow leading-root packet-directory validator. The
generic static geometry path is used for current Blender imports.

### 9.2 Level graph

A level is not a flat mesh. The render plan contains:

- explicit `StaticMeshInstance` occurrences with source matrices;
- explicit `CollisionMeshInstance` visual occurrences with source matrices;
- occurrences of all other placed objects, with the models of their other
  states kept apart;
- the models of grass;
- models that no object of the level uses, also kept apart;
- shared resource leaves and wrapper expansion.

[`native_placement.py`](../io_scene_killzone/core/native_placement.py) reads the
objects that place a model through another resource, and
[`native_grass.py`](../io_scene_killzone/core/native_grass.py) reads grass.

The verified 47-level graph has:

- 5,896 static resource roots;
- 21,762 static instances with 22,109 default-LOD leaf occurrences;
- 11,970 collision-mesh instances with 15,928 default-LOD leaf occurrences;
- 3,307 other placed objects: 1,089 pickups, 998 destructible, 656 animated,
  343 toggle, and 86 physics objects, 80 sensors, 30 control points, and 25
  flags;
- 682 models of other states of these;
- 11 grass objects with 60,422 clumps;
- 11 models without a place, in 6 levels.

### 9.3 Lights, areas, and posed models

[`native_zones.py`](../io_scene_killzone/core/native_zones.py) reads the lights,
light areas, fog areas, and the sky of a level, and computes the light and the
fog at a point as the game does. The 47 levels have 258 directional and 155 omni
lights, 205 light areas, and 93 fog areas. 43 have a sky.

[`native_posed_model.py`](../io_scene_killzone/core/native_posed_model.py)
applies the clip with which the game starts an animated object, at its last pose
if it plays once and at its first if it repeats.

### 9.4 Native textures

[`native_texture.py`](../io_scene_killzone/core/native_texture.py) decodes the
19 files that hold one PSMT8/CSM1 texture each, the loading screens.

[`native_level_material.py`](../io_scene_killzone/core/native_level_material.py)
handles all other texture definitions, including:

- `INDEX_4`;
- `INDEX_8`;
- `ALPHA_4`;
- `ALPHA_8`;
- `RGBA_8888`;
- `RGB_888`;
- `GLOW_8`, with the palette that the game makes from
  `effects/glow/glow-palette.act`;
- animated texture references;
- normal and complement palette candidates.

Texture structure is always validated, but only textures used by the selected
Materials are decoded to pixels. The complement bank is decoded only for layers
whose palette policy can select it.

The full corpus has 13,891 physical variant-5 texture definitions. The 47
levels contain 12,566 logical texture tokens.

### 9.5 Materials

Native Materials are parsed structurally into ordered layers and preserved
state. Each layer records its provider, operation, coordinate selector, wrap,
filter, test, blend-related fields, palette policy, optional transforms, and
opaque bytes. The word after the last layer says what the surface is made of.

The architecture separates:

1. exact provider decoding;
2. proven coordinate routing;
3. the plan for combining the layers;
4. the shader nodes that carry out the plan.

[`native_layer_stack.py`](../io_scene_killzone/core/native_layer_stack.py) makes
the plan. It turns each layer into a step with the game's blend equation, its
source of color and alpha, and its alpha test, and lists every layer that it
has to leave out with the reason. This prevents a material with a missing layer
from being mistaken for a complete one.

### 9.6 Skeletons and skinned geometry

[`native_skeleton.py`](../io_scene_killzone/core/native_skeleton.py) parses the
packed Skeleton hierarchy, names, attachments, bounds, categories, and
serialized temporary transforms.

[`native_skinned_geometry.py`](../io_scene_killzone/core/native_skinned_geometry.py)
decodes regular skinned DMA/VIF packets and selector-to-bone assignments.

[`native_skinned_model.py`](../io_scene_killzone/core/native_skinned_model.py)
discovers graph roots, expands Multi nodes, selects LOD0, resolves one
Skeleton, and selects the required materials and textures. It also resolves
each `LinkedStaticMeshResource` to its static leaves and one named bone, and
adds the head of a character that has one in a second model. The bones of the
two Skeletons rest within 0.07 mm of each other, so both use the body's.

The importer creates one source-order bone influence at weight 1.0 per target.
A face has its plain mesh. Its expressions are not read.

The standalone importer interprets serialized temporary transforms as
row-vector global inverse-bind matrices, transposes them for Blender, and
inverts them to construct a candidate rest pose. This interpretation is
recorded as diagnostic metadata.

### 9.7 Animations

[`native_animation.py`](../io_scene_killzone/core/native_animation.py) decodes
packed tracks, all nine time modes, fixed and adaptive translation, scale, all
verified rotation codecs, and retail VU0 interpolation behavior.

[`native_animation_resource.py`](../io_scene_killzone/core/native_animation_resource.py)
parses BoneMaps and clip objects, binds track names to Skeleton bones, samples
native poses, and preserves clip policy.

The Blender batch policy admits a clip only when its binding covers every
source Skeleton bone. Extra bank tracks may remain unmatched and are recorded.

### 9.8 Decals

[`native_decal.py`](../io_scene_killzone/core/native_decal.py) preserves the
11 verified shared `DecalResource` policies and pure runtime-policy helpers.

Projected decal geometry is runtime-generated and is not fabricated during
level import.

## 10. Blender adapter layer

### 10.1 Map import

[`native_level_io.py`](../io_scene_killzone/native_level_io.py) converts a
`NativeLevel` into:

```text
Killzone <map>
|-- Sky
|-- Props
|   |-- Static Instances
|   |-- Collision Mesh Instances
|   |-- Pickups, Destructible Objects, ...
|   `-- Grass
|-- Other States             (turned off)
|-- Models Without A Place   (turned off)
`-- Lights And Areas         (turned off)
```

[`native_level_objects.py`](../io_scene_killzone/native_level_objects.py) creates
the objects. Repeated occurrences remain distinct Blender objects while sharing
exact decoded mesh datablocks. A collision-mesh occurrence uses its reflected
`General.MeshResource` for visible geometry and retains the companion
collision-resource identity as metadata; collision geometry is not decoded.
An animated object is a mesh in its first pose, without an Armature.

A grass object is one Blender object with a point for each clump. Geometry nodes
put the model on the points, so that thousands of clumps do not become
thousands of objects. All are shown at the first level of detail and without
wind.

Each object stores six colors as custom properties: the light that the game
computes for it from its light area, one for each side. The materials look them
up. The Blender lights in the last collection are only for reference.

Fog depends on the camera, which a file does not have. A map is imported
without fog, and with the sky around all of it.
[`native_level_view.py`](../io_scene_killzone/native_level_view.py) sets both
for a viewpoint. The distance beyond which the game draws nothing is only stored,
as `killzone_far_plane` on the fog areas.

When **Import Map Textures** is disabled, the core skips Texture,
AnimatedTexture, and Material decoding. Meshes use a diagnostic fallback
material.

When enabled, selected images are decoded, packed, and referenced by native
Material nodes.

### 10.2 Static model import

[`native_static_io.py`](../io_scene_killzone/native_static_io.py) imports one
uniquely selected static graph root into a dedicated collection. It uses the
same LOD0 expansion, packet decoder, materials, packed images, and preview
policy as map geometry.

### 10.3 Skinned model import

[`native_skinned_io.py`](../io_scene_killzone/native_skinned_io.py) creates:

- a source-order Armature;
- LOD0 mesh parts;
- one vertex group assignment per target;
- linked static meshes, built at their bone's rest transform with one
  full-weight vertex group;
- Armature modifiers;
- selected native Materials and packed images;
- source and validation metadata.

Static and skinned model adapters use the same host-corrected direct-UV
routing, bounded material-preview policies, and packed-image path as map
geometry.

### 10.4 Animation baking

[`native_animation_io.py`](../io_scene_killzone/native_animation_io.py)
converts sampled native poses into Blender 5.2 slotted Actions.

Actions preserve:

- source clip token and directory key;
- playback mode and event token;
- BoneMap identity;
- bake and scene rates;
- unmatched track names;
- root-trajectory policy;
- maximum matrix decomposition residual;
- Core and CoreStream hashes.

The sidebar builds a cached multi-select list from the model Core and
optionally one explicit shared bank. All clips are selected by default for
backward-compatible behavior, while **All** and **None** controls make bounded
imports explicit. Libraries with no selected clips are not loaded. The Action
writer, legacy retry policy, and decomposition tolerance are persistent add-on
preferences rather than per-scene sidebar controls.

Two Action writers share the same native sampling and decomposition stage:

- **Optimized Bulk FCurves** creates the slot, layer, strip, channel bag, and
  FCurves directly; writes coordinates and linear interpolation with
  `foreach_set`; and reduces exactly constant channels to one key.
- **Legacy Keyframe Insert** retains the original per-pose-bone
  `keyframe_insert` implementation as a known-working fallback.

Automatic fallback retries only Blender bulk-writing failures. Native decode
or decomposition failures are not retried because both writers consume the
same validated channels. Actions record the writer used, scalar keyframe
count, FCurve count, and fallback totals.

The preference-level residual tolerance defaults to `0.05`. Sampled-track
motion is the default; total-distance root reconstruction is a separate
opt-in API policy.

### 10.5 Standalone texture import

[`native_texture_io.py`](../io_scene_killzone/native_texture_io.py) creates a
persistent packed Blender Image with source and decoded hashes. The
**Import Texture** panel lists the loading screens and the named pictures of the
main menu. Map and model imports create their referenced images automatically.

### 10.6 Project-owned bundle adapter

[`scene_io.py`](../io_scene_killzone/scene_io.py) imports and exports version-1
project-owned bundles.

The bundle path can:

- preserve an unchanged `.kzm` mesh byte-for-byte;
- preserve attached original blobs byte-for-byte;
- write edited project-owned `.kzm` data;
- retain unknown interchange chunks.

It cannot encode edited native Killzone data. No bundle operators are currently
registered; the functions are available from Python. See
[Killzone Asset Bundle format](./bundle-format.md).

## 11. Material preview architecture

Every serialized native layer remains inspectable. Visible output is connected
only through named preview policies.

### 11.1 Combined layers

With **Compose Material Layers** on, which is the default, a material is shown
as `composed-layers`.
[`native_layer_nodes.py`](../io_scene_killzone/native_layer_nodes.py) builds one
group of nodes for each step of the plan, and works on display-encoded values,
as the console does. The steps cover:

- the operations that write, add, and multiply, and `LAYERBUMPDOT3`;
- texture color and alpha, with the console's scale in which 128 is 1;
- the six sources of a layer's color: a constant, the vertex color, the light of
  the object, combinations of these, and the single light of grass;
- blend weights and vertex alpha as the source of alpha;
- alpha tests, culling, UV sets, and texture transforms;
- fog.

Left out are reflections and other generated coordinates, and layers that move
or change while the game runs. The profile is then
`composed-native-layers-incomplete`, and
`killzone_preview_skipped_layers_json` has the reasons. A surface without any
other layer is clear, unless the missing one would cover it. Only then, or if an
image is missing, the material keeps its plain diagnostic color. The finished picture has
no bloom.

Within one material, the result is the console's. What is behind a surface is
added by Blender, in linear light. That would make a glow over other surfaces
much too weak, so a material that only adds light also changes how much shows
through. The result is then exact over black and over medium gray. See-through
paint is left as Blender blends it.

The nodes were compared with pictures of the KillzoneBevy renderer, which reads
the same files, from the same viewpoints in ten levels. Four things still
differ: bloom, reflections, scenery beyond the game's view distance, and, by a
little, skies made of many layers.

### 11.2 Single-layer policies

With the option off, one of the older policies shows a single layer, or two:

- `layer0-write`: bounded direct-UV layer-0 `WRITE`, including six-float
  transforms;
- `single-layer-*-alphaadd-v4-8`: exact admitted indexed `ALPHAADD` with
  Native V4-8 modulation;
- `two-layer-maskedwrite-alphaadd-cutout`: artist-approximation foliage
  preview using a byte-quantized strict decoded-alpha cutout while preserving
  both native passes and their unresolved framebuffer behavior;
- `diagnostic-color-layerN`: structurally selected decoded provider color;
- `diagnostic-v4-8-color-layerN`: decoded provider color modulated by
  serialized Native V4-8 outside exact depth/blend admission.

`artist-fallback-layerN` is an opt-in decoded color for Materials that nothing
else admits, in both cases.

Connected previews replace the diagnostic Principled surface with an unlit
Emission shader at strength 1.0, mixed with a Transparent shader when alpha is
used. Map and model imports switch the scene to the Standard view transform by
default so that these colors are not tone-mapped.

### 11.3 V4-8 modulation

For admitted source-color paths, the preview uses:

```text
RGB   = min(texture.rgb * vertex.rgb * (255 / 128), 1.0)
alpha = clamp(texture.a * vertex.a * (255 / 128))
```

This reflects the measured convention that source value 128 represents 1.0. RGB
is a product of display-encoded values, as on the GS. Blender works in linear
light, so the node graph raises the vertex factor to the power 2.2 before the
multiplication. Alpha is not gamma-encoded and stays linear. See
[Orientation, texel centers, and color space](./material_shader_research.md#45-orientation-texel-centers-and-color-space).

HQ Grounds Material `0x0055A49C` demonstrates why provider and final color
must remain separate. Texture `0x0055A886` is uniformly opaque white, while
serialized V4-8 is `(37, 36, 32, 128)`. A texture-only diagnostic renders
white; the V4-8 diagnostic produces the evidenced dark gray-brown tint. Its
`z_write=1` state remains outside exact `ALPHAADD` admission.

### 11.4 Unresolved material behavior

The following remain unresolved or only partially bounded:

- reflections and other generated coordinate routes;
- runtime Material mutation, and textures that play frames;
- exact GS byte truncation, which the nodes do not repeat;
- the drawing order of transparent surfaces, which Blender decides by object.

Preview metadata must state these limits.

## 12. Blender UI and preferences

[`operators.py`](../io_scene_killzone/operators.py) owns registration,
preferences, dynamic cached selectors, operators, and the **KZ Tools** sidebar.

The sidebar has a parent panel with four collapsible sub-panels, shown once a
valid cache exists:

- **Material Preview** — view transform, combined layers, and the opt-in
  fallback for all imports
- **Import Map** — everything that a level places; after an import, also the
  buttons for fog and sky
- **Import Model** — standalone definition/model preview without map placement
- **Import Texture** — loading screens and menu pictures; closed by default

ISO or DAT selection and animation writer settings are intentionally located
in add-on preferences rather than per scene.

The additional animation-bank selector uses Blender's searchable popup and
includes each exact `.core` filename in its label. Third-person character
models with no model-Core clips show a bounded hint to try
`allweapons.default.core`; vehicle and turret paths are excluded from that
heuristic.

The scan is manual because it reads and validates hundreds of Core headers and
selected object directories. Cache schema 4 records the names of weapons,
characters, and pictures, and lightweight clip metadata so model and bank
selection can rebuild the checklist without decoding animation payloads. The resulting cache avoids repeating that work
for every Blender file. Upgrading from an earlier schema requires one rescan.

The scan reports progress through the mouse cursor. **Show Skipped Candidates**
lists the recorded issues. A digest stored beside the cache lets panels reuse
the parsed catalog without copying the JSON on every redraw.

Bundle import/export operators are hidden until that workflow is ready for
normal users.

## 13. Error and diagnostic model

Expected native-data failures derive from `KZAssetError`.

Rules:

- archive-integrity failures cancel the operation;
- a failed or cancelled import removes every datablock it created;
- changed archive sources invalidate cached selections;
- stale cache indices require a rescan;
- unsupported candidate graphs become explicit cache issues;
- importers do not return success-shaped placeholders for malformed assets;
- animation clips above the configured residual are recorded as failures;
- incompatible clips are counted and skipped explicitly;
- unresolved material state is represented in nodes and custom properties.

Important custom properties include:

- source paths and hashes;
- object and resource tokens;
- section offsets and object indices;
- packet, triangle, and vertex counts;
- texture format and decode status;
- material preview mode and shader status;
- Skeleton and root tokens;
- animation residual and unmatched track data;
- per-phase map import timings.

## 14. Companion tools

The scripts under [`tools/`](../tools/) exercise the same core without
requiring the sidebar workflow. [Companion tools](./companion-tools.md)
documents their options and output.

| Tool | Role |
|---|---|
| `kz_asset_probe.py` | ISO/container inventory, hashing, and private extraction |
| `kz_catalog.py` | Full virtual catalog validation and reporting |
| `kz_core_scan.py` | Core header, variant, and first-type inventory |
| `kz_static_mesh_scan.py` | Narrow leading-root static packet-directory validation |
| `kz_level_preview.py` | Reproducible map import, render, and texture diagnostics |
| `kz_skinned_preview.py` | Reproducible skinned model, rig, texture, and Action diagnostics |
| `kz_decal_probe.py` | Shared decal-policy reporting |

Tools write reports and previews supplied by the user. No game data is shipped
with the repository.

## 15. Validation architecture

### 15.1 Pure-Python tests

The `tests/test_*.py` suite covers:

- ISO and DAT bounds, and archive stream reuse;
- project-owned mesh and bundle validation;
- catalog validation;
- Core framing;
- static packet families and graph expansion;
- texture and material parsing;
- Skeleton and skinned packet decoding;
- packed animation codecs and sampling;
- decal policies;
- repeated mesh resources, linked static weapons, and weapon names;
- fields by name, files without a CoreStream, and characters with their heads;
- placed objects, grass, lights, light and fog areas, and the plan for combining
  layers;
- cache serialization, map labels, and ordering.

The suite contains 147 passing tests.

### 15.2 Blender smoke test

[`blender_smoke.py`](../tests/blender_smoke.py) validates actual Blender 5.2
behavior, including:

- bundle import/edit/export;
- native image creation and packing;
- static and skinned source-V-down to Blender-V-up UV conversion, including
  authored repeat-tile offsets;
- axis-aligned six-float UV transforms, mixed-axis wrap, and native alpha-test
  comparisons;
- map collection and instance structure, with placed objects, other states,
  posed models, grass, lights, areas, sky, and fog;
- geometry-only map policy;
- static model import;
- Armature, weights, and deformation, including linked static weapons;
- image reuse on repeated imports and removal of datablocks after a failed
  import;
- exact Native V4-8 color storage;
- legacy and optimized Action baking, selected-clip batching, constant-channel
  reduction, automatic fallback, and repeat policy;
- the nodes for combined layers, light, and fog, whose results are evaluated
  and compared with the equations;
- bounded and diagnostic material preview graphs, including the MASKEDWRITE
  foliage cutout and the artist fallback;
- panel and operator registration, cached selectors, and texture import;
- add-on-preference animation settings and the shared-bank character hint.

Fixtures are generated procedurally and contain no game data.

GitHub Actions runs a pyflakes-level lint, the pure-Python tests, and this smoke
test with the `bpy` 5.2.0 wheel on every push and pull request.

### 15.3 Authorized corpus validation

Real-disc validation is run separately because game data cannot be committed.
JSON diagnostics, counts, and screenshots may be retained locally, but the ISO
and DAT containers remain private.

Corpus claims must be reproducible with documented tools and selectors.

## 16. Repository structure

```text
io_scene_killzone/
|-- __init__.py
|-- blender_manifest.toml
|-- operators.py
|-- native_level_io.py
|-- native_level_objects.py
|-- native_level_view.py
|-- native_layer_nodes.py
|-- native_grass_nodes.py
|-- native_model_meshes.py
|-- native_static_io.py
|-- native_skinned_io.py
|-- native_animation_io.py
|-- native_texture_io.py
|-- native_blender_data.py
|-- scene_io.py
`-- core/
    |-- errors.py
    |-- bundle.py
    |-- mesh_format.py
    |-- archive_source.py
    |-- iso9660.py
    |-- killzone_dat.py
    |-- core_format.py
    |-- native_core_sections.py
    |-- native_core_files.py
    |-- native_asset_catalog.py
    |-- native_character.py
    |-- native_level.py
    |-- native_placement.py
    |-- native_posed_model.py
    |-- native_zones.py
    |-- native_grass.py
    |-- native_mesh_settings.py
    |-- native_layer_stack.py
    |-- native_static_geometry.py
    |-- native_static_mesh.py
    |-- native_static_model.py
    |-- native_level_material.py
    |-- native_texture.py
    |-- native_weapon_set.py
    |-- native_skeleton.py
    |-- native_skinned_geometry.py
    |-- native_skinned_model.py
    |-- native_animation.py
    |-- native_animation_resource.py
    `-- native_decal.py

tools/
tests/
docs/
|-- usage.md
|-- companion-tools.md
|-- bundle-format.md
|-- architecture.md
|-- technical-reference.md
|-- map_prop_instancing_research.md
|-- material_shader_research.md
`-- images/
```

## 17. Architectural decisions

| Decision | Reason |
|---|---|
| Read directly from ISO or DAT directories | Avoids mandatory extraction and keeps one validated source abstraction. |
| Keep `core/` free of `bpy` | Enables fast deterministic tests and reuse by CLI tools. |
| Cache discovery in add-on preferences | Scanning is source-wide, while selections are used across Blender files. |
| Identify objects by directory key plus token | Tokens are not always unique within a Core. |
| Expand Multi and select LOD child zero | Matches the current bounded default-LOD policy. |
| Place only what an object of the level places | Every model without an instance turned out to belong to an object with a place. |
| Import what the level does not show at first into collections that are turned off | Keeps destroyed objects, captured flags, and unused models available without hiding the normal ones. |
| Store the light of an object as custom properties, and look it up in the material | The game computes light by object, not by pixel. This needs no Blender lights and shows the same in every shading mode that draws materials. |
| Import without fog, and set it for a viewpoint on demand | The fog of the game depends on the camera. |
| Pose animated level objects without an Armature | A level has dozens of them, and the model can still be imported with its bones. |
| Draw grass as instances on points | The largest field has 17,138 clumps. |
| Correct static normals by 15, and add the game's own error only to its light | The exporter centered the 5-bit parts on 15. The game reads them around 15.5 and does not make them one unit long, which matters only where its light is copied. |
| Pack decoded images | Blender pixel buffers otherwise may not survive reopening. |
| Use one rigid weight per skinned target | Matches the verified selector semantics. |
| Require full Skeleton coverage for automatic batch clips | Avoids silently binding unrelated animation banks. |
| Cache lightweight clip metadata, not decoded tracks | Enables instant checklist updates without making preference changes parse animation payloads. |
| Default to bulk FCurve writing with legacy fallback | Reduces Python/Blender key insertion overhead while retaining the established writer for compatibility. |
| Expose animation residual tolerance | Blender channels cannot represent arbitrary affine pose matrices. |
| Label material output as exact, bounded, or diagnostic | Prevents preview convenience from becoming a format claim. |
| Keep native export unavailable | No unchanged native serializer, edited encoder, archive repacker, or game-side acceptance proof exists. |

## 18. Evidence-gated next steps

Work is prioritized by evidence gates rather than calendar phases.

### 18.1 Discovery and workflow

- add search and filtering for large model and animation-clip lists.

### 18.2 Materials

- add reflections, whose coordinates the game generates from the camera;
- play the frames of animated textures, and move layers that scroll;
- validate material output against bounded runtime captures.

### 18.3 Level systems

- read portals and the visibility between zones;
- add wind to grass;
- decode collision-resource geometry and add gameplay-object inspection only
  after their layouts and semantics are independently bounded;
- preserve higher-LOD data without selecting it by default.

### 18.4 Skinned models and animations

- read the expressions of faces as shape keys;
- strengthen inverse-bind/rest-pose evidence;
- improve per-clip compatibility explanations and shared-bank discovery;
- expand real-corpus acceptance tests for affine residual policies.

### 18.5 Native writing

Native export remains blocked until all of the following are independently
demonstrated:

1. byte-identical parse/serialize of unchanged native objects;
2. complete preservation of unknown fields, padding, and object directories;
3. safe encoding of edited geometry, textures, Skeletons, and animations;
4. Core and CoreStream relocation and alignment;
5. DAT catalog and container repacking;
6. game-side or recomp-side acceptance tests;
7. failure recovery that cannot corrupt source data.

Until then, native source data remains authoritative and immutable.

## 19. References

- [Project overview](../README.md)
- [Usage guide](./usage.md)
- [Technical reference](./technical-reference.md)
- [Companion tools](./companion-tools.md)
- [Killzone Asset Bundle format](./bundle-format.md)
- [Map prop instancing research](./map_prop_instancing_research.md)
- [Material and shader research](./material_shader_research.md)
- [Blender extension manifest](../io_scene_killzone/blender_manifest.toml)
- [Pure-Python tests](../tests/)
- [Companion tools](../tools/)
