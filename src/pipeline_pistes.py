"""Build the potential 60 km ski piste network, GeoJSON, tables, and map figure.

    KZ_AREA=superski python src/pipeline_pistes.py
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
import ski_terrain as st
import viz
from config import (AREA, INTERIM, OUT_TAB, PROJECT_DIFFICULTY_PLAN,
                    PROJECT_PISTE_KM, ROOT, S2_RES_M, SEASONS)
from grids import DEM_GRID as G, Grid, make_grid


def build_summary_table(df: pd.DataFrame) -> pd.DataFrame:
    """Compare routed difficulty mix against the operator's General Plan Sheet 3."""
    tot_km = float(df["length_km"].sum())
    rows = []
    for diff in ("green", "blue", "red", "black"):
        sub = df[df["difficulty"] == diff]
        km = float(sub["length_km"].sum())
        ha = float(sub["area_ha"].sum())
        plan_share = PROJECT_DIFFICULTY_PLAN[diff]
        rows.append({
            "difficulty": diff,
            "label": pistes.DIFFICULTY_SPECS[diff]["label"],
            "runs": int(len(sub)),
            "routed_km": round(km, 2),
            "target_plan_km": round(PROJECT_PISTE_KM * plan_share, 2),
            "routed_share_pct": round(100.0 * km / tot_km, 1),
            "published_plan_share_pct": round(100.0 * plan_share, 1),
            "area_ha": round(ha, 1),
            "mean_width_m": pistes.DIFFICULTY_SPECS[diff]["width_m"],
            "mean_grade_pct": round(float(sub["mean_grade_pct"].mean()), 1),
            "elev_range_m": f"{int(sub['bottom_elev_m'].min())}-{int(sub['top_elev_m'].max())}",
            "median_march_snow_freq": round(float(sub["march_snow_freq"].median()), 3),
            "median_snow_span_days": round(float(sub["natural_snow_span_days"].median()), 1),
        })
    return pd.DataFrame(rows)


