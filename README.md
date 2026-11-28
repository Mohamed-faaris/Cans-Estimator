# Cans Estimator

A small Blender/Python pipeline that turns a textured cylindrical scan into one dimensioned can model.

## Output model

The estimator produces exactly one closed cylinder mesh:
- A cylindrical outer shell with the scan texture baked into cylindrical UV coordinates.
- A flat aluminum top face.
- A flat aluminum bottom face.
- No pull tab, scoring, decorative rings, shoulders or extra geometry.

Where the scan texture has transparent or unpainted neutral-gray texels, the shell texture is filled with the dominant painted colour measured from the source sidewall UVs. The end faces use a flat aluminum colour.

## Source sample

Input: `assets/input/3DModel.obj` and its MTL/texture assets.

The source scan is aligned to Z and its dimensions are measured from the mesh bounds:
- X extent: 60.400 mm
- Y extent: 59.776 mm
- Height: 134.577 mm
- Model diameter: 60.088 mm (mean of measured X and Y extents)
- Model height: 134.577 mm

This is a simple cylindrical approximation. The diameter is the mean of the scan's transverse bounding extents; the original scan is not perfectly circular.

## Texture workflow

1. Read the original scan's base-colour image and UV map.
2. Derive cylindrical UV coordinates from each scanned vertex's angle and height.
3. Bake the original texture through the source UV map into the cylindrical UV map.
4. Estimate the dominant sidewall paint colour from sampled sidewall UV triangles.
5. Fill transparent/unpainted neutral texels with the dominant shell colour.
6. Apply a separate flat aluminum material to the cylinder's top and bottom faces.

This bake avoids per-vertex nearest-triangle UV projection and its visible stitch lines.

## Run

Requires Blender 4.2+ (tested with Blender 5.3.0).

```bash
cd ~/Projects/econsystems/cans-estimator
blender -b --python scripts/run_pipeline.py -- \
  --input assets/input/3DModel.obj \
  --output output/final \
  --name coca_cola_can \
  --axis auto \
  --segments 256 \
  --texture-size 2048
python3 scripts/make_contact_sheet.py output/final/renders \
  --output output/final/contact_sheet.jpg
```

## Final artifacts

- `output/final/coca_cola_can.blend`
- `output/final/coca_cola_can.glb`
- `output/final/coca_cola_can_texture.png`
- `output/final/measurements.json`
- `output/final/contact_sheet.jpg`
- Seven render views in `output/final/renders/`
- Convenience contact sheet: `output/estimated_contact_sheet.jpg`

Previous experiment output folders are removed when creating a new final run. The source scan under `assets/input/` is never modified.


## Source top-lid texture (2026-11-28)

The final cylinder uses the real source scan texture on the top lid. The source top is extracted from upward-facing scan triangles, then rasterized pixel-by-pixel into a planar cap texture using the original image and UVs. This avoids mapping red sidewall atlas islands onto the lid.

The cap dimensions come from the upper scan geometry:
- Body diameter: 60.088 mm
- Overall height: 134.577 mm
- Top lid diameter: 51.573 mm

The top lid projection covered 83.8% of its circular texture area in the final sample run. Only pixels with no valid source-surface hit are filled with flat aluminum. The outer top rim and bottom remain flat aluminum. The result is still one mesh object with separate shell, aluminum and top-lid image materials.

Final top texture: output/final/coca_cola_can_top_lid_texture.png.

## Top-lid texture and overhead views (2026-11-28)

The top lid texture is now created by a direct orthographic render of the original scanned can from above, using the source mesh's original UV image. It is not reconstructed from individual triangles. This preserves the scanned silver lid, pull-tab and rim appearance and avoids the distorted pinwheel pattern from barycentric triangle projection.

The generated contact sheet now includes:
- front, back, left and right
- true top and bottom
- perspective
- four elevated overhead poses: front, front-right, back and left

The top-texture capture uses transparency only for the texture itself. Product renders restore the opaque studio background before rendering, so overhead images do not have a black background.

Final source dimensions remain 60.400 x 59.776 x 134.577 mm; the cylinder diameter is the mean transverse extent (60.088 mm). The top lid diameter is 51.573 mm.

## Scan vs estimated overlay comparisons

The contact sheet now includes six matched camera poses. For each pose it shows:
1. Original scanned mesh render
2. Estimated single-cylinder render
3. A 50/50 image overlay

The same orthographic/perspective camera transform is used for the scan and estimate in each pair. The overlay preserves the real colour/texture blend where the two silhouettes overlap. Areas visible only in the original scan are cyan; areas visible only in the estimate are orange. These colour fringes make profile and alignment differences easy to see.

Comparison poses: front, back, side, perspective, overhead-front and overhead-front-right.

Comparison outputs are under output/final/comparisons/. The primary contact sheet output/final/contact_sheet.jpg and convenience file output/estimated_contact_sheet.jpg show the 18 comparison tiles. The previous multi-angle product-only sheet is retained as output/final/views_contact_sheet.jpg.

Generate comparisons again:

    blender -b --python scripts/render_comparisons.py -- --blend output/final/coca_cola_can.blend --scan assets/input/3DModel.obj --output /tmp/cans-comparison-layers --size 600
    python3 scripts/compose_overlays.py --input /tmp/cans-comparison-layers --output output/final/comparisons
    python3 scripts/make_contact_sheet.py output/final/comparisons --output output/final/contact_sheet.jpg --width 320 --columns 3
