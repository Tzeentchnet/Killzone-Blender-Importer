# Companion tools

[Back to the project overview](../README.md) |
[Technical reference](./technical-reference.md)

The scripts in [`tools/`](../tools/) inspect Killzone data and make
reproducible imports from the command line. Run them from the repository root.
None of them modifies the game files.

| Tool | Runs in | Use it to |
|---|---|---|
| [`kz_asset_probe.py`](../tools/kz_asset_probe.py) | Python | List, hash, or extract the five DAT containers |
| [`kz_catalog.py`](../tools/kz_catalog.py) | Python | Validate `FILES.DAT` and list the files inside it |
| [`kz_core_scan.py`](../tools/kz_core_scan.py) | Python | Validate every Core header |
| [`kz_static_mesh_scan.py`](../tools/kz_static_mesh_scan.py) | Python | Validate the seven Cores that begin with a static mesh |
| [`kz_decal_probe.py`](../tools/kz_decal_probe.py) | Python | Report the shared decal settings |
| [`kz_level_preview.py`](../tools/kz_level_preview.py) | Blender | Import and render one map, with diagnostics |
| [`kz_skinned_preview.py`](../tools/kz_skinned_preview.py) | Blender | Import and check one rigged model, optionally with animation |

The first argument is always the source: an authorized Killzone ISO, or a
directory containing `FILES.DAT` and `FILES01-04.DAT`.

Reports, renders, and `.blend` files can contain game data. Keep them out of
version control; `probe-output/` is already ignored.

## Python tools

These need only a standard Python installation. The project is tested with
Python 3.13.

```powershell
python .\tools\kz_catalog.py 'D:\private\Killzone.iso' `
  --output '.\probe-output\catalog-summary.json'
```

Each one writes a JSON report to `--output`, or to the terminal if you leave
that option out.

| Tool | Additional options |
|---|---|
| `kz_asset_probe.py` | `--hash` adds SHA-256 digests. `--extract-to DIR` copies the containers. `--allow-missing` accepts a source with fewer than five containers. |
| `kz_catalog.py` | `--full` lists every file and directory |
| `kz_core_scan.py` | `--full` lists every Core |
| `kz_static_mesh_scan.py` | None |
| `kz_decal_probe.py` | None |

They exit with `0` on success and `1` on an error. `kz_asset_probe.py` exits
with `2` if containers are missing, unless you pass `--allow-missing`; it still
writes the report.

## Blender tools

Run these through Blender. Options for the tool go after `--`:

```powershell
& 'D:\Blender Foundation\Blender 5.2\blender.exe' `
  --background --factory-startup --python-exit-code 1 `
  --python '.\tools\kz_level_preview.py' -- `
  <tool arguments>
```

Include `--python-exit-code 1`, before `--python`, in automated runs. Without
it, Blender exits with `0` even when the tool fails.

### `kz_level_preview.py`

Arguments: `source level_path`, where `level_path` is the catalog path of a map
Core, such as `localcache.ps2/lumps/level.10.mountainpass.core`.

| Option | Required | Output |
|---|:---:|---|
| `--blend FILE` | Yes | Imported scene |
| `--png FILE` | Yes | Main render |
| `--overview-png FILE` | Yes | Render of the whole map |
| `--report FILE` | Yes | JSON import report |
| `--material-png FILE` | | Render with the material previews connected |
| `--texture-log FILE` | | JSON log of every selected texture |

The renders show the whole map without its sky. Fog and the collections that an
import turns off are not in them.

The report has the totals of the import: models and triangles, placed objects by
role, grass, lights, areas, and models without a place. Version 7 of the report
renamed the entries for "direct" world geometry, which no level has.

In the texture log, `paths` says whether a texture is on something that is
visible after an import (`visible`), or only on models that are hidden
(`hidden-model`). Each texture has a `resolution_status`:

| Status | Meaning |
|---|---|
| `resolved-packed-image` | Decoded and packed. This does not mean that the complete material is exact. |
| `unresolved-glow-palette` | `GLOW_8`, and the source does not have `effects/glow/glow-palette.act`, which holds its colors |
| `invalid-empty-placeholder` | The game stores no image for this texture |
| `decoded-but-blender-image-missing` | Decoded, but no Blender image was found |
| `unresolved-no-rgba-image` | No color image could be decoded |

It also gives each use of a texture a `render_status`:

| Status | Meaning |
|---|---|
| `composed-with-native-equations` | Part of the combined layers of the material |
| `not-composed-...` | Left out of the combined layers, with the reason in the name |
| `bounded-alphaadd-preview` | Single-layer `ALPHAADD` preview |
| `diagnostic-write-preview` | Layer-0 `WRITE` preview |
| `diagnostic-maskedwrite-alphaadd-cutout-preview` | Either layer of the foliage cutout preview |
| `diagnostic-color-preview` | One decoded color layer, with or without Native V4-8, shown for diagnosis. `preview_mode` tells them apart. |
| `unknown-preview-mode` | The log does not recognize the preview |
| `inspection-only-final-shader-unconnected` | Kept in the node tree but not visible |

The `reasons` list for each use names what remains unresolved.

### `kz_skinned_preview.py`

Arguments: `source model_path`, where `model_path` is the catalog path of a
model Core.

| Option | Required | Purpose |
|---|:---:|---|
| `--blend FILE` | Yes | Imported scene |
| `--report FILE` | Yes | JSON validation report |
| `--png FILE` | | Preview render |
| `--root-token TOKEN` | | Selects a model; needed if the Core contains several |
| `--animation-path PATH` | | Catalog path of the Core that contains the animation |
| `--animation-token TOKEN` | | Clip to bake; can be repeated |
| `--animation-key OFFSET:INDEX` | | Clip to bake, by directory key; can be repeated. Use it when a token is not unique. |
| `--animation-bake-rate FPS` | | Samples per second; the default is the scene frame rate |
| `--animation-residual-tolerance N` | | Largest accepted conversion error; the default is `1e-5`. The add-on default is `0.05`. |
| `--reconstruct-root-trajectory` | | Adds the clip's total travel distance to the root motion |

If the animation Core has one clip, no clip selector is needed. Tokens and
offsets can be decimal or `0x` hexadecimal.

The tool stops with an error if a vertex does not have exactly one bone at full
weight, if triangle counts disagree, or if rotating a test bone does not move
only the expected vertices.

See the technical reference for complete
[model and animation commands](./technical-reference.md#standalone-skinned-model-import)
and a [map command](./technical-reference.md#native-level-evidence).
