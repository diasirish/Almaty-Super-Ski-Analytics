"""Everything that is reported over the hand-drawn operating boundary.

The boundary moves whenever someone redraws it, so this runs end to end from
`qgis/operating_area.geojson` and rewrites every table and figure that depends
on it. It recomputes nothing that the boundary cannot change: terrain, horizon,
insolation and sunshine hours belong to the compute rectangle and are read from
the cache, which is also why the boundary must sit inside that rectangle.

    KZ_AREA=superski python src/pipeline_operating_area.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import operating_area as oa
import ski_terrain as st
import viz
from config import AREA, INTERIM, MIN_VALID_OBS, OUT_TAB, PROJECT_AREA_HA, S2_RES_M
from grids import DEM_GRID as G, Grid, make_grid

MONTHS = {11: "November", 12: "December", 1: "January",
          2: "February", 3: "March", 4: "April"}
DAYS = {11: 30, 12: 31, 1: 31, 2: 28, 3: 31, 4: 30}
PX_HA = G.res ** 2 / 1e4


def _terrain():
    z = np.load(INTERIM / "terrain.npz")
    return z["dem"], z["slope"], z["svf"]


def _components(mask: np.ndarray):
    """(n pieces, sorted piece areas in ha)."""
    from scipy import ndimage
    lab, k = ndimage.label(mask)
    if k == 0:
        return 0, np.array([0.0])
    return k, np.sort(np.bincount(lab.ravel())[1:] * PX_HA)[::-1]


# --------------------------------------------------------------------------
def terrain_inside(dem, slope, mask) -> pd.DataFrame:
    """What the drawn boundary contains: size, vertical, gradient, contiguity.

    One row, one boundary. Nothing here is reported against a reconstruction of
    the operator's stated 1,022 ha: a machine guess at where a resort might go
    is not an operating area, and the drawn boundary is the unit.
    """
    m = mask & np.isfinite(dem) & np.isfinite(slope)
    d, sl = dem[m], slope[m]
    k, sizes = _components(m)
    gb = m & (slope <= st.GREEN_BLUE_MAX_DEG)
    gk, gsizes = _components(gb)
    row = {
        "boundary": "Drawn boundary",
        "area_ha": round(m.sum() * PX_HA, 1), "pieces": k,
        "elev_min_m": round(float(d.min())), "elev_max_m": round(float(d.max())),
        "vertical_m": round(float(d.max() - d.min())),
        "median_elev_m": round(float(np.median(d))),
        "median_slope_deg": round(float(np.median(sl)), 1),
        "above_31deg_share": round(float(np.mean(sl > 31.0)), 4),
        "green_blue_ha": round(float(gb.sum() * PX_HA), 1),
        "green_blue_share": round(float(np.mean(sl <= st.GREEN_BLUE_MAX_DEG)), 4),
        "green_blue_pieces": gk,
        "green_blue_largest_ha": round(float(gsizes[0]), 1),
        "green_blue_largest_share": round(float(gsizes[0] / gsizes.sum()), 4),
    }
    return pd.DataFrame([row])


def sun(mask, slope) -> pd.DataFrame:
    gb = mask & (slope <= st.GREEN_BLUE_MAX_DEG)
    rows = []
    for mo in (11, 12, 1, 2, 3, 4):
        h = np.load(INTERIM / "sunhours" / f"sun_2027_{mo:02d}.npz")["hours"]
        ins = np.load(INTERIM / "insolation" / f"2027_{mo:02d}.npz")
        med = float(np.median(h[mask]))
        rows.append({
            "month": MONTHS[mo], "days": DAYS[mo],
            "median_sun_h": round(med, 1), "median_h_per_day": round(med / DAYS[mo], 2),
            "p10_sun_h": round(float(np.percentile(h[mask], 10)), 1),
            "p90_sun_h": round(float(np.percentile(h[mask], 90)), 1),
            "median_sun_h_green_blue": round(float(np.median(h[gb])), 1),
            "median_h_per_day_green_blue": round(float(np.median(h[gb])) / DAYS[mo], 2),
            "median_total_kwh_m2": round(float(np.median(ins["total"][mask])), 1),
            "median_shaded_fraction": round(float(np.median(ins["shaded_fraction"][mask])), 3),
        })
    return pd.DataFrame(rows)


def snow(poly, dem, slope) -> tuple[pd.DataFrame, dict]:
    """Monthly snow frequency inside the boundary, with its own coverage audit.

    A monthly snow map is built only from pixels with enough cloud-free looks.
    When few qualify, the survivors are the sunniest and flattest ground, and
    the median then describes that ground rather than the site. The bias
    columns measure exactly that instead of leaving it to a caveat.
    """
    from pipeline_snow import historical_days, load_days
    from snow import snow_frequency

    days, _, failed = load_days(verbose=False)
    hist = historical_days(days)
    S2 = make_grid(S2_RES_M)
    m20 = oa.mask(S2, poly)

    xs, ys = S2.xy_centers()                      # lift 30 m terrain to the 20 m grid
    cc = np.clip(((xs - G.xmin) / G.res).astype(int), 0, G.width - 1)
    rr = np.clip(((G.ymax - ys) / G.res).astype(int), 0, G.height - 1)
    slope20 = slope[np.ix_(rr, cc)]
    dec20 = np.load(INTERIM / "insolation" / "2027_12.npz")["total"][np.ix_(rr, cc)]

    rows, planes = [], {}
    for mo in (11, 12, 1, 2, 3, 4):
        sel = [d for d in hist if int(d["date"][5:7]) == mo]
        r = snow_frequency(sel)
        freq, nval = r["frequency"], r["n_valid"]
        ok = m20 & (nval >= MIN_VALID_OBS)
        planes[mo] = (freq, ok)
        rows.append({
            "month": MONTHS[mo], "dates": len(sel),
            "qualifying_share": round(float(ok.sum() / m20.sum()), 3),
            "median_valid_obs": int(np.median(nval[m20])),
            "median_snow_frequency": round(float(np.nanmedian(freq[ok])), 3) if ok.any() else None,
            "dec_insolation_bias_kwh": round(float(np.median(dec20[ok]) - np.median(dec20[m20])), 1) if ok.any() else None,
            "slope_bias_deg": round(float(np.median(slope20[ok]) - np.median(slope20[m20])), 1) if ok.any() else None,
        })
    return pd.DataFrame(rows), {"planes": planes, "grid": S2, "mask": m20,
                                "n_scenes": len(days), "failed": len(failed)}


def figure(poly, props, dem, slope, mask, snow_ctx) -> Path:
    import matplotlib.patheffects as pe
    import matplotlib.pyplot as plt
    from matplotlib.colors import BoundaryNorm, ListedColormap
    from pyproj import Transformer
    from scipy import ndimage

    rs, cs = np.where(mask)
    pad = 16
    r0, r1 = max(rs.min() - pad, 0), min(rs.max() + pad + 1, G.height)
    c0, c1 = max(cs.min() - pad, 0), min(cs.max() + pad + 1, G.width)
    CG = Grid(G.xmin + c0 * G.res, G.ymax - r1 * G.res,
              G.xmin + c1 * G.res, G.ymax - r0 * G.res, G.res, G.crs)
    cut = lambda a: a[r0:r1, c0:c1]
    dm, sl, mk = cut(dem), cut(slope), cut(mask)

    tr = Transformer.from_crs("EPSG:4326", G.crs, always_xy=True)
    bx, by = tr.transform(*zip(*poly.exterior.coords))
    bx, by = np.array(bx) / 1000, np.array(by) / 1000
    outline = lambda ax: ax.plot(bx, by, color="#ff6a00", lw=2.3, zorder=12,
                                 path_effects=[pe.withStroke(linewidth=3.8, foreground="white")])

    fig, axes = plt.subplots(1, 3, figsize=(17.4, 5.0))

    cls = np.full(sl.shape, np.nan)
    cls[np.isfinite(sl)] = 3
    cls[sl <= 31.0] = 2
    cls[sl <= st.GREEN_BLUE_MAX_DEG] = 1
    cls = np.where(mk, cls, 0)
    viz.map_panel(axes[0], cls, CG, cmap=ListedColormap(["#efefef", "#2b7bba", "#d9483b", "#4f545c"]),
                  norm=BoundaryNorm([-.5, .5, 1.5, 2.5, 3.5], 4), dem=dm, shade=0.42,
                  mark_plateau=False, cbar_label="",
                  title=f"Gradient inside the boundary — {mask.sum() * PX_HA:,.0f} ha",
                  discrete_labels={0: "outside", 1: "green / blue\n≤19.3°",
                                   2: "red\n19.3–31°", 3: "black\n>31°"})
    gb = mk & (sl <= st.GREEN_BLUE_MAX_DEG) & np.isfinite(sl)
    lab, k = ndimage.label(gb)
    big = lab == (np.bincount(lab.ravel())[1:].argmax() + 1)
    axes[0].contour(big.astype(float), levels=[0.5], colors=["#08306b"], linewidths=1.6,
                    extent=(CG.xmin / 1000, CG.xmax / 1000, CG.ymin / 1000, CG.ymax / 1000),
                    origin="upper", zorder=11)
    axes[0].annotate(f"largest unbroken gentle field: {big.sum() * PX_HA:,.0f} ha\n"
                     f"({100 * big.sum() / gb.sum():.0f} % of all gentle ground here)",
                     (0.03, 0.04), xycoords="axes fraction", fontsize=8, fontweight="bold",
                     color="#08306b", zorder=14,
                     path_effects=[pe.withStroke(linewidth=2.6, foreground="white")])
    outline(axes[0])

    h = cut(np.load(INTERIM / "sunhours" / "sun_2027_12.npz")["hours"])
    hm = np.where(mk, h, np.nan)
    med = float(np.nanmedian(hm))
    viz.map_panel(axes[1], hm, CG, cmap="inferno", vmin=0, vmax=float(np.nanpercentile(hm, 99)),
                  dem=dm, shade=0.42, mark_plateau=False,
                  title=f"December direct sun — median {med:.0f} h ({med / 31:.1f} h/day)",
                  cbar_label="hours of direct sun in December")
    gbh = float(np.nanmedian(np.where(gb, h, np.nan)))
    axes[1].annotate(f"on the gentle ground: {gbh:.0f} h ({gbh / 31:.1f} h/day)",
                     (0.03, 0.04), xycoords="axes fraction", fontsize=8, fontweight="bold",
                     color="#111", zorder=14,
                     path_effects=[pe.withStroke(linewidth=2.6, foreground="white")])
    outline(axes[1])

    S2, m20 = snow_ctx["grid"], snow_ctx["mask"]
    freq, ok = snow_ctx["planes"][3]
    rs2, cs2 = np.where(m20)
    p2 = 24
    a0, a1 = max(rs2.min() - p2, 0), min(rs2.max() + p2 + 1, S2.height)
    b0, b1 = max(cs2.min() - p2, 0), min(cs2.max() + p2 + 1, S2.width)
    S2C = Grid(S2.xmin + b0 * S2.res, S2.ymax - a1 * S2.res,
               S2.xmin + b1 * S2.res, S2.ymax - a0 * S2.res, S2.res, S2.crs)
    xs, ys = S2C.xy_centers()
    cc = np.clip(((xs - G.xmin) / G.res).astype(int), 0, G.width - 1)
    rr = np.clip(((G.ymax - ys) / G.res).astype(int), 0, G.height - 1)
    frm = np.where(m20[a0:a1, b0:b1], np.where(ok, freq, np.nan)[a0:a1, b0:b1], np.nan)
    viz.map_panel(axes[2], frm, S2C, cmap="Blues", vmin=0.5, vmax=1.0,
                  dem=dem[np.ix_(rr, cc)], shade=0.40, mark_plateau=False,
                  title=f"March snow frequency — median {np.nanmedian(frm):.2f}, 4 seasons",
                  cbar_label="share of usable satellite dates with snow")
    outline(axes[2])

    fig.tight_layout()
    return viz.save(fig, "01_operating_area_overview.png", subtitle=(
        oa.provenance(props) + "  Sentinel-2 L2A, NDSI>0.40 and B08>0.11, at least "
        f"{MIN_VALID_OBS} valid observations per pixel. Gradient classes: "
        "BC All Season Resort Guidelines, Ch. II."))


def run(verbose: bool = True) -> dict:
    if AREA != "superski":
        raise SystemExit("run with KZ_AREA=superski: the boundary lives in that rectangle")
    poly, props = oa.load()
    dem, slope, svf = _terrain()
    mask = oa.mask(G, poly)
    if not mask.any():
        raise SystemExit("the boundary does not intersect the compute grid")

    shape = oa.summary(poly, G, dem, slope)
    shape["stated_territory_ha"] = PROJECT_AREA_HA
    shape["share_of_stated"] = round(shape["raster_area_ha"] / PROJECT_AREA_HA, 3)
    shape["provenance"] = oa.provenance(props)
    pd.DataFrame([shape]).to_csv(OUT_TAB / "operating_area_summary.csv", index=False)

    cmp_df = terrain_inside(dem, slope, mask)
    cmp_df.to_csv(OUT_TAB / "operating_area_terrain.csv", index=False)

    sun_df = sun(mask, slope)
    sun_df.to_csv(OUT_TAB / "operating_area_sun_by_month.csv", index=False)

    snow_df, ctx = snow(poly, dem, slope)
    snow_df.to_csv(OUT_TAB / "operating_area_snow_by_month.csv", index=False)

    png = figure(poly, props, dem, slope, mask, ctx)

    if verbose:
        print(f"boundary       {shape['raster_area_ha']:,.0f} ha, {shape['n_vertices']} vertices, "
              f"{shape['elev_min_m']:.0f}-{shape['elev_max_m']:.0f} m "
              f"({shape['share_of_stated'] * 100:.0f} % of the stated {PROJECT_AREA_HA:,.0f} ha)")
        print(f"sky view       median {np.median(svf[mask]):.3f}")
        print("\n" + cmp_df.to_string(index=False))
        print("\n" + sun_df.to_string(index=False))
        print("\n" + snow_df.to_string(index=False))
        print(f"\nfigure -> {png}")
        print(f"tables -> {OUT_TAB}")
    return {"summary": shape, "terrain": cmp_df, "sun": sun_df, "snow": snow_df, "png": png}


if __name__ == "__main__":
    run()