def figure_piste_network(df: pd.DataFrame, geojson: dict, poly, props,
                         dem: np.ndarray, slope: np.ndarray, mask: np.ndarray) -> Path:
    import matplotlib.gridspec as gridspec
    import matplotlib.patheffects as pe
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from pyproj import Transformer
    from scipy import ndimage

    rs, cs = np.where(mask)
    pad = 12
    r0, r1 = max(rs.min() - pad, 0), min(rs.max() + pad + 1, G.height)
    c0, c1 = max(cs.min() - pad, 0), min(cs.max() + pad + 1, G.width)
    CG = Grid(G.xmin + c0 * G.res, G.ymax - r1 * G.res,
              G.xmin + c1 * G.res, G.ymax - r0 * G.res, G.res, G.crs)
    dm = dem[r0:r1, c0:c1]
    sl = slope[r0:r1, c0:c1]
    mk = mask[r0:r1, c0:c1]
    ext = (CG.xmin / 1000, CG.xmax / 1000, CG.ymin / 1000, CG.ymax / 1000)

    fig = plt.figure(figsize=(16.6, 7.6))
    gs = gridspec.GridSpec(2, 2, width_ratios=[1.38, 1.0], height_ratios=[1.05, 0.95],
                           wspace=0.20, hspace=0.34)
    ax_map = fig.add_subplot(gs[:, 0])
    ax_prof = fig.add_subplot(gs[0, 1])
    ax_bar = fig.add_subplot(gs[1, 1])

    # ---- Panel A: Topographic shaded-relief map + 182 ha gentle bench + 18 pistes ----
    hs = viz.hillshade(dm, CG.res, azdeg=315, altdeg=42, vert_exag=1.6)
    ax_map.imshow(hs, extent=ext, cmap="gray", vmin=0.05, vmax=1.0, origin="upper", alpha=0.82)
    elev_in = np.where(mk, dm, np.nan)
    ax_map.imshow(elev_in, extent=ext, cmap=viz.ELEV_CMAP, alpha=0.28, origin="upper")

    # Gentle ground subtle highlight
    gb = mk & (sl <= st.GREEN_BLUE_MAX_DEG) & np.isfinite(sl)
    lab, _ = ndimage.label(gb)
    big = lab == (np.bincount(lab.ravel())[1:].argmax() + 1)
    ax_map.contourf(np.where(big, 1.0, np.nan), levels=[0.5, 1.5],
                    colors=["#2ecc71"], alpha=0.18, extent=ext, origin="upper", zorder=3)
    ax_map.contour(big.astype(float), levels=[0.5], colors=["#196f3d"], linewidths=0.9,
                   linestyles="--", extent=ext, origin="upper", zorder=4)

    # 200 m elevation contours inside boundary
    levels = np.arange(1800, 3400, 200)
    cs_ln = ax_map.contour(np.where(mk, dm, np.nan), levels=levels, colors="#4a4a4a",
                           linewidths=0.45, alpha=0.55, extent=ext, origin="upper", zorder=4)
    ax_map.clabel(cs_ln, inline=True, fontsize=6.2, fmt="%d m")

    tr = Transformer.from_crs("EPSG:4326", G.crs, always_xy=True)
    bx, by = tr.transform(*zip(*poly.exterior.coords))
    ax_map.plot(np.array(bx) / 1000, np.array(by) / 1000, color="#ff6a00", lw=2.2,
                zorder=8, path_effects=[pe.withStroke(linewidth=3.6, foreground="white")])

    # Draw pistes
    dem_s = pistes.smooth_dem_for_routing(dem, mask)
    profile_curves = {}
    for feat in geojson["features"]:
        pr = feat["properties"]
        diff = pr["difficulty"]
        col = pistes.DIFFICULTY_SPECS[diff]["color"]
        coords = np.asarray(feat["geometry"]["coordinates"])
        px, py = tr.transform(coords[:, 0], coords[:, 1])
        px_km, py_km = np.asarray(px) / 1000.0, np.asarray(py) / 1000.0
        lw = 2.5 if diff in ("green", "blue") else 2.2
        ax_map.plot(px_km, py_km, color=col, lw=lw, zorder=10, solid_capstyle="round",
                    path_effects=[pe.withStroke(linewidth=lw + 1.5, foreground="white")])

        # Label piste ID near ~42% along the line (staggered slightly by index to avoid hub clutter)
        idx_num = int("".join(ch for ch in pr["piste_id"] if ch.isdigit()) or 1)
        frac = 0.35 + 0.07 * (idx_num % 4)
        mid_i = min(len(px_km) - 1, max(0, int(round(frac * (len(px_km) - 1)))))
        ax_map.text(px_km[mid_i], py_km[mid_i], pr["piste_id"], fontsize=6.6,
                    fontweight="bold", color=col, ha="center", va="center", zorder=13,
                    bbox=dict(boxstyle="round,pad=0.14", fc="white", ec=col, lw=0.7, alpha=0.92))

        # Store 3D distance-elevation curve
        cc = np.clip(((np.asarray(px) - G.xmin) / G.res).astype(int), 0, G.width - 1)
        rr = np.clip(((G.ymax - np.asarray(py)) / G.res).astype(int), 0, G.height - 1)
        zz = dem_s[rr, cc]
        ds = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(px), np.diff(py)))]) / 1000.0
        profile_curves[pr["piste_id"]] = (ds, zz, diff, pr["name"])

    # Key regional landmarks
    landmarks = [
        ("West Base\n1,775 m", 659.65, 4776.98, (-6, -18)),
        ("Kok Zhailau Hub\n2,250 m", 662.65, 4778.72, (-12, 10)),
        ("Three Brothers\n2,867 m", 663.77, 4776.87, (-48, -14)),
        ("Mt. Kumbel\n3,207 m", 665.25, 4776.07, (8, 6)),
        ("Kumbel SE\n3,291 m", 665.92, 4773.91, (-42, -16)),
    ]
    for lbl, lx, ly, off in landmarks:
        ax_map.plot(lx, ly, marker="^", ms=6.5, mfc="#ffeb3b", mec="#111", mew=1.1, zorder=14)
        ax_map.annotate(lbl, (lx, ly), xytext=off, textcoords="offset points",
                        fontsize=7.2, fontweight="bold", color="#111", zorder=15,
                        path_effects=[pe.withStroke(linewidth=2.5, foreground="white")])

    tot_km = df["length_km"].sum()
    tot_ha = df["area_ha"].sum()
    ax_map.set_title(f"Potential {tot_km:.1f} km Ski Piste Network ({len(df)} Corridors, {tot_ha:.0f} ha)\n"
                     "Terrain-routed on 30 m Copernicus DEM inside 1,776 ha boundary",
                     fontsize=10.5, fontweight="bold")
    ax_map.set_xlabel("UTM Zone 43N Easting (km)")
    ax_map.set_ylabel("UTM Zone 43N Northing (km)")
    ax_map.set_aspect("equal")

    handles = [
        Line2D([], [], color=pistes.DIFFICULTY_SPECS["green"]["color"], lw=2.6,
               label=f"Green — {df[df.difficulty=='green'].length_km.sum():.1f} km (≤14% grade)"),
        Line2D([], [], color=pistes.DIFFICULTY_SPECS["blue"]["color"], lw=2.6,
               label=f"Blue — {df[df.difficulty=='blue'].length_km.sum():.1f} km (12–24% grade)"),
        Line2D([], [], color=pistes.DIFFICULTY_SPECS["red"]["color"], lw=2.3,
               label=f"Red — {df[df.difficulty=='red'].length_km.sum():.1f} km (22–38% grade)"),
        Line2D([], [], color=pistes.DIFFICULTY_SPECS["black"]["color"], lw=2.3,
               label=f"Black — {df[df.difficulty=='black'].length_km.sum():.1f} km (>31% grade)"),
        Line2D([], [], color="#196f3d", lw=1.1, ls="--", label="182 ha unbroken gentle bench"),
        Line2D([], [], color="#ff6a00", lw=2.2, label="Operating boundary (1,776 ha)"),
    ]
    ax_map.legend(handles=handles, loc="lower left", fontsize=7.6, framealpha=0.94)

    # ---- Panel B (top-right): Longitudinal elevation profiles of flagship runs ----
    featured = [("B6", "-"), ("K3", "-"), ("R2", "-"), ("B4", "--"),
                ("B1", "-."), ("G2", "-"), ("R4", "--")]
    for pid, ls_style in featured:
        if pid not in profile_curves:
            continue
        ds, zz, diff, nm = profile_curves[pid]
        col = pistes.DIFFICULTY_SPECS[diff]["color"]
        ax_prof.plot(ds, zz, color=col, lw=2.0, ls=ls_style,
                     label=f"{pid}: {nm} ({ds[-1]:.1f} km)")
    ax_prof.axhline(2200, color="#666", lw=0.9, ls=":")
    ax_prof.text(0.02, 2225, "2,200 m snow-reliability transition", fontsize=7.3, color="#555")
    ax_prof.set_xlabel("Horizontal distance along piste (km)")
    ax_prof.set_ylabel("Elevation (m)")
    ax_prof.set_title("Longitudinal Descent Profiles (Representative Corridors)",
                      fontsize=10.0, fontweight="bold")
    ax_prof.grid(alpha=0.25, lw=0.5)
    ax_prof.legend(fontsize=7.0, loc="upper right", framealpha=0.92)

    # ---- Panel C (bottom-right): Routed mix vs Published General Plan target ----
    summ = build_summary_table(df)
    x = np.arange(len(summ))
    w = 0.35
    colors = [pistes.DIFFICULTY_SPECS[d]["color"] for d in summ["difficulty"]]
    b1 = ax_bar.bar(x - w / 2, summ["routed_share_pct"], width=w, color=colors, alpha=0.92,
                    label=f"DEM-routed network ({tot_km:.1f} km)")
    b2 = ax_bar.bar(x + w / 2, summ["published_plan_share_pct"], width=w, color="#b0b8c1",
                    edgecolor="#444", lw=0.8, label="Published General Plan Sheet 3 (60.0 km)")
    for rect in b1:
        h = rect.get_height()
        ax_bar.text(rect.get_x() + rect.get_width() / 2, h + 0.8, f"{h:.1f}%",
                    ha="center", va="bottom", fontsize=7.6, fontweight="bold")
    for rect in b2:
        h = rect.get_height()
        ax_bar.text(rect.get_x() + rect.get_width() / 2, h + 0.8, f"{h:.1f}%",
                    ha="center", va="bottom", fontsize=7.4, color="#444")
    ax_bar.set_xticks(x)
    ax_bar.set_xticklabels([f"{r.difficulty.capitalize()}\n({r.routed_km:.1f} km, {r.runs} runs)"
                            for _, r in summ.iterrows()], fontsize=8.2)
    ax_bar.set_ylabel("Share of total piste length (%)")
    ax_bar.set_ylim(0, 62)
    ax_bar.set_title("Routed Difficulty Mix vs. Operator's Published Masterplan",
                     fontsize=10.0, fontweight="bold")
    ax_bar.grid(alpha=0.25, lw=0.5, axis="y")
    from matplotlib.patches import Patch
    ax_bar.legend(handles=[
        Patch(facecolor="#1d70b8", alpha=0.92, label=f"DEM-routed network ({tot_km:.1f} km, coloured by class)"),
        Patch(facecolor="#b0b8c1", edgecolor="#444", lw=0.8, label="Published General Plan Sheet 3 (60.0 km)"),
    ], fontsize=7.6, loc="upper right", framealpha=0.92)

    return viz.save(fig, "05_potential_piste_network.png", subtitle=(
        "Potential piste corridors routed via anisotropic 16-neighbour downhill shortest paths on "
        "30 m Copernicus DEM GLO-30. Corridors reflect topographic gradient feasibility (mean width "
        "30–40 m by class), not official or surveyed alignments. " + oa.provenance(props)))


