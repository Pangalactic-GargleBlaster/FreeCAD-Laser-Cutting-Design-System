# Manufacturing tools

These scripts are part of the Design System. They accept a saved FreeCAD model,
part metadata, and a project configuration; they contain no Bed assembly names.
Run FreeCAD scripts with FreeCADCmd and the packing scripts with Python.

## Inputs

`export_laser_profiles.py` reads the model named by `LASER_MODEL_FILE` and the
JSON file named by `LASER_CONFIG_JSON`. Set `LASER_OUTPUT_DIR` for its output and,
optionally, `LASER_PARAMETERS_JSON` for model parameters. The configuration
contains:

- `model_parameter_object`: FreeCAD object name holding dimensions.
- `model_parameter_fields`: output names mapped to FreeCAD property names; it
  must include `ply_mm`.
- `mate_suffix_pairs`: suffix pairs identifying laminated neighbors. The face
  exposed away from each mate becomes the cutting face.
- `unpaired_suffix_normals`: suffixes mapped to explicit face normals, such as
  `"DrawerBottomBody": "+Z"`.
- `expected_body_count`: optional count check.

The exporter checks that each body is valid, has the configured thickness, has
a planar through-cut section, and has a defined cutting face. It writes one
millimetre DXF per body plus JSON and CSV manifests. Records include the face
normal, 2D orientation, thickness, bounds, and mate. No kerf is applied.

`export_body_metadata.py` creates body metadata JSON containing each body's
`name` and XYZ `bbox` (as three `[min, max]` pairs). Set `LASER_MODEL_FILE` and
`LASER_BODY_METADATA_JSON` to run it. The project configuration
contains:

- `sheet_width_mm`, `sheet_height_mm`, `part_gap_mm`.
- `nested_groups`: frame body names mapped to the bodies placed in their open
  areas. Every nested body must have the same view axes as its frame and a
  positive clearance on every side.
- `adjacent_stacks`: an optional mapping of assembly names to parts scheduled
  onto at most two adjacent sheets in the initial layout.
- `packing_groups`: a partition of every independent body into groups whose
  sheet span should be minimized.
- `interlocked_pairs`: optional `[first, second]` body pairs packed as one
  rectangle. The profile exporter turns the second profile 180 degrees in its
  plane and slides it against the first until the two are `part_gap_mm` apart,
  picking the offset with the smallest combined rectangle (for example two
  triangular supports, hypotenuse to hypotenuse). The fit is stored on the
  manifest records; the packers place the rectangle as one item and expand it
  into both bodies, each with its own profile, DXF and part ID. List only the
  first body in `packing_groups`; the second goes wherever the first goes.
  Interlocked bodies cannot also be laminated or nested. See
  `interlocked_pairs.py`.
- `hard_groups`: group names used to form adjacent-sheet blocks in the first
  sheet-order search. Later proximity searches can change their span; inspect
  the final layout's group metrics.

The packer uses buffered rectangular bounds for independent parts. It schedules
single parts, adjacent-sheet stacks, and laminated pairs, then positions nested
parts inside their frames. `group_search.py` reorders sheets, relocates parts,
and tries to eliminate sheets with a deterministic large-neighborhood search.
Its objective first minimizes the largest group span, then balances sheet count
and total span. The saved layout includes placements, group membership, sheet
size, clearances, and metrics. Configure groups explicitly; the algorithms do
not infer assembly meaning from body names.

`export_laser_sheets.py` reads `LASER_MODEL_FILE`, `LASER_MANIFEST_JSON`,
`LASER_LAYOUT_JSON`, and `LASER_SHEETS_DIR`. It regenerates oriented section
profiles from the model, checks them against the manifest and sheet bounds, and
writes one cut DXF per sheet, a single `map.svg` with all sheets stacked vertically
and labeled by sheet number, and a CSV part index. The map retains the part IDs
used in the CSV. Re-exporting removes obsolete `sheet-XX-map.svg` files.

`dxf_engraving.py` can add closed red engraving polylines to the resulting
ASCII DXFs. `vector_filigree.py` and `trace_filigree.py` provide SVG/vector
helpers. Projects decide which artwork to place and where; Bed's code in
`Bed/tools/add_red_engravings.py` is one example.

## Command sequence

Set the environment variables above, then run:

```text
FreeCADCmd tools/manufacturing/export_laser_profiles.py
FreeCADCmd tools/manufacturing/export_body_metadata.py
python tools/manufacturing/pack_nested_frames.py manifest.json metadata.json project-config.json baseline.json
python tools/manufacturing/group_search.py manifest.json metadata.json project-config.json baseline.json layout.json
FreeCADCmd tools/manufacturing/export_laser_sheets.py
```

The project supplies its own metadata export and publication script. See
`Bed/tools/build_manufacturing.py` for a complete, validated example.


## Estimate laser cutting time

`estimate_laser_time.py` measures the cut paths in the combined `map.svg` and
runs with standard Python, without FreeCAD or additional packages. Pass the
manufacturing folder, its `sheets/` folder, or the SVG itself:

```text
python3 tools/manufacturing/estimate_laser_time.py /path/to/manufacturing --speed 10
python3 tools/manufacturing/estimate_laser_time.py /path/to/map.svg --speed 600 --speed-unit mm/min --per-sheet
python3 tools/manufacturing/estimate_laser_time.py /path/to/manufacturing --speed 10 --passes 2 --pierce-seconds 0.1 --sheet-overhead-seconds 120 --json
```

`--speed` is required and defaults to units of mm/s. `--speed-unit mm/min`
changes the units for both cutting and engraving speeds. The report includes
cut length, cut contours, cutting time, optional allowances, and total time;
`--per-sheet` prints the sheet breakdown and `--json` emits the full report.
Passes multiply cut length and the per-contour piercing allowance. The sheet
allowance is applied once per sheet. Travel between contours is not counted as
cutting.

Red engraving paths are measured separately and excluded from time unless
`--engrave-speed` is provided. `--engrave-passes` defaults to one. This estimates
vector tracing only: filled/raster engraving needs scan spacing, scan direction,
and machine behavior, which the preview map does not specify.

These are constant-speed estimates using the sampled preview paths (currently
exported with 0.2 mm deflection). Acceleration, corner slowdown, rapid travel,
and other machine delays are excluded; use measured piercing and sheet
allowances for known fixed overheads. Sheet borders, labels, and preview fills
are excluded. SVG physical units and nested transforms are respected. The
script accepts the exporter's M/L/Z paths plus H/V and relative forms; it rejects
unsupported curve commands rather than silently underestimating modified SVGs.

Run its tests with:

```text
python3 -m unittest discover -s tests -p test_estimate_laser_time.py
```
