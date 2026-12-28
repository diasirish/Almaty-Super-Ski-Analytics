"""Size and place snowmakers strictly on EO-identified snow-deficient segments (<2,400 m)
and benchmark against Kazakh Tourism Development's published 70% (~500-gun) plan.

    KZ_AREA=superski python src/pipeline_snowmaking.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import operating_area as oa
import pistes
import snowmaking as sm
import viz
import weather
from config import AREA, INTERIM, OUT_TAB, ROOT
from grids import DEM_GRID as G, Grid

SEASON_START, SEASON_END = "2022-11-01", "2026-04-30"


def figure_snowmaking(sized_df: pd.DataFrame, scenarios_df: pd.DataFrame,
                      pistes_gj: dict, guns_gj: dict,
                      poly, props, dem: np.ndarray, mask: np.ndarray) -> Path:
    import matplotlib.gridspec as gridspec
    import matplotlib.patheffects as pe
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    from matplotlib.lines import Line2D
    from pyproj import Transformer

    rs, cs = np.where(mask)
    pad = 12
    r0, r1 = max(rs.min() - pad, 0), min(rs.max() + pad + 1, G.height)
    c0, c1 = max(cs.min() - pad, 0), min(cs.max() + pad + 1, G.width)
    CG = Grid(G.xmin + c0 * G.res, G.ymax - r1 * G.res,
              G.xmin + c1 * G.res, G.ymax - r0 * G.res, G.res, G.crs)
    dm = dem[r0:r1, c0:c1]
    mk = mask[r0:r1, c0:c1]
    ext = (CG.xmin / 1000, CG.xmax / 1000, CG.ymin / 1000, CG.ymax / 1000)

    fig = plt.figure(figsize=(16.8, 7.8))
    gs = gridspec.GridSpec(2, 2, width_ratios=[1.35, 1.05], height_ratios=[1.10, 0.90],
                           wspace=0.22, hspace=0.35)
    ax_map = fig.add_subplot(gs[:, 0])
    ax_piste = fig.add_subplot(gs[0, 1])
    ax_econ = fig.add_subplot(gs[1, 1])

    # ---- Panel A: Shaded relief + 2,400 m EO snowline + equipped (<2,400 m) vs natural segments ----
    hs = viz.hillshade(dm, CG.res, azdeg=315, altdeg=42, vert_exag=1.6)
    ax_map.imshow(hs, extent=ext, cmap="gray", vmin=0.08, vmax=1.0, origin="upper", alpha=0.80)

    # Highlight <2,200 m acute thaw (warm rose), 2,200-2,400 m transitional deficit (amber), >2,400 m snow-sure (cool ice blue)
    zone_bg = np.where(~mk, np.nan, np.where(dm < 2200, 1.0, np.where(dm < 2400, 2.0, 3.0)))
    ax_map.imshow(zone_bg, extent=ext,
                  cmap=ListedColormap(["#fde0dd", "#fff7bc", "#deebf7"]),
                  vmin=0.5, vmax=3.5, alpha=0.34, origin="upper")

    # Draw explicit 2,400 m EO snowline contour inside boundary
    cs24 = ax_map.contour(np.where(mk, dm, np.nan), levels=[sm.EO_PROBLEM_SNOWLINE_M],
                          colors=["#b5381a"], linewidths=1.3, linestyles="--",
                          extent=ext, origin="upper", zorder=7)
    ax_map.clabel(cs24, fmt="2,400 m EO snowline", fontsize=7.0, inline=True)

    tr = Transformer.from_crs("EPSG:4326", G.crs, always_xy=True)
    bx, by = tr.transform(*zip(*poly.exterior.coords))
    ax_map.plot(np.array(bx) / 1000, np.array(by) / 1000, color="#ff6a00", lw=2.1,
                zorder=6, path_effects=[pe.withStroke(linewidth=3.4, foreground="white")])

    # Plot each piste split at 2,400 m: solid colored below 2,400 m, grey dashed above 2,400 m
    for feat in pistes_gj["features"]:
        diff = feat["properties"]["difficulty"]
        col = pistes.DIFFICULTY_SPECS[diff]["color"]
        coords = np.asarray(feat["geometry"]["coordinates"])
        px, py = tr.transform(coords[:, 0], coords[:, 1])
        px_arr, py_arr = np.asarray(px), np.asarray(py)
        px_km, py_km = px_arr / 1000.0, py_arr / 1000.0

        # Always draw full run as grey dashed base, then overplot <2,400 m segments in solid color
        ax_map.plot(px_km, py_km, color="#6c757d", lw=1.55, ls="--", zorder=7,
                    path_effects=[pe.withStroke(linewidth=2.6, foreground="white")])

        cc = np.clip(((px_arr - G.xmin) / G.res).astype(int), 0, G.width - 1)
        rr = np.clip(((G.ymax - py_arr) / G.res).astype(int), 0, G.height - 1)
        zz = dem[rr, cc]
        below = zz < sm.EO_PROBLEM_SNOWLINE_M
        if below.any():
            px_eq = np.where(below, px_km, np.nan)
            py_eq = np.where(below, py_km, np.nan)
            ax_map.plot(px_eq, py_eq, color=col, lw=2.5, zorder=9, solid_capstyle="round",
                        path_effects=[pe.withStroke(linewidth=3.8, foreground="white")])

    lifts_gj_path = ROOT / "qgis" / "07_potential_lifts.geojson"
    if lifts_gj_path.exists():
        lgj = json.loads(lifts_gj_path.read_text())
        spts = set()
        for lf in lgj["features"]:
            lc = np.asarray(lf["geometry"]["coordinates"])
            lx, ly = tr.transform(lc[:, 0], lc[:, 1])
            lx_km, ly_km = np.asarray(lx) / 1000.0, np.asarray(ly) / 1000.0
            ax_map.plot(lx_km, ly_km, color="#222222", lw=1.05, ls=(0, (3.5, 2.2)),
                        alpha=0.82, zorder=8)
            spts.add((round(lx_km[0], 3), round(ly_km[0], 3)))
            spts.add((round(lx_km[-1], 3), round(ly_km[-1], 3)))
        if spts:
            sp = np.array(sorted(spts))
            ax_map.scatter(sp[:, 0], sp[:, 1], s=20, marker="s", facecolor="#ffeb3b",
                           edgecolor="#111111", linewidths=0.8, zorder=13)

    fan_xy, lan_xy = [], []
    for gf in guns_gj["features"]:
        lon, lat = gf["geometry"]["coordinates"]
        gx, gy = tr.transform(lon, lat)
        if gf["properties"]["snowmaker_type"] == "fan_gun":
            fan_xy.append((gx / 1000.0, gy / 1000.0))
        else:
            lan_xy.append((gx / 1000.0, gy / 1000.0))

    if lan_xy:
        l_arr = np.asarray(lan_xy)
        ax_map.scatter(l_arr[:, 0], l_arr[:, 1], s=14, c="#0077b6", marker="o",
                       alpha=0.92, linewidths=0.4, edgecolors="white", zorder=11)
    if fan_xy:
        f_arr = np.asarray(fan_xy)
        ax_map.scatter(f_arr[:, 0], f_arr[:, 1], s=34, c="#d90429", marker="^",
                       alpha=0.96, linewidths=0.55, edgecolors="white", zorder=12)

    rec_eo = scenarios_df.iloc[1]   # Scenario B: EO <2,400 m Target
    rec_70 = scenarios_df.iloc[2]   # Scenario C: Published 70% (~500-gun KTD benchmark)
    ax_map.plot(661.15, 4777.52, marker="s", ms=8.5, mfc="#00b4d8", mec="#03045e", mew=1.3, zorder=14)
    ax_map.annotate(f"Buffer Pond (~1,980 m)\n{int(rec_eo.recommended_reservoir_m3):,} m³ "
                    f"(vs {int(rec_70.recommended_reservoir_m3):,} m³ in 70% plan)",
                    (661.15, 4777.52), xytext=(10, -20), textcoords="offset points",
                    fontsize=7.1, fontweight="bold", color="#03045e", zorder=15,
                    path_effects=[pe.withStroke(linewidth=2.6, foreground="white")])

    ax_map.set_title(
        f"EO Problem-Zone Snowmaking (<2,400 m Only): {int(rec_eo.total_snowmakers):,} Snowmakers\n"
        f"({int(rec_eo.fan_guns)} Fan Guns + {int(rec_eo.snow_lances)} Lances across "
        f"{rec_eo.equipped_km:.1f} km / {rec_eo.network_share_pct:.0f}% — vs {int(rec_70.total_snowmakers)} in 70% Plan)",
        fontsize=10.1, fontweight="bold"
    )
    ax_map.set_xlabel("UTM Zone 43N Easting (km)")
    ax_map.set_ylabel("UTM Zone 43N Northing (km)")
    ax_map.set_aspect("equal")

    handles = [
        Line2D([], [], marker="^", color="w", markerfacecolor="#d90429", markersize=7.8,
               label=f"Tower Fan Gun ({int(rec_eo.fan_guns)} units, 135 m spacing + snowcat spread)"),
        Line2D([], [], marker="o", color="w", markerfacecolor="#0077b6", markersize=6.0,
               label=f"Fixed Snow Lance ({int(rec_eo.snow_lances)} units, 78 m spacing)"),
        Line2D([], [], color="#1d70b8", lw=2.5,
               label=f"Equipped problem segments <2,400 m ({rec_eo.equipped_km:.1f} km, {rec_eo.network_share_pct:.0f}%)"),
        Line2D([], [], color="#6c757d", lw=1.7, ls="--",
               label=f"Snow-sure alpine segments ≥2,400 m ({66.14 - rec_eo.equipped_km:.1f} km, 100% Mar snow)"),
        Line2D([], [], color="#b5381a", lw=1.3, ls="--",
               label="2,400 m EO snowline cutoff (pipes stop here)"),
        Line2D([], [], marker="s", color="w", markerfacecolor="#00b4d8",
               markeredgecolor="#03045e", markersize=7.0, label="Mid-bench storage pond (~1,980 m)"),
    ]
    ax_map.legend(handles=handles, loc="lower left", fontsize=7.1, framealpha=0.94)

    # ---- Panel B (top-right): Snowmakers per piste inside <2,400 m EO Problem Zone ----
    eq_df = sized_df[sized_df["equipped_in_eo_plan"]].sort_values(
        "total_snowmakers_equipped", ascending=True)
    y = np.arange(len(eq_df))
    ax_piste.barh(y, eq_df["snow_lances_equipped"], color="#0077b6", height=0.68,
                  label="Fixed Snow Lances (4 kW, 78 m)")
    ax_piste.barh(y, eq_df["fan_guns_equipped"], left=eq_df["snow_lances_equipped"],
                  color="#d90429", height=0.68, label="Tower Fan Guns (22 kW, 135 m)")
    for idx_y, (_, r) in enumerate(eq_df.iterrows()):
        tot_g = int(r["total_snowmakers_equipped"])
        ax_piste.text(tot_g + 0.6, idx_y,
                      f"{tot_g} ({int(r['fan_guns_equipped'])}F+{int(r['snow_lances_equipped'])}L)",
                      va="center", fontsize=7.1, color="#222")
    ax_piste.set_yticks(y)
    ax_piste.set_yticklabels(
        [f"{r.piste_id} ({r.eo_equipped_km:.1f}/{r.length_km:.1f} km <2.4km)"
         for _, r in eq_df.iterrows()],
        fontsize=7.5
    )
    ax_piste.set_xlim(0, float(eq_df["total_snowmakers_equipped"].max()) * 1.32)
    ax_piste.set_xlabel("Snowmakers installed on <2,400 m problem segment")
    ax_piste.set_title("Per-Piste Snowmakers in EO Problem Zone (<2,400 m)",
                       fontsize=9.9, fontweight="bold")
    ax_piste.grid(alpha=0.25, lw=0.5, axis="x")
    ax_piste.legend(fontsize=7.4, loc="lower right", framealpha=0.92)

    # ---- Panel C (bottom-right): EO Targeting vs Published 70% (~500-gun) Masterplan ----
    short_names = [
        f"A: <2,200 m Core\n({scenarios_df.iloc[0].equipped_km:.0f} km, {scenarios_df.iloc[0].network_share_pct:.0f}%)",
        f"B: EO <2,400 m\n({scenarios_df.iloc[1].equipped_km:.0f} km, {scenarios_df.iloc[1].network_share_pct:.0f}%)",
        f"C: KTD 70% Plan\n({scenarios_df.iloc[2].equipped_km:.0f} km, {scenarios_df.iloc[2].network_share_pct:.0f}%)",
        f"D: 100% Full\n({scenarios_df.iloc[3].equipped_km:.0f} km, 100%)",
    ]
    xs = np.arange(len(scenarios_df))
    w = 0.36
    ax_econ2 = ax_econ.twinx()
    ax_econ2.spines["top"].set_visible(False)

    bar_cols = ["#457b9d", "#198754", "#1d3557", "#6c757d"]
    b_guns = ax_econ.bar(xs - w / 2, scenarios_df["total_snowmakers"], width=w,
                         color=bar_cols, label="Snowmakers (units)")
    yerr_lo = scenarios_df["capex_base_musd"] - scenarios_df["capex_low_musd"]
    yerr_hi = scenarios_df["capex_high_musd"] - scenarios_df["capex_base_musd"]
    b_cap = ax_econ2.bar(xs + w / 2, scenarios_df["capex_base_musd"], width=w,
                         color="#e76f51", yerr=[yerr_lo, yerr_hi], capsize=3.0,
                         error_kw=dict(lw=0.9, ecolor="#333"),
                         label="Turnkey CAPEX ($M)")

    for rect, (_, sr) in zip(b_guns, scenarios_df.iterrows()):
        h = rect.get_height()
        ax_econ.text(rect.get_x() + rect.get_width() / 2, h + 12,
                     f"{int(h):,}\nguns",
                     ha="center", va="bottom", fontsize=7.0, fontweight="bold", color="#1d3557")
    for rect, (_, sr) in zip(b_cap, scenarios_df.iterrows()):
        h = rect.get_height()
        ax_econ2.text(rect.get_x() + rect.get_width() / 2, sr.capex_high_musd + 0.8,
                      f"${h:.1f}M",
                      ha="center", va="bottom", fontsize=7.1, fontweight="bold", color="#b5381a")

    ax_econ.set_xticks(xs)
    ax_econ.set_xticklabels(short_names, fontsize=7.6)
    ax_econ.set_ylabel("Installed snowmakers (units)", color="#1d3557")
    ax_econ2.set_ylabel("Turnkey CAPEX (USD Millions)", color="#b5381a")
    ax_econ.set_ylim(0, float(scenarios_df["total_snowmakers"].max()) * 1.34)
    ax_econ2.set_ylim(0, float(scenarios_df["capex_high_musd"].max()) * 1.34)
    ax_econ.set_title("EO Problem-Zone Targeting (B) vs. Published 70% Plan (C)",
                      fontsize=9.9, fontweight="bold")
    ax_econ.grid(alpha=0.22, lw=0.5, axis="y")

    return viz.save(fig, "06_snowmaker_layout_and_economics.png", subtitle=(
        "Commercial resort spacing with snowcat spreading (78 m lance / 135 m fan gun, ~11 units/km — calibrated "
        "to Shymbulak's ~40–45 guns and KTD's announced ~500-gun 70% plan) checked against worst-season 1 Nov–15 Dec "
        "ERA5-Land wet-bulb capacity (35 cm base, 420 kg/m³, 10% loss, 75% duty). EO targeting equips strictly <2,400 m."))


def run(verbose: bool = True) -> dict:
    if AREA != "superski":
        raise SystemExit("run with KZ_AREA=superski")

    pistes_csv = OUT_TAB / "potential_pistes.csv"
    pistes_gj_path = ROOT / "qgis" / "05_potential_pistes.geojson"
    if not pistes_csv.exists() or not pistes_gj_path.exists():
        import pipeline_pistes
        pipeline_pistes.run(verbose=False)

    pistes_df = pd.read_csv(pistes_csv)
    pistes_gj = json.loads(pistes_gj_path.read_text())

    poly, props = oa.load()
    z = np.load(INTERIM / "terrain.npz")
    dem = z["dem"]
    mask = oa.mask(G, poly)

    hourly = weather.era5_hourly(SEASON_START, SEASON_END)
    cell_m = float(hourly.attrs["era5_land_cell_elevation_m"])

    sized_df, guns_gj = sm.size_piste_snowmakers(pistes_df, pistes_gj, hourly, cell_m, dem, G)
    scenarios_df = sm.build_economics_scenarios(sized_df)
    sens_df = sm.build_sensitivity_sweep(pistes_df, pistes_gj, hourly, cell_m, dem, G)

    guns_path = ROOT / "qgis" / "06_snowmaker_placements.geojson"
    guns_path.write_text(json.dumps(guns_gj, indent=2))
    sized_df.to_csv(OUT_TAB / "snowmaking_by_piste.csv", index=False)
    scenarios_df.to_csv(OUT_TAB / "snowmaking_scenarios_economics.csv", index=False)
    sens_df.to_csv(OUT_TAB / "snowmaking_sensitivity.csv", index=False)

    png = figure_snowmaking(sized_df, scenarios_df, pistes_gj, guns_gj, poly, props, dem, mask)

    if verbose:
        print("=== PER-PISTE SNOWMAKER SIZING (EO <2,400 m PROBLEM ZONE) ===")
        cols = ["piste_id", "difficulty", "tier", "length_km", "eo_equipped_km", "eo_equipped_area_ha",
                "fan_guns_equipped", "snow_lances_equipped", "total_snowmakers_equipped",
                "thermal_booster_fans", "base_water_m3", "preopen_capacity_margin_pct"]
        print(sized_df[cols].to_string(index=False))
        print("\n=== COVERAGE & ECONOMIC SCENARIOS ===")
        print(scenarios_df.to_string(index=False))
        print("\n=== LAPSE & BASE-DEPTH SENSITIVITY (EO <2,400 m TARGET) ===")
        print(sens_df.to_string(index=False))
        print(f"\nPlacements GeoJSON -> {guns_path}\nFigure             -> {png}")

    return {"by_piste": sized_df, "scenarios": scenarios_df, "sensitivity": sens_df, "png": png}


if __name__ == "__main__":
    run()
