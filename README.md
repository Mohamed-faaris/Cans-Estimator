# Cans Estimator

Blender/Python pipeline for converting a textured cylindrical scan into a dimensioned rotational can model.

## Estimated geometry

The estimator builds one closed rotational mesh from the source scan's measured radial profile. It does not force the scan into one constant-radius cylinder.

- 76 axial profile rings, sampled from side-facing scan triangles.
- Robust per-height radius estimates (60th percentile), median filtering and light smoothing.
- Measured top-lid radius and bottom-foot radius from the scanned end surfaces.
- 256 radial segments.
- Original sidewall texture baked into cylindrical UV coordinates.
- Original scanned top-lid texture captured directly from above using its original UV material.
- Flat aluminum on the bottom face and the short top/bottom formed transitions where the sidewall texture is not intended.

The result is one closed mesh object with separate shell, aluminum and lid materials. It remains a rotational approximation: dents, ovality, scan noise and other non-axisymmetric features are intentionally averaged out.

## Current sample measurements

Source scan bounds:
- X: 60.400 mm
- Y: 59.776 mm
- Height: 134.577 mm

Estimated profile:
- Nominal body diameter (median central-body radius): 57.271 mm
- Maximum filtered profile diameter: 58.840 mm
- Bottom foot diameter: 52.350 mm
- Top lid diameter: 51.573 mm
- Profile rings: 76
- Source sidewall samples used: 66,003
- Bottom cap surface samples used: 570

See `output/final/measurements.json` for every profile station and its measured radius/diameter.

## Run

Tested with Blender 5.3.0.

```bash
cd ~/Projects/econsystems/cans-estimator
blender -b --python scripts/run_pipeline.py -- \
  --input assets/input/3DModel.obj \
  --output output/final \
  --name coca_cola_can \
  --axis auto \
  --segments 256 \
  --profile-rows 76 \
  --texture-size 2048
python3 scripts/make_contact_sheet.py output/final/renders \
  --output output/final/views_contact_sheet.jpg --width 420 --columns 4
```

## Scan vs estimate comparison

Six matched views are rendered from the original scan and estimated can using identical cameras:
- Front, back, side, perspective, overhead-front and overhead-front-right.
- Each pose has original scan, estimate and a 50/50 overlay.
- Cyan regions indicate scan-only silhouette; orange regions indicate estimate-only silhouette.

Comparison images are in `output/final/comparisons/`. The main `contact_sheet.jpg` shows the comparison set; `views_contact_sheet.jpg` contains the eleven estimated-model views.

Regenerate comparisons:

```bash
blender -b --python scripts/render_comparisons.py -- \
  --blend output/final/coca_cola_can.blend \
  --scan assets/input/3DModel.obj \
  --output /tmp/cans-comparison-layers --size 600
python3 scripts/compose_overlays.py \
  --input /tmp/cans-comparison-layers \
  --output output/final/comparisons
python3 scripts/make_contact_sheet.py output/final/comparisons \
  --output output/final/contact_sheet.jpg --width 320 --columns 3
```

## Final artifacts

- `output/final/coca_cola_can.blend`
- `output/final/coca_cola_can.glb`
- `output/final/coca_cola_can_texture.png`
- `output/final/coca_cola_can_top_lid_texture.png`
- `output/final/measurements.json`
- `output/final/contact_sheet.jpg` (scan/estimate comparison)
- `output/final/views_contact_sheet.jpg` (estimated model views)
- `output/final/renders/` (eleven model views)
- `output/final/comparisons/` (six scan/estimate/overlay triplets)
- `output/estimated_contact_sheet.jpg` (convenience copy of comparison sheet)

Previous output runs are replaced when a new final run is accepted. Source scan files under `assets/input/` are not modified.
