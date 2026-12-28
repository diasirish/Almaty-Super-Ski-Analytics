"""December and March sun at each potential lift station, plus sun-hour GeoTIFFs.

    KZ_AREA=superski python src/pipeline_station_sun.py

Stations come from `qgis/07_potential_lifts.geojson`. They are approximate
positions, so each value is the median over a 5 x 5 cell window (150 m) and the
table carries the spread inside that window next to it.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import INTERIM, OUT_TAB, ROOT
from dem import write_geotiff
from grids import DEM_GRID as G
from pistes import HUBS

HALF = 2                                   # cells each side of the station
OUT_TIF = ROOT / "outputs" / "superski" / "geotiff"


def stations() -> pd.DataFrame:
    lifts = json.loads((ROOT / "qgis" / "07_potential_lifts.geojson").read_text())
    rows: dict[str, dict] = {}
    for f in lifts["features"]:
        p, line = f["properties"], f["geometry"]["coordinates"]
        for end, xy in (("bottom", line[0]), ("top", line[-1])):
            hub = p[f"{end}_hub"]
            r = rows.setdefault(hub, {"station": HUBS[hub].name.split(" (")[0],
                                      "elev_m": p[f"{end}_elev_m"],
                                      "lon": round(xy[0], 5), "lat": round(xy[1], 5),
                                      "lifts": 0})
            r["lifts"] += 1
    return pd.DataFrame(rows.values()).sort_values("elev_m").reset_index(drop=True)


def main() -> None:
    hours = {m: np.load(INTERIM / "sunhours" / f"sun_2027_{n}.npz")["hours"]
             for m, n in (("dec", "12"), ("mar", "03"))}
    svf = np.load(INTERIM / "terrain.npz")["svf"]
    for m, a in hours.items():
        write_geotiff(OUT_TIF / f"sun_hours_{m}.tif", a.astype("float32"), G, nodata=-9999,
                      description=f"hours of direct sun, {m} 2027, clear sky, terrain-shaded")

    st = stations()
    x, y = Transformer.from_crs("EPSG:4326", G.crs, always_xy=True).transform(
        st.lon.to_numpy(), st.lat.to_numpy())
    col = ((x - G.xmin) / G.res).astype(int)
    row = ((G.ymax - y) / G.res).astype(int)
    win = lambda a, r, c: a[r - HALF:r + HALF + 1, c - HALF:c + HALF + 1]
    for m, days in (("dec", 31), ("mar", 31)):
        w = [win(hours[m], r, c) for r, c in zip(row, col)]
        st[f"{m}_sun_h_per_day"] = [round(float(np.nanmedian(v)) / days, 1) for v in w]
        st[f"{m}_min_h_per_day"] = [round(float(np.nanmin(v)) / days, 1) for v in w]
        st[f"{m}_max_h_per_day"] = [round(float(np.nanmax(v)) / days, 1) for v in w]
    st["sky_view_factor"] = [round(float(np.nanmedian(win(svf, r, c))), 2)
                             for r, c in zip(row, col)]
    st.to_csv(OUT_TAB / "station_sun_exposure.csv", index=False)
    print(st.to_string(index=False))


if __name__ == "__main__":
    main()
