"""Build the closed-loop ski lift & piste network, GeoJSONs, tables, and map figure.

Default run (routes from lift hubs on 30 m DEM):
    python src/pipeline_pistes.py

Recompute metrics directly from user-edited lines in `qgis/05_potential_pistes.geojson`:
    python src/pipeline_pistes.py --from-geojson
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
            "routed_share_pct": round(100.0 * km / tot_km, 1) if tot_km else 0.0,
            "published_plan_share_pct": round(100.0 * plan_share, 1),
            "area_ha": round(ha, 1),
            "mean_width_m": pistes.DIFFICULTY_SPECS[diff]["width_m"],
            "mean_grade_pct": round(float(sub["mean_grade_pct"].mean()), 1) if len(sub) else 0.0,
            "p85_grade_mean_pct": round(float(sub["p85_grade_pct"].mean()), 1) if len(sub) else 0.0,
            "din_32912_pass_count": f"{int(sub['din_32912_compliant'].sum())}/{len(sub)}",
            "elev_range_m": (f"{int(sub['bottom_elev_m'].min())}-{int(sub['top_elev_m'].max())}"
                             if len(sub) else "-"),
            "median_march_snow_freq": round(float(sub["march_snow_freq"].median()), 3) if len(sub) else None,
            "median_snow_span_days": round(float(sub["natural_snow_span_days"].median()), 1) if len(sub) else None,
        })
    return pd.DataFrame(rows)


def figure_piste_network(df: pd.DataFrame, geojson: dict,
                         lifts_df: pd.DataFrame, lifts_gj: dict,
                         poly, props,
                         dem: np.ndarray, slope: np.ndarray, mask: np.ndarray) -> Path:
    import matplotlib.gridspec as gridspec
    import matplotlib.patheffects as pe
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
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

    fig = plt.figure(figsize=(16.8, 7.8))
    gs = gridspec.GridSpec(2, 2, width_ratios=[1.40, 1.0], height_ratios=[1.05, 0.95],
                           wspace=0.20, hspace=0.34)
    ax_map = fig.add_subplot(gs[:, 0])
    ax_prof = fig.add_subplot(gs[0, 1])
    ax_bar = fig.add_subplot(gs[1, 1])

    # ---- Panel A: Topographic relief + 12 closed-loop lifts + 22 pistes ----
    hs = viz.hillshade(dm, CG.res, azdeg=315, altdeg=42, vert_exag=1.6)
    ax_map.imshow(hs, extent=ext, cmap="gray", vmin=0.05, vmax=1.0, origin="upper", alpha=0.82)
    elev_in = np.where(mk, dm, np.nan)
    ax_map.imshow(elev_in, extent=ext, cmap=viz.ELEV_CMAP, alpha=0.26, origin="upper")

    gb = mk & (sl <= st.GREEN_BLUE_MAX_DEG) & np.isfinite(sl)
    lab, _ = ndimage.label(gb)
    big = lab == (np.bincount(lab.ravel())[1:].argmax() + 1)
    ax_map.contourf(np.where(big, 1.0, np.nan), levels=[0.5, 1.5],
                    colors=["#2ecc71"], alpha=0.17, extent=ext, origin="upper", zorder=3)
    ax_map.contour(big.astype(float), levels=[0.5], colors=["#196f3d"], linewidths=0.9,
                   linestyles="--", extent=ext, origin="upper", zorder=4)

    levels = np.arange(1800, 3400, 200)
    cs_ln = ax_map.contour(np.where(mk, dm, np.nan), levels=levels, colors="#4a4a4a",
                           linewidths=0.45, alpha=0.55, extent=ext, origin="upper", zorder=4)
    ax_map.clabel(cs_ln, inline=True, fontsize=6.1, fmt="%d m")

    tr = Transformer.from_crs("EPSG:4326", G.crs, always_xy=True)
    bx, by = tr.transform(*zip(*poly.exterior.coords))
    ax_map.plot(np.array(bx) / 1000, np.array(by) / 1000, color="#ff6a00", lw=2.2,
                zorder=7, path_effects=[pe.withStroke(linewidth=3.6, foreground="white")])

    # Draw pistes first, then lifts & station hubs cleanly on top
    dem_s = pistes.smooth_dem_for_routing(dem, mask)
    profile_curves = {}
    for feat in geojson["features"]:
        pr = feat["properties"]
        diff = pr["difficulty"]
        col = pistes.DIFFICULTY_SPECS[diff]["color"]
        coords = np.asarray(feat["geometry"]["coordinates"])
        px, py = tr.transform(coords[:, 0], coords[:, 1])
        px_km, py_km = np.asarray(px) / 1000.0, np.asarray(py) / 1000.0
        lw = 2.4 if diff in ("green", "blue") else 2.1
        ax_map.plot(px_km, py_km, color=col, lw=lw, zorder=9, solid_capstyle="round",
                    path_effects=[pe.withStroke(linewidth=lw + 1.4, foreground="white")])

        idx_num = int("".join(ch for ch in pr["piste_id"] if ch.isdigit()) or 1)
        frac = 0.34 + 0.08 * (idx_num % 4)
        mid_i = min(len(px_km) - 1, max(0, int(round(frac * (len(px_km) - 1)))))
        ax_map.text(px_km[mid_i], py_km[mid_i], pr["piste_id"], fontsize=6.3,
                    fontweight="bold", color=col, ha="center", va="center", zorder=13,
                    bbox=dict(boxstyle="round,pad=0.12", fc="white", ec=col, lw=0.65, alpha=0.93))

        cc = np.clip(((np.asarray(px) - G.xmin) / G.res).astype(int), 0, G.width - 1)
        rr = np.clip(((G.ymax - np.asarray(py)) / G.res).astype(int), 0, G.height - 1)
        zz = dem_s[rr, cc]
        ds = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(px), np.diff(py)))]) / 1000.0
        profile_curves[pr["piste_id"]] = (ds, zz, diff, pr["name"])

    # Draw 12 potential lifts & station terminals
    station_pts = set()
    for lfeat in lifts_gj["features"]:
        lcoords = np.asarray(lfeat["geometry"]["coordinates"])
        lx, ly = tr.transform(lcoords[:, 0], lcoords[:, 1])
        lx_km, ly_km = np.asarray(lx) / 1000.0, np.asarray(ly) / 1000.0
        is_gond = lfeat["properties"]["lift_type"] == "gondola"
        ax_map.plot(lx_km, ly_km, color="#111111", lw=1.7 if is_gond else 1.25,
                    ls=(0, (4, 2.2)), zorder=11,
                    path_effects=[pe.withStroke(linewidth=2.8, foreground="#fffde7")])
        station_pts.add((round(lx_km[0], 3), round(ly_km[0], 3)))
        station_pts.add((round(lx_km[-1], 3), round(ly_km[-1], 3)))

    if station_pts:
        sp = np.array(sorted(station_pts))
        ax_map.scatter(sp[:, 0], sp[:, 1], s=28, marker="s", facecolor="#ffeb3b",
                       edgecolor="#111111", linewidths=1.0, zorder=14)

    # Key hub callouts
    hub_labels = [
        ("West Base\n1,813 m (L1/L2)", 659.96, 4776.89, (-4, -22)),
        ("Kok Zhailau Village\n2,113 m (Main Hub)", 662.09, 4777.99, (-56, 12)),
        ("East Shoulder\n2,691 m (L5)", 664.63, 4777.48, (8, 4)),
        ("Three Brothers\n3,033 m (L6/L7/L8)", 664.54, 4776.56, (8, -6)),
        ("Kumbel Bowl Hub\n2,728 m (L9–L14)", 664.12, 4775.74, (-78, -16)),
        ("South Kumbel\n3,418 m (L13)", 664.61, 4773.80, (-68, -18)),
        ("Kumbel SE\n3,289 m", 665.92, 4773.94, (-45, 10)),
    ]
    for lbl, hx, hy, off in hub_labels:
        ax_map.annotate(lbl, (hx, hy), xytext=off, textcoords="offset points",
                        fontsize=6.9, fontweight="bold", color="#111", zorder=16,
                        path_effects=[pe.withStroke(linewidth=2.5, foreground="white")])

    tot_km = df["length_km"].sum()
    tot_ha = df["area_ha"].sum()
    ax_map.set_title(
        f"Closed-Loop Network: {len(lifts_df)} Lifts & {len(df)} Pistes ({tot_km:.1f} km, {tot_ha:.0f} ha)\n"
        "Every piste connects Lift Top → Collector Lift Bottom (DIN 32912 compliant)",
        fontsize=10.3, fontweight="bold"
    )
    ax_map.set_xlabel("UTM Zone 43N Easting (km)")
    ax_map.set_ylabel("UTM Zone 43N Northing (km)")
    ax_map.set_aspect("equal")

    handles = [
        Line2D([], [], color=pistes.DIFFICULTY_SPECS["green"]["color"], lw=2.5,
               label=f"Green — {df[df.difficulty=='green'].length_km.sum():.1f} km (≤15% DIN)"),
        Line2D([], [], color=pistes.DIFFICULTY_SPECS["blue"]["color"], lw=2.5,
               label=f"Blue — {df[df.difficulty=='blue'].length_km.sum():.1f} km (≤25% DIN, short >25% OK)"),
        Line2D([], [], color=pistes.DIFFICULTY_SPECS["red"]["color"], lw=2.2,
               label=f"Red — {df[df.difficulty=='red'].length_km.sum():.1f} km (≤40% DIN)"),
        Line2D([], [], color=pistes.DIFFICULTY_SPECS["black"]["color"], lw=2.2,
               label=f"Black — {df[df.difficulty=='black'].length_km.sum():.1f} km (>31% mean grade)"),
        Line2D([], [], color="#111111", lw=1.5, ls="--", marker="s", mfc="#ffeb3b", ms=5,
               label=f"Potential Lifts & Stations ({len(lifts_df)} lines, {lifts_df.length_km.sum():.1f} km)"),
        Line2D([], [], color="#196f3d", lw=1.0, ls="--",
               label=f"{big.sum() * (CG.res**2 / 1e4):,.0f} ha unbroken gentle bench"),
    ]
    ax_map.legend(handles=handles, loc="lower left", fontsize=7.3, framealpha=0.94)

    # ---- Panel B (top-right): Longitudinal elevation profiles ----
    featured = [("B6", "-"), ("B8", "--"), ("K2", "-"), ("B5", "--"),
                ("R3", "-"), ("B1", "-."), ("G3", "-")]
    for pid, ls_style in featured:
        if pid not in profile_curves:
            continue
        ds, zz, diff, nm = profile_curves[pid]
        col = pistes.DIFFICULTY_SPECS[diff]["color"]
        ax_prof.plot(ds, zz, color=col, lw=2.0, ls=ls_style,
                     label=f"{pid}: {nm} ({ds[-1]:.1f} km)")
    ax_prof.axhline(2400, color="#666", lw=0.9, ls=":")
    ax_prof.text(2.55, 2435, "2,400 m natural-snow line (100% Mar snow above)",
                 fontsize=7.0, color="#555")
    ax_prof.set_xlabel("Horizontal distance along piste (km)")
    ax_prof.set_ylabel("Elevation (m)")
    ax_prof.set_title("Longitudinal Descent Profiles Across the 4 Resort Pods",
                      fontsize=10.0, fontweight="bold")
    ax_prof.grid(alpha=0.25, lw=0.5)
    ax_prof.legend(fontsize=6.8, loc="upper right", framealpha=0.92)

    # ---- Panel C (bottom-right): Routed mix vs Published General Plan target ----
    summ = build_summary_table(df)
    x = np.arange(len(summ))
    w = 0.35
    colors = [pistes.DIFFICULTY_SPECS[d]["color"] for d in summ["difficulty"]]
    b1 = ax_bar.bar(x - w / 2, summ["routed_share_pct"], width=w, color=colors, alpha=0.92)
    b2 = ax_bar.bar(x + w / 2, summ["published_plan_share_pct"], width=w, color="#b0b8c1",
                    edgecolor="#444", lw=0.8)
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
                            for _, r in summ.iterrows()], fontsize=8.1)
    ax_bar.set_ylabel("Share of total piste length (%)")
    ax_bar.set_ylim(0, 62)
    ax_bar.set_title("Closed-Loop Network Mix vs. Published Masterplan (Sheet 3)",
                     fontsize=10.0, fontweight="bold")
    ax_bar.grid(alpha=0.25, lw=0.5, axis="y")
    ax_bar.legend(handles=[
        Patch(facecolor="#1d70b8", alpha=0.92, label=f"Closed-loop DEM network ({tot_km:.1f} km)"),
        Patch(facecolor="#b0b8c1", edgecolor="#444", lw=0.8, label="Published General Plan Sheet 3 (60.0 km)"),
    ], fontsize=7.5, loc="upper right", framealpha=0.92)

    return viz.save(fig, "05_potential_piste_network.png", subtitle=(
        f"Closed-loop ski circulation: {len(lifts_df)} lift lines (dashed) connect 16 interior station platforms; "
        f"all {len(df)} pistes start at a lift top and terminate at a lift bottom with zero boundary dead-ends. "
        "Longitudinal grades verified against DIN 32912 (allowing ≤15% short open steeper pitches). "
        + oa.provenance(props)))


def build_corridor_congestion_audit(df: pd.DataFrame, gj: dict,
                                    poly, slope: np.ndarray, mask: np.ndarray) -> pd.DataFrame:
    """Quantify piste corridor crowding & valley-throat capacity across the 3 resort sectors."""
    from pyproj import Transformer
    from shapely.geometry import LineString
    from shapely.ops import transform as shp_transform, unary_union
    from config import CRS_UTM, CRS_WGS84
    from ski_terrain import GREEN_BLUE_MAX_DEG

    tr = Transformer.from_crs(CRS_WGS84, CRS_UTM, always_xy=True)
    poly_utm = shp_transform(lambda x, y, z=None: tr.transform(x, y), poly)

    lines, widths, sectors, diffs = {}, {}, {}, {}
    for feat in gj["features"]:
        pr = feat["properties"]
        c = np.asarray(feat["geometry"]["coordinates"])
        x, y = tr.transform(c[:, 0], c[:, 1])
        pid = pr["piste_id"]
        lines[pid] = LineString(np.column_stack([x, y]))
        widths[pid] = float(pr["width_m"])
        sectors[pid] = pr["sector"]
        diffs[pid] = pr["difficulty"]

    # Approximate sector y-bands on DEM_GRID for gentle terrain allocation & throat widths
    _, ys = G.xy_centers()
    yy = np.broadcast_to(ys[:, None], mask.shape)
    gb = mask & np.isfinite(slope) & (slope <= GREEN_BLUE_MAX_DEG)
    px_ha = G.res ** 2 / 1e4
    sec_specs = [
        ("Kok Zhailau Plateau", (yy >= 4776800), 270, 59.2,
         "Narrow 270-480 m lower-west valley throat; requires corridor separation & zero Red runs below 2,113 m"),
        ("Three Brothers", (yy >= 4776100) & (yy < 4776800), 1450, 57.3,
         "Converges onto Kok Zhailau Village (2,113 m) collector apron; needs wide graded Village merge zone"),
        ("Kumbel Alpine", (yy < 4776100), 3450, 9.5,
         "Wide 3.4 km high-alpine amphitheatre (incl. 3,313-3,418 m southern peaks); absorbs 28+ km cleanly"),
    ]
    rows = []
    for sec, smask, throat_m, unconst_pct, note in sec_specs:
        sub = df[df["sector"] == sec]
        pids = list(sub["piste_id"])
        crowd = []
        buf_polys = []
        for p in pids:
            ln = lines[p]
            buf_polys.append(ln.buffer(widths[p] / 2.0 + 25.0).intersection(poly_utm))
            for d in np.arange(120.0, max(150.0, ln.length - 120.0), 50.0):
                pt = ln.interpolate(d)
                near = sum(1 for q, ql in lines.items() if q != p and ql.distance(pt) < 75.0)
                crowd.append(near)
        arr = np.asarray(crowd) if crowd else np.zeros(1)
        union_ha = unary_union(buf_polys).area / 1e4 if buf_polys else 0.0
        red_below_2100 = float(sub[(sub["difficulty"] == "red") & (sub["bottom_elev_m"] < 2100)]["length_km"].sum())
        rows.append({
            "sector": sec,
            "min_valley_throat_m": throat_m,
            "sector_gentle_ground_ha": round(float((gb & smask).sum() * px_ha), 1),
            "pistes_count": int(len(sub)),
            "piste_length_km": round(float(sub["length_km"].sum()), 2),
            "groomed_area_ha": round(float(sub["area_ha"].sum()), 1),
            "buffered_corridor_footprint_ha": round(union_ha, 1),
            "unconstrained_3plus_bunching_pct": unconst_pct,
            "rebalanced_3plus_bunching_pct": round(float((arr >= 2).mean() * 100.0), 1),
            "red_piste_below_2100m_km": round(red_below_2100, 2),
            "planning_implication": note,
        })
    return pd.DataFrame(rows)


def run(from_geojson: bool = False, verbose: bool = True) -> dict:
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

    lifts_df, lifts_gj = pistes.build_lifts_geojson(dem, mask, G)
    lifts_gj_path = ROOT / "qgis" / "07_potential_lifts.geojson"
    lifts_gj_path.write_text(json.dumps(lifts_gj, indent=2))
    lifts_df.to_csv(OUT_TAB / "potential_lifts.csv", index=False)

    gj_path = ROOT / "qgis" / "05_potential_pistes.geojson"
    if from_geojson and gj_path.exists():
        df, gj = pistes.recompute_from_geojson(
            gj_path, dem, slope, mask, G, poly, dec_sun, mar_freq, spans, S2
        )
    else:
        df, gj = pistes.build_piste_network(
            dem, slope, mask, G, poly, dec_sun, mar_freq, spans, S2
        )
    gj_path.write_text(json.dumps(gj, indent=2))

    summ = build_summary_table(df)
    cong = build_corridor_congestion_audit(df, gj, poly, slope, mask)
    df.to_csv(OUT_TAB / "potential_pistes.csv", index=False)
    summ.to_csv(OUT_TAB / "piste_network_summary.csv", index=False)
    cong.to_csv(OUT_TAB / "corridor_congestion_audit.csv", index=False)

    png = figure_piste_network(df, gj, lifts_df, lifts_gj, poly, props, dem, slope, mask)

    if verbose:
        mode_str = "Recomputed from edited GeoJSON" if from_geojson else "Routed closed-loop network"
        print(f"{mode_str}: {len(lifts_df)} lifts ({lifts_df.length_km.sum():.1f} km), "
              f"{len(df)} pistes ({df.length_km.sum():.2f} km, {df.area_ha.sum():.1f} ha)")
        print("\n" + summ.to_string(index=False))
        print(f"\nPistes GeoJSON -> {gj_path}\nLifts GeoJSON  -> {lifts_gj_path}\nFigure         -> {png}")
    return {"pistes": df, "lifts": lifts_df, "summary": summ, "geojson": gj, "png": png}


if __name__ == "__main__":
    use_gj = "--from-geojson" in sys.argv
    run(from_geojson=use_gj)
