# QGIS Layer Pack — Closed-Loop Lifts, Pistes & Snowmakers

Ready-to-open GIS handover and interactive editing layers for Kok Zhailau / Almaty SuperSki (`EPSG:32643` / `EPSG:4326`).

## Files

| File | Description |
|---|---|
| `operating_area.geojson` | Approximate **1,634 ha** operating boundary (28 vertices, `1,785–3,418 m`, digitised from satellite imagery and public online masterplan renders; not official). |
| `07_potential_lifts.geojson` | **14 closed-loop ski lift corridors** (`29.6 km`) connecting 16 interior station platforms matching the four pods of General Plan Sheet 3 (including the `3,418 m` South Kumbel pod). |
| `05_potential_pistes.geojson` | **22 closed-loop potential ski pistes** (`66.1 km`, `243 ha`): Green (`9.9%`), Blue (`51.0%`), Red (`22.1%`), Black (`17.0%`). Every piste connects a Lift Top to a Lift Bottom with zero boundary dead-ends and passes DIN 32912 grade verification. |
| `06_snowmaker_placements.geojson` | **287** individual **tower fan-gun** (`45`) and **fixed snow-lance** (`242`) placements strictly inside the `<2,400 m` EO problem-snow zone (`25.2 km` / `38%`, vs `557` in the blanket `70%` plan). |
| `02_masterplan_control_points.geojson` | Seven named landmarks from the Kazakh Tourism Development general plan resolved in OpenStreetMap. |
| `03_reference_extents.geojson` | `70 km²` compute window around the polygon (1 km horizon/hillshade buffer). |
| `04_osm_lifts_and_pistes.geojson` | Existing lifts, pistes, and stations in the wider area (OpenStreetMap, ODbL). |
| `dem_30m.tif`, `slope_deg.tif`, `hillshade.tif` | 30 m Copernicus DEM GLO-30 terrain layers (`292 × 267`, `EPSG:32643`). |
| `load_in_qgis.py` | One-paste QGIS Python Console loader styling `slope_deg` and `05_potential_pistes` by Green / Blue / Red / Black ski classes. |

## Editing or Drawing Pistes Manually in QGIS

1. Open QGIS → `Plugins` → `Python Console` → paste `load_in_qgis.py` → Enter.
2. Turn on the `slope classes` raster layer to see Green (`≤8.5°`), Blue (`8.5–19.3°`), Red (`19.3–31°`), and Black (`>31°`) terrain.
3. With `>>> EDIT PISTES: 05_potential_pistes <<<` selected, click **Toggle Editing** (pencil icon):
   - Delete unwanted pistes, move vertices with the **Vertex Tool**, or click **Add Line Feature** to draw a new piste (set its `difficulty` attribute to `green`, `blue`, `red`, or `black`).
4. Click **Save Layer Edits**, then recompute all 3D grades, DIN 32912 compliance, Sentinel-2 snow metrics, snowmakers, and the PDF deck from your drawn lines:

```bash
python src/pipeline_pistes.py --from-geojson
python src/pipeline_snowmaking.py
python src/build_pitch_deck.py
```
