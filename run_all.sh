#!/usr/bin/env bash
# End-to-end reproduction of the Kok Zhailau (Almaty SuperSki) EO, Piste & Snowmaking study.
# Pass `--fast` to skip cached terrain/sun/S2 steps and rebuild only boundary, pistes,
# snowmakers, notebooks, and the 5-slide executive PDF (~25 seconds).
set -euo pipefail
cd "$(dirname "$0")"

if [[ -d .venv ]]; then source .venv/bin/activate; fi
export MPLCONFIGDIR="${TMPDIR:-/tmp}/mplconfig"
mkdir -p "$MPLCONFIGDIR"
export KZ_AREA=superski

FAST=0
if [[ "${1:-}" == "--fast" ]]; then FAST=1; fi

if [[ "$FAST" -eq 0 ]]; then
  echo "== 1/6  Terrain, 72-azimuth horizon, clear-sky insolation & sun-hours =="
  (cd src && python pipeline_terrain.py)
  (cd src && python pipeline_sun.py 2027)
  if [[ -d "../kok-zhailau-scene-cache/658320_4770420_1040x970_20m" ]]; then
    python src/slice_window_cache.py
  fi
  (cd src && python build_qgis_pack.py)
fi

echo "== 2/6  Operating area, EO validation & regional resort benchmark =="
python src/pipeline_operating_area.py
python src/pipeline_eo_benchmark.py
python src/pipeline_snow_sufficiency.py

echo "== 3/6  Terrain-routed 66.1 km closed-loop ski lift & piste network =="
python src/pipeline_pistes.py
python src/pipeline_station_sun.py

echo "== 4/6  EO-targeted snowmaker sizing (287 vs 557 positions) & CAPEX/OPEX economics =="
python src/pipeline_snowmaking.py

echo "== 5/6  Executing the 3 focused Jupyter notebooks =="
for nb in 01_eo_snow_and_exposure \
          02_regional_terrain_and_pistes \
          03_snowmaking_fleet_and_economics; do
  echo "   -> notebooks/${nb}.ipynb"
  jupyter nbconvert --to notebook --execute --inplace \
    --ExecutePreprocessor.timeout=1800 "notebooks/${nb}.ipynb"
done

echo "== 6/6  Building unified 5-slide executive pitch PDF =="
python src/build_pitch_deck.py

echo ""
echo "Done."
echo "  Pitch PDF : almaty-superski-eo-snowmaking-brief.pdf"
echo "  QGIS pack : qgis/ (operating_area, 07_potential_lifts, 05_potential_pistes, 06_snowmaker_placements)"
echo "  Figures   : $(ls outputs/superski/png/*.png | wc -l | tr -d ' ') PNGs in outputs/superski/png/"
echo "  Tables    : $(ls outputs/superski/tables/*.csv | wc -l | tr -d ' ') CSVs in outputs/superski/tables/"
echo "  GeoTIFFs  : $(ls outputs/superski/geotiff/*.tif | wc -l | tr -d ' ') rasters in outputs/superski/geotiff/"
