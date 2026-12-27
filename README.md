# Killzone Asset Tools for Blender

Killzone Asset Tools is a Blender extension and companion toolkit for
inspecting and importing Killzone assets. It targets **Blender 5.2 or later** and
uses strict, bounded parsers so that measured behavior stays separate from
unverified assumptions.

Native game formats are currently **read-only**. The project can import proven
data paths and preserve source metadata, but it does not encode edited Blender
content back into native Killzone resources.

For format layouts, corpus counts, decoding equations, runtime evidence, and
known unknowns, see the
[technical reference](./docs/technical-reference.md).

## Highlights

- **Levels look like the game (next version)** — all texture layers of a
  material are combined with the game's own blend equations, together with its
  baked light, light areas, vertex colors, and blend weights. A button shows
  the fog and the sky of any viewpoint.
- **Everything that a level places (next version)** — pickups, destructible
  and animated objects, control points, flags, sensors, lights, the sky, and
  grass are at their places. Nothing piles up at the world origin any more.
- **Characters with heads, and the main menu (next version)** — characters
  are listed by name and come with their head. The four menu characters and
  137 menu pictures can be imported, and the loading screens have their right
  colors.
- **Weapon models (0.16.0)** — the scan now lists the weapons in
  `allweapons.default.core` by name, in 1st-person and world versions. Weapon
  meshes attached to a single bone follow that bone's animation.
- **Images survive re-importing (0.16.0)** — importing an asset again no
  longer drops textures that no material node samples when the `.blend` is
  saved.
- **Asset browser improvements (0.15.0)** — scan progress is visible in
  Blender, skipped candidates can be inspected, cache lookups avoid repeatedly
  copying large JSON strings, and the sidebar now has collapsible map, model,
  texture, and material-preview panels.
- **Exact native colors and texture import (0.15.0)** — Native V4-8 values use
  lossless float color attributes, directory scans reuse open container
  streams, and cached standalone textures can be imported directly as packed
  Blender images.
- **Faster imports (0.14.0)** — only textures referenced by the selected
  materials are decoded, once per token; mip validation no longer unswizzles
  discarded mips; the complementary-alpha bank is built only when a layer
  can sample it; swizzle and palette decoding use cached lookup tables;
  meshes are written with bulk `foreach_set`; and images pack pre-encoded
  lossless PNGs. Re-importing an asset reuses its packed images.
- **More faithful material previews (0.14.0)** — V4-8 and LAYERBUMPDOT3
  products are evaluated in display-gamma space with GS saturation, mixed
  repeat/clamp wrapping no longer draws tile seams, alpha-tested cutouts use
  dithered transparency, and the scene can switch to the Standard view
  transform so AgX does not tone-map unlit colors. Optional artist modes add
  LAYERBUMPDOT3 lightmap layers over WRITE bases and a texture fallback for
  unresolved materials.
- **UV and texturing improvements** — import static and skinned UVs in
  Blender's V-up convention, preserve authored repeat-tile offsets and dual
  UV layers, and apply verified axis-aligned material scale/offset transforms
  used by texture atlases.
- **Map prop instancing** — every placement of a `StaticMeshInstance`,
  `CollisionMeshInstance`, or other placed object becomes a distinct Blender
  object with its serialized transform, while repeated props safely share
  immutable mesh datablocks.
- **All texture formats in use** — `INDEX_4`, `INDEX_8`, `ALPHA_4`,
  `ALPHA_8`, `RGBA_8888`, `RGB_888`, and `GLOW_8`.
- Cache importable native assets from an authorized ISO or DAT directory.
- Import naturally ordered maps with optional packed textures.
- Import standalone static props and skinned models with Skeletons.
- Bake compatible model-local or explicitly selected shared animations.
- Preserve unchanged interchange meshes and attached original blobs
  byte-for-byte.
- Inspect authorized Killzone disc images and native container catalogs
  without modifying them.
