# Cans Estimator

A Blender/Python toolkit for inspecting scanned cylindrical products, estimating an axial profile, building a clean rotational target, baking scan appearance onto UVs, and producing consistent product renders.

## Project status

- Blender 5.3 sample inspection run completed against the supplied textured Coca-Cola can OBJ.
- Seven multi-angle renders of the original scan are generated in `output/inspection-renders/`.
- Contact sheet: `output/inspection-renders/contact_sheet.jpg`.
- Original 2048x2048 base-colour texture is retained.
- The rotational target now transfers source UVs by nearest-surface projection for textured OBJ inputs. The Coca-Cola sample passed a visual check; irregular geometry still causes local stretching.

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


## Texture projection implementation

For textured OBJ inputs, the cylindrical target uses direct nearest-surface UV projection instead of selected-to-active baking:

1. Build a BVH over the source scan triangles in the aligned coordinate frame.
2. Find the nearest source triangle for each target vertex.
3. Compute barycentric coordinates at the nearest surface point.
4. Interpolate the source triangle's loop UVs, unwrapping per-triangle horizontal UV seams.
5. Assign projected UVs to the target and reuse the original base-colour image.

The run reports UV coverage, maximum projection distance and mean projection distance. This avoids bake-ray misses for the sample. The 2026-11-28 Coca-Cola sample run reported 100% vertex coverage, 0.825 mm mean distance and 5.51 mm maximum distance. The projected texture was visually inspected in front and perspective renders and preserves the label far better than the previous bake. Some local distortion remains because the target is rotationally symmetric while the scan contains dents and surface irregularities. The PLY/vertex-colour path still uses emission baking and requires its own validation.

## Inspection render fixes (2026-11-28)

- Re-rendered all seven views and regenerated `output/inspection-renders/contact_sheet.jpg`.
- Corrected camera framing so the complete can remains inside each view.
- The imported OBJ is Y-up via its object transform; bottom-cap classification now runs after transforming the geometry into the normalized Z-up frame. This prevents incorrectly classifying sidewall triangles as cap faces.
- Replaced the untextured/dark bottom end-cap appearance with a neutral aluminum inspection material. This is a visualization fallback only; it does not alter the source OBJ or the texture-projection pipeline.

## Estimated model end caps (2026-11-28)

The rotational target now includes flat, closed top and bottom aluminum end caps. Both use the same neutral gray material (Flat_Aluminum_EndCaps, RGB 0.34/0.36/0.39) and are excluded from source-label UV projection. The cap material indices are assigned after material slots are created to avoid Blender resetting them when the texture material is attached.

Latest validated estimate:
- output/estimated-final/scanned_can.blend
- output/estimated-final/scanned_can.glb
- output/estimated-final/estimated_contact_sheet.jpg
- 192 bottom-cap triangles + 192 top-cap triangles (384 end-cap faces)
- 100% sidewall UV projection coverage

## Scan-sized can-end model (2026-11-28)

The final estimated model uses the imported scan's measured dimensions rather than a generic 330 ml can preset:
- Source scan bounding dimensions: 60.400 x 59.776 x 134.577 mm (X x Y x Z in the imported Blender coordinate frame).
- Measured top lid diameter from the upper end band: 51.637 mm (197 scan vertices).
- Measured bottom base diameter from the lower end band: 51.989 mm (9 scan vertices; lower confidence because the scan has sparse samples at the base).

The rotational body retains the scan-derived axial profile. The top end is a formed aluminum lid with rolled seam, countersink bead, scored tear panel, raised pull tab and rivet. The bottom is a recessed base with a rolled chime and inner foot ring. Top and bottom details are generated inside the source scan's measured height envelope.

The label texture is projected only onto the sidewall. The upper shoulder and lower chime bands are assigned bare aluminum instead of projecting the red label onto the ends. The top/bottom cap closeups are rendered separately for inspection.

## Current final run

All older experiment folders under output/ have been removed. The only retained run is:
- output/final/scanned_can.blend
- output/final/scanned_can.glb
- output/final/scanned_can_source_texture.png
- output/final/measurements.json
- output/final/estimated_contact_sheet.jpg
- output/final/renders/ with seven overall views plus top/bottom cap closeups

Convenience contact-sheet path: output/estimated_contact_sheet.jpg.
