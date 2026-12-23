# Usage guide

[Back to the project overview](../README.md)

This guide covers importing maps, models, animations, and textures with the
Blender extension, and what to check when a material looks wrong.

- [Set up the asset list](#set-up-the-asset-list)
- [Import a map](#import-a-map)
- [Import a model](#import-a-model)
- [Import animations](#import-animations)
- [Import a texture](#import-a-texture)
- [Material preview options](#material-preview-options)
- [Troubleshooting](#troubleshooting)
- [Asset bundles](#asset-bundles)
- [Companion tools](#companion-tools)

## Set up the asset list

1. Open **Edit > Preferences > Add-ons** and expand **Killzone Asset Tools**.
2. Choose an authorized Killzone ISO, or a directory containing `FILES.DAT` and
   `FILES01-04.DAT`.
3. Select **Scan / Rescan Importable Assets**. The mouse cursor shows the
   progress.
4. Open **3D View > Sidebar > KZ Tools**. The **Material Preview**,
   **Import Map**, **Import Model**, and **Import Texture** panels appear when
   the scan is available.

You need to scan only once. The list is saved in the add-on preferences and
used for every Blender file. If preferences auto-save is off, use
**Save Preferences** to keep the list after closing Blender.

Scan again when:

- you change the ISO or DAT directory;
- you upgrade from version 0.15.0 or earlier. The asset cache now uses schema 3,
  which adds weapon models and their names.

If the scan skipped any files, **Show Skipped Candidates** in the add-on
preferences lists each one and the reason. The popup shows the first 25; the
full list is printed to the system console.

## Import a map

Select a map in **Import Map** and choose **Import Map**. Campaign maps are
listed by chapter, followed by the multiplayer maps.

**Import Map Textures** is on by default. Turn it off to import geometry only,
without decoding textures or materials.

To see textures, switch the viewport to **Material Preview** or **Rendered**.
**Solid** shading does not show them.

The import includes the world geometry and every static or collision-backed
prop at its original position. Repeated props are separate objects that share
one mesh, so editing one mesh changes all of its copies.

Animated props appear as empties that hold metadata only. Collision geometry,
characters, lights, effects, and gameplay objects are not imported.

## Import a model

Select a model in **Import Model** and choose **Import Model**. The panel shows
which kind is selected:

- **Rigged skinned mesh** imports the mesh, its Skeleton, and the vertex groups.
- **Static definition preview** imports one prop at the origin. Use
  **Import Map** to get a prop at its positions in a map.

### Weapons

Weapons are in `allweapons.default.core` and have names such as
**Weapon M82 World** and **Weapon M82 1st Person**. Entries with
**Mesh** after the weapon name are the same weapon as a static model without a Skeleton. Other static parts in
this file have no stored weapon name and are listed by object token.

This file also contains more than 1,500 animation clips, and all of them are
selected by default. Before importing a weapon, press **None**, then select only
the clips you need.

## Import animations

Animation options appear when a skinned model is selected.

1. Leave **Import Animations** on. Turn it off to import only the model.
2. To add clips from a shared animation bank, choose **Search N Banks...** and
   search by `.core` filename or name. Third-person characters without clips of
   their own show a hint to try `allweapons.default.core`.
3. Select clips in the list. All clips start selected; use **None** and select
   only what you need for a faster import.
4. Choose **Import Model**.

Clips are sampled at the scene's frame rate and start at the scene's first
frame, so set both before importing. Each clip becomes a separate Action with a
fake user. Select an Action in the Action Editor to play it.

A clip is imported only if it covers every bone in the model's Skeleton. The
add-on reports how many clips it skipped.

For example, `entity.player.3rd.luger.core` contains 174 compatible clips. On
the validation machine, importing all of them took about 18.5 seconds with the
optimized writer, compared with an estimated 46 seconds with the legacy writer.

### Animation preferences

These settings are in the add-on preferences:

| Setting | Default | Effect |
|---|---|---|
| **Action Writer** | **Optimized Bulk FCurves** | Writes curves in bulk and stores constant channels as one key. **Legacy Keyframe Insert** is the slower original writer. |
| **Retry with Legacy Writer on Failure** | On | Uses the legacy writer for a clip if the optimized writer fails |
| **Animation Tolerance** | `0.05` | Largest accepted error when a pose is converted to location, rotation, and scale. Clips above it are not imported. |

### Action names

Most Actions are named after their source file and clip token. A file with one
clip gets a readable name, such as `Collapsing_tank`, when its Skeleton and root
track names agree. The names used and where they came from are stored in the
`killzone_action_name_requested`, `killzone_action_name`,
`killzone_action_name_source`, and `killzone_legacy_action_name` custom
properties.

## Import a texture

**Import Texture** is closed by default. It imports one of the game's standalone
menu or loading images as a packed Image and shows it in any open Image Editor.
Map and model textures are imported with their map or model.

## Material preview options

Imported materials are unlit previews, not the game's final shading. The
**Material Preview** panel applies to both map and model imports:

| Option | Default | Effect |
|---|---|---|
| **Use Standard View Transform** | On | Switches the scene to the Standard view transform after import and resets its look, exposure, and gamma. Blender's default AgX transform would compress and desaturate the colors. |
| **Artist Lightmap Layers** | Off | Adds a `LAYERBUMPDOT3` shading layer, usually baked shading on UV1, over supported `WRITE` base textures |
| **Artist Fallback Textures** | Off | Shows the first decoded color layer on materials that would otherwise show a plain diagnostic color |

The two artist options are approximations that have not been confirmed against
the game's output. Set the options before importing; they do not change existing
materials.

All texture formats found in the game are decoded except `GLOW_8`, whose palette
is created while the game runs. UVs are converted to Blender's V-up convention,
and repeating offsets and the second UV layer are kept.

## Troubleshooting

### The map or model has no textures

Use **Material Preview** or **Rendered** viewport shading. For a map, also check
that **Import Map Textures** was on.

### A material has a plain orange or blue color

The add-on has no supported preview for that material. In a map, the color comes
from the object: orange for world geometry and blue for props. Import again with
**Artist Fallback Textures** on to show a decoded texture where one is
available.

### A material looks wrong

Select the material and look at `killzone_preview_mode` in its custom
properties:

| Value | What is shown |
|---|---|
| *(missing)* | No preview; plain diagnostic color |
| `layer0-write` | First layer only |
| `single-layer-index4-alphaadd-v4-8`, `single-layer-index8-alphaadd-v4-8` | Transparent texture tinted by vertex color |
| `two-layer-alphaadd-layerbumpdot3` | Texture with its shading layer |
| `two-layer-maskedwrite-alphaadd-cutout` | Foliage with a hard cutout; soft edges are omitted |
| `diagnostic-color-layerN`, `diagnostic-v4-8-color-layerN` | One decoded layer, with or without vertex color |
| `layer0-write-plus-layerbumpdot3` | **Artist Lightmap Layers** result |
| `artist-fallback-layerN` | **Artist Fallback Textures** result |

These properties give more detail:

- `killzone_shader_profile` is `bounded-native-preview`,
  `artist-approximation`, `artist-fallback`, or `unresolved`.
- `killzone_shader_status` describes the preview in words.
- `killzone_shader_unimplemented_state_json` lists the native features that are
  missing.
- `killzone_core_local_token` identifies the material within its Core file.
- `killzone_preview_v4_8_modulation` and `killzone_preview_modulation_space`
  record vertex-color handling when it applies.

A texture alone may not show the final color. For example, the texture used by
Material `0x0055A49C` in `level.1.hqgrounds` is plain white; its dark
gray-brown color comes from vertex colors.

### An import failed

The add-on removes everything the failed import had created. The error message
says what went wrong. For unexpected errors, the system console has the full
details.

### A map imports slowly

Try turning off **Import Map Textures**. The map's root collection records the
time spent in each phase, in seconds, in `killzone_import_timings_json`.

## Asset bundles

The add-on can also import and export project-owned asset bundles, but the
buttons are hidden while that workflow is refined. See
[Killzone Asset Bundle format](./bundle-format.md) for the file format and the
Python functions.

Edited content cannot be exported to native Killzone files.

## Companion tools

Command-line tools can inspect the game files, validate the parsers, and make
reproducible imports. See [Companion tools](./companion-tools.md) for their
options and output.
