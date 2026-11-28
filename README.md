# Cans Estimator

A Blender/Python toolkit for inspecting scanned cylindrical products, estimating an axial profile, building a clean rotational target, baking scan appearance onto UVs, and producing consistent product renders.

## Project status

- Blender 5.3 sample inspection run completed against the supplied textured Coca-Cola can OBJ.
- Seven multi-angle renders of the original scan are generated in `output/inspection-renders/`.
- Contact sheet: `output/inspection-renders/contact_sheet.jpg`.
- Original 2048x2048 base-colour texture is retained.
- The rotational target and texture-bake pipeline is experimental; its output needs visual QA before production use.

## Input formats

### Textured OBJ (included sample)

The supplied scan is `assets/input/3DModel.obj`, with its MTL and images in `assets/input/3DModel/`: base colour, ambient occlusion and tangent-space normal. Blender's OBJ importer warns that the AO and normal-map MTL extensions are unsupported; the base-colour image is available and used for unlit inspection rendering.

### PLY with vertex colours

The estimator checks POINT-domain `BYTE_COLOR`/`FLOAT_COLOR` attributes and uses the first colour layer for emission baking. Confirm the attribute name/domain in Blender if your scanner uses another convention.

## Requirements

- Blender 4.2+ (tested with Blender 5.3.0)
- Blender's bundled Python and Cycles
- No external Python packages required by the Blender scripts

## Render the original scan

```bash
blender -b --python scripts/render_scan.py -- \
  --input assets/input/3DModel.obj \
  --output output/inspection-renders \
  --axis auto --size 1000
```

Writes front, back, left, right, top, bottom and perspective views. The source mesh and UV data are retained; a temporary unlit material is used for stable inspection rendering.

## Run the cylindrical target estimator

```bash
blender -b --python scripts/run_pipeline.py -- \
  --input assets/input/3DModel.obj \
  --output output/estimate \
  --name scanned_can \
  --axis auto \
  --texture-size 2048
```

Outputs: `.blend`, `.glb`, base-colour PNG, `measurements.json`, and seven views under `renders/`.

Supported axes: `auto`, `x`, `y`, `z`. Auto selects the longest world-space bounding-box axis. Inspect the report and rendered images before using the profile.

## Sample measurements

The provided OBJ has approximately a 134.6 mm long axis and 60.4 x 59.8 mm transverse bounds. The central sidewall radius is estimated at about 28.6 mm (approximately 57.3 mm diameter). The scan has visible dents and irregularities; a rotational target cannot reproduce those deviations and is a simplified proxy.

## Limitations

- Longest-bounds-axis selection can fail with attached objects, severe cropping or non-cylindrical shapes; override with `--axis`.
- The profile estimator uses height slices and median radii, then clips extreme samples. It is not a full mesh reconstruction.
- Emission baking needs visual QA for ray misses, UV seams and coverage holes. The sample bake is not certified production-ready.
- The simple target concentrates on the sidewall; rims, tabs, dents and other non-axisymmetric details are not reconstructed.
- AO and normal maps are present in the source package but are not automatically wired by Blender's OBJ importer.
- Source scan files are never overwritten.

## Layout

```text
assets/input/   Sample textured OBJ/MTL and maps
scripts/        Original-scan renderer and cylindrical estimator
output/         Generated local renders, meshes and reports (git-ignored)
```


## Latest local validation (2026-11-28)

Executed the original-scan renderer and estimator with Blender 5.3.0 against the included OBJ.

- Original scan: seven views completed successfully in `output/final-review/`.
- Estimator: completed successfully in `output/final-review-improved/estimate/`.
- Exported `scanned_can.blend`, `scanned_can.glb`, a 2048x2048 baked image, measurements JSON and seven target renders.
- The target preview now uses an emission material so lighting does not wash out the baked base colour.
- Python syntax validation passed for all scripts.

### Review finding — do not treat the rotational target as final

The original scan views preserve the source label well. The generated rotational target still has large black/missing label regions in its baked texture. The scan is dented and non-axisymmetric, and the current selected-to-active bake does not transfer enough of the source texture reliably. This is a known quality limitation, not a successful texture reconstruction. Use the original scan for visual/reference work until a UV-transfer or nearest-surface projection stage is implemented and validated. The measured dimensions/profile are useful estimates, but require comparison against a known physical measurement before metrology use.

Latest output folders are intentionally git-ignored; only scripts, docs and sample input assets are versioned.
