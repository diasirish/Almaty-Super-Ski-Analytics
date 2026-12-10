# QGIS Layer Pack — Operating Area, Potential Pistes & Snowmakers

Ready-to-open GIS handover layers for Kok Zhailau / Almaty SuperSki (`EPSG:32643` / `EPSG:4326`).

## Files

| File | Description |
|---|---|
| `operating_area.geojson` | Hand-digitised **1,776 ha** operating boundary (24 vertices, `1,775–3,291 m`, not official). Edit and re-run `./run_all.sh` to recompute every downstream table, piste, and snowmaker count. |
| `05_potential_pistes.geojson` | **18 terrain-routed potential ski pistes** (`61.7 km`, `227 ha`) classified as Green (`10.2%`), Blue (`50.2%`), Red (`24.8%`), and Black (`14.8%`), with grade, elevation, solar exposure, and Sentinel-2 snow attributes. |
| `06_snowmaker_placements.geojson` | **1,145 snowmaker positions** (`339` tower fan guns + `806` fixed snow lances) placed along the `44.5 km` (`72%`) lower and mid-mountain equipped network. |
| `02_masterplan_control_points.geojson` | Seven named landmarks from the Kazakh Tourism Development general plan resolved in OpenStreetMap. |
| `03_reference_extents.geojson` | `70 km²` compute window around the polygon (1 km horizon/hillshade buffer). |
| `04_osm_lifts_and_pistes.geojson` | Existing lifts, pistes, and stations in the wider area (OpenStreetMap, ODbL). |
| `dem_30m.tif`, `slope_deg.tif`, `hillshade.tif` | 30 m Copernicus DEM GLO-30 terrain layers (`292 × 267`, `EPSG:32643`). |
| `00_same_view_as_the_plan.png` | 3D DEM render from the general plan's perspective looking south from Almaty. |
| `load_in_qgis.py` | One-paste QGIS Python Console loader for all rasters, vectors, and Esri satellite imagery. |