- Import standalone skinned characters with source-order Skeletons, rigid
  vertex assignments, materials, and decoded textures.
- Decode variant-5 animation banks and bake clips as persistent Blender 5.2
  slotted Actions.
- Represent unresolved material layers, transforms, and runtime-only systems
  explicitly instead of inventing conversions.
- Validate parsers with pure-Python tests and an actual headless Blender smoke
  test.

## Screenshots

### Levels from a player's viewpoint

Imported levels seen from where a player stands. Each picture is an EEVEE
render of the level after **Import Map** and the fog and sky of that place
(**Fog and Sky From Here**), with a camera and no added lights or retouching.

![Jungle camp with palms, tents, and a low sun in Hunting the Traitor - Area 3](docs/images/HuntingTheTraitor_PlayerView.jpg)

*`7. Hunting the Traitor - Area 3`*

| `1. Helghast Assault - Trenches` | `3. New Allies - Station` | `10. Onwards and Upwards - Mountain Pass` |
|---|---|---|
| <img src="docs/images/Trenches_PlayerView.jpg" alt="Trench with dead trees and ruins under an orange sky"> | <img src="docs/images/Station_PlayerView.jpg" alt="Monorail station with stairs, tracks, and a platform"> | <img src="docs/images/MountainPass_PlayerView.jpg" alt="Snowy base with a landing pad and a gun emplacement in fog"> |

### KZ Tools workflow

The sidebar provides cached selectors for maps, static or skinned models, and
standalone textures. Once a map is imported, it also has buttons for the
level's fog and sky.

<p align="center">
  <img
    src="docs/images/Addon_UI.png"
    alt="Killzone Asset Tools sidebar with Material Preview, Import Map, Import Model with its animation clips, and Import Texture panels"
    width="377"
  >
</p>

### Imported map

`1. Helghast Assault - HQ Grounds` from above, without fog, with every object
that the level places and all texture layers of its materials combined:

![Imported Helghast Assault HQ Grounds map](docs/images/HelghastAssaultHQ_ImportedMap.png)

### Models and animations

| Imported hovertank | Player 3rd Luger animation |
|---|---|
| <img src="docs/images/Hovertank_Import.png" alt="Imported Killzone hovertank model"> | <img src="docs/images/Luger_Animations.png" alt="Player 3rd Luger model using an imported animation Action"> |

## Support at a glance

| Area | Status |
|---|---|
| Killzone Asset Bundle import/export | Implemented; UI temporarily hidden |
| Static meshes, normals, UVs, colors, and material slots | Supported, including dual UVs, repeat offsets, and host-corrected V orientation |
| ISO/container discovery and catalog reporting | Read-only |
| Native background, menu, and embedded textures | All encodings in use, including glow; read-only |
| Native static level geometry | Experimental default-LOD graph, with every model where an object of the level puts it |
| Pickups, destructible, animated, and other placed objects | Imported at their places, in the state in which the level starts; other states are in a hidden collection |
| Grass | Imported as instances, without wind |
| Lights, light areas, fog areas, and sky | Imported; the light is part of the materials |
| Native skinned characters and Skeletons | Experimental standalone import, including heads |
| Native weapon models | Experimental standalone import, including static meshes linked to a bone |
| Native animation Actions | Experimental variant-5 import |
| Native materials | All layers combined as in the game, except reflections and moving textures |
| Runtime decals | Policies preserved; projected geometry not reconstructed |
| Collision-backed visual props | Authored placements imported with shared mesh data; collision geometry is metadata only |
| Expressions of faces | Not imported; the face has its plain mesh |
| Gameplay behavior, AI, paths, and effects | Not imported |
| Edited native resource export | Not supported |

The project-owned `.kzm` interchange format is not a native Killzone format.
Its coordinate convention is right-handed, Z-up, -Y-forward, in meters.

## Requirements

- Blender **5.2 or later** (tested with 5.2.2 and 5.3.0)
- Python for the standalone inspection tools
- An authorized Killzone disc image or extracted native containers for native
  asset workflows