def run(verbose: bool = True) -> dict:
    if AREA != "superski":
        raise SystemExit("run with KZ_AREA=superski")
    from pipeline_snow import historical_days, load_days
    from snow import season_span, snow_frequency

    poly, props = oa.load()
    z = np.load(INTERIM / "terrain.npz")
    dem, slope = z["dem"], z["slope"]
    mask = oa.mask(G, poly)
    dec_sun = np.load(INTERIM / "sunhours" / "sun_2027_12.npz")["hours"]

    S2 = make_grid(S2_RES_M)
    days, _, _ = load_days(verbose=False)
    hist = historical_days(days)
    mar_freq = snow_frequency([d for d in hist if int(d["date"][5:7]) == 3])["frequency"]
    with np.errstate(all="ignore"):
        spans = np.nanmedian(np.stack([season_span(hist, s)["span_days"] for s in SEASONS]), axis=0)

    df, gj = pistes.build_piste_network(dem, slope, mask, G, poly, dec_sun, mar_freq, spans, S2)
    summ = build_summary_table(df)

    gj_path = ROOT / "qgis" / "05_potential_pistes.geojson"
    gj_path.write_text(json.dumps(gj, indent=2))
    df.to_csv(OUT_TAB / "potential_pistes.csv", index=False)
    summ.to_csv(OUT_TAB / "piste_network_summary.csv", index=False)

    png = figure_piste_network(df, gj, poly, props, dem, slope, mask)

    if verbose:
        print(f"Routed {len(df)} pistes: {df.length_km.sum():.2f} km, {df.area_ha.sum():.1f} ha")
        print("\n" + summ.to_string(index=False))
        print(f"\nGeoJSON -> {gj_path}\nFigure  -> {png}")
    return {"pistes": df, "summary": summ, "geojson": gj, "png": png}


if __name__ == "__main__":
    run()
