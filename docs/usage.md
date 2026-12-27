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
- you upgrade from version 0.16.0 or earlier. The asset cache now uses schema 4,
  which adds the main menu and the names of characters and pictures.

Maps and models that an older version imported do not change. Import them again
to get the new materials and objects.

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

The import includes everything that the level places, as it is when the level
starts. Repeated props are separate objects that share one mesh, so editing one
mesh changes all of its copies. Collision geometry, characters that the level's
scripts create, effects, and gameplay behavior are not imported.

### What is in the collections

| Collection | Contents |
|---|---|
| **Sky** | What the game draws behind the scenery |
| **Props** | **Static Instances** and **Collision Mesh Instances** are the scenery. Pickups, destructible and physics objects, flags, control points, sensors, animated and toggle objects, and grass each have a collection of their own. |
| **Other States** (off) | Models that replace another one later, such as a destroyed crate or a captured flag, and grass that the game does not draw |
| **Models Without A Place** (off) | Models in the file that no object of the level uses, and the model that each grass object repeats |
| **Lights And Areas** (off) | The level's lights, and the areas in which light and fog apply |

To show a collection that is off, tick its checkbox in the Outliner.

Animated objects are in the pose that the game gives them at the start of the
level: the last one of a clip that plays once, or the first one of a clip that
repeats. They have no armature here. Import the model on its own to get its
bones and clips.

Grass is one object for each field, with a point for every tuft. A geometry
nodes modifier puts the model on the points. All of it is shown, without wind.
The game hides grass that is far away; its distances are custom properties of
the object.

### Light

The level's lights do not light anything in Blender, and lights that you add do
not change the imported materials. Each object stores the light that the game
gives it at its place, in the custom properties `killzone_zone_light_pos_x` to
`killzone_zone_light_neg_z`, one color for each side. It keeps that light when
you move it. Edit the properties to change it.

### Fog and sky

Fog in the game depends on where the camera is, so a map is imported without
any, and the sky is placed around the whole map. After an import, **Import Map**
shows two more buttons:

- **Fog and Sky From Here** uses the fog of the place where the viewport's
  viewpoint is, and moves the sky there. If the viewport shows the scene's
  camera, that is the camera's place. It also raises **Clip End** of the view
  if the sky would be cut off.
- **No Fog** removes the fog and puts the sky back.

If the sky is missing after an import, raise **Clip End** in the **View** tab
of the viewport's sidebar.

## Import a model

Select a model in **Import Model** and choose **Import Model**. The panel shows
which kind is selected:

- **Rigged skinned mesh** imports the mesh, its Skeleton, and the vertex groups.
- **Static definition preview** imports one prop at the origin. Use
  **Import Map** to get a prop at its positions in a map.

### Characters

Characters have the names that the game gives them, such as **Helghast 3rd
Soldier Variant 3**. Where the game keeps the head in a model of its own, it is
imported with the body and uses the same Skeleton. Its parts are called
**Head**.

Some characters have another head for cutscenes, listed as **Head For
Expressions**. It is imported without expressions.

The characters and pistols of the main menu are listed too. Their names begin
with **Menuscript Frontend**.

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

For example, `entity.player.3rd.luger.core` contains 174 compatible clips. 162 of
them are imported, and the other 12 are above the **Animation Tolerance**. On the
validation machine, this took about 18.5 seconds with the optimized writer,
compared with an estimated 46 seconds with the legacy writer.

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

**Import Texture** is closed by default. It imports a loading screen or one of
the menu's pictures as a packed Image and shows it in any open Image Editor.
Map and model textures are imported with their map or model.

## Material preview options

Imported materials show what the game draws, with the light already in them,
so they look the same whatever lights the scene has. The **Material Preview**
panel applies to both map and model imports:

| Option | Default | Effect |
|---|---|---|
| **Use Standard View Transform** | On | Switches the scene to the Standard view transform after import and resets its look, exposure, and gamma. Blender's default AgX transform would compress and desaturate the colors. |
| **Compose Material Layers** | On | Combines all texture layers with the game's own blend equations, including baked light, blend weights, and vertex colors. Turn it off to show a single layer of each material. |
| **Artist Fallback Textures** | Off | Shows the first decoded color layer on materials that would otherwise show a plain diagnostic color. This is not what the game shows. |

Set the options before importing; they do not change existing materials.

These things look different from the game:

- Reflections are left out. A surface that only reflects, such as the shine over
  an eye, is clear.
- The game adds bloom to the finished picture, so glowing surfaces look brighter
  there.
- Textures that move or play frames stand still. The length of each frame and
  the speed are custom properties of the image node.
- The game draws nothing beyond a certain distance. The import still shows it, in
  the color of the fog if that is on.
- Light that is added over other surfaces, as in most skies, is close to the
  game's but not exact. Blender adds colors in a different way.
- Blender draws transparent surfaces in the order of their objects, so some can
  appear in front of others that should cover them.

The name of a material ends with what the surface is made of, if the game says
so, as in **level.4.mall Material 0x060DDC44 Concrete**. The custom properties
`killzone_surface` and `killzone_surface_name` have the same.

All texture formats found in the game are decoded. UVs are converted to
Blender's V-up convention, and repeating offsets and the second UV layer are
kept.

## Troubleshooting

### The map or model has no textures

Use **Material Preview** or **Rendered** viewport shading. For a map, also check
that **Import Map Textures** was on.

### A material has a plain orange or blue color

The add-on cannot show what covers that material, such as a reflection. The color
comes from the object. This is rare with **Compose Material Layers** on. Import
again with **Artist Fallback Textures** on to show a decoded texture where one is
available.

### A material looks wrong

Select the material and look at `killzone_preview_mode` in its custom
properties:

| Value | What is shown |
|---|---|
| `composed-layers` | All layers that the add-on supports, combined as in the game |
| *(missing)* | No preview; plain diagnostic color |
| `layer0-write` | First layer only |
| `single-layer-index4-alphaadd-v4-8`, `single-layer-index8-alphaadd-v4-8` | Transparent texture tinted by vertex color |
| `two-layer-maskedwrite-alphaadd-cutout` | Foliage with a hard cutout; soft edges are omitted |
| `diagnostic-color-layerN`, `diagnostic-v4-8-color-layerN` | One decoded layer, with or without vertex color |
| `artist-fallback-layerN` | **Artist Fallback Textures** result |

All except the first and the last appear only with **Compose Material Layers**
off.

These properties give more detail:

- `killzone_shader_profile` is `composed-native-layers`, or
  `composed-native-layers-incomplete` if a layer had to be left out. The other
  values are `bounded-native-preview`, `artist-approximation`,
  `artist-fallback`, and `unresolved`.
- `killzone_preview_skipped_layers_json` lists the layers that were left out,
  with the reason for each.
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