No game data is included in this repository. Disc images, DAT containers,
generated packages, and probe output are excluded by
[`.gitignore`](./.gitignore).

## Install in Blender

The current add-on version is **0.16.0**. What the highlights call the next
version is in this repository, but not released yet.

Build the extension package from the repository root:

```powershell
New-Item -ItemType Directory -Force '.\dist' | Out-Null
& 'D:\Blender Foundation\Blender 5.2\blender.exe' `
  --command extension build `
  --source-dir '.\io_scene_killzone' `
  --output-dir '.\dist'
```

In Blender, open **Edit > Preferences > Extensions**, choose
**Install from Disk**, and select the generated ZIP. Operators are available
in the 3D View sidebar under **KZ Tools**.

## Usage

See the [usage guide](./docs/usage.md) for asset setup, map and model imports,
material preview options, animation selection, and troubleshooting. The
command-line scripts are covered in [companion tools](./docs/companion-tools.md).

## Important boundaries

- Native parsers and importers are read-only.
- Materials combine their layers with the game's equations, but leave out
  reflections, the bloom of the finished picture, and layers that move or
  change while the game runs. Each material lists what is missing.
- Generated coordinate routes and other runtime state remain explicitly
  unresolved.
- Level imports show the first level of detail at any distance, and each
  object as it is when the level starts. Collision geometry, paths, AI,
  effects, visibility between zones, and gameplay behavior are not imported.
- Animation import preserves clip identity, binding diagnostics, timing, and
  decomposition residuals. Blender channel approximations are rejected unless
  the caller explicitly permits a measured tolerance.
- Native export remains blocked until unchanged serialization, edited-data
  encoding, archive repacking, and game-side acceptance are independently
  demonstrated.

## Repository layout

```text
io_scene_killzone/       Blender extension and core parsers
tools/                   Standalone inspection and import utilities
tests/                   Pure-Python and Blender smoke tests
docs/technical-reference.md
                         Format evidence and implementation contracts
docs/usage.md            Blender workflows
docs/companion-tools.md  Command-line script options and output
docs/bundle-format.md    Project-owned bundle and .kzm mesh format
docs/architecture.md     Implemented architecture and evidence-gated roadmap
```

## Validate

Run the pure-Python format and safety tests:

```powershell
python -m unittest discover -s tests -p 'test_*.py'
```

Run the Blender import/edit/export smoke test:

```powershell
& 'D:\Blender Foundation\Blender 5.2\blender.exe' `
  --background --factory-startup `
  --python '.\tests\blender_smoke.py'
```

The smoke fixture is generated procedurally and contains no game data.
The same smoke test runs without a Blender install through the `bpy` wheel:

```bash
python -m pip install bpy==5.2.0
python tests/blender_smoke.py
```

GitHub Actions runs lint, the unit tests, and this smoke test on every push
and pull request (`.github/workflows/tests.yml`).

## Documentation

- [Usage guide](./docs/usage.md) - asset setup, Blender import workflows,
  material preview options, and troubleshooting
- [Companion tools](./docs/companion-tools.md) - command-line script options,
  output, and exit codes
- [Killzone Asset Bundle format](./docs/bundle-format.md) - folder layout,
  manifest, `.kzm` meshes, and export limits
- [Technical reference](./docs/technical-reference.md) - native formats,
  evidence, equations, diagnostics, and unresolved boundaries
- [Architecture](./docs/architecture.md) - implemented module boundaries,
  data flows, decisions, and evidence-gated next steps
- [Map prop instancing research](./docs/map_prop_instancing_research.md) -
  occurrence identity, transform handling, mesh sharing, and retail fixtures
- [Material and shader research](./docs/material_shader_research.md) -
  texture formats, UV routing, GS state, bounded previews, and open questions

## License

The extension is distributed under `GPL-3.0-or-later`.
