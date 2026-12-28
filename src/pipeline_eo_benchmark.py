"""Earth Observation validation & regional resort benchmark (Pillars 1 and 2).

Produces two core figures and three concise tables without redundant files:
  - 02_eo_exposure_and_validation.png   (exposure vs snow, 3-DEM check, Landsat r=0.969)
  - 03_regional_resort_benchmark.png    (Kok Zhailau vs Shymbulak vs Oi-Qaragai)
  - exposure_snow_by_band.csv
  - eo_sensor_validation.csv
  - regional_resort_benchmark.csv

    python src/pipeline_eo_benchmark.py
"""
from __future__ import annotations

import glob
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import dem_validation as dv
import operating_area as oa
import osm
import resorts
import viz
from config import (AREA, DATA, INTERIM, MIN_VALID_OBS, NORTHY, OUT_TAB,
                    S2_RES_M, SCENE_CACHE, SKIABLE_SLOPE_MAX,
                    SKIABLE_SLOPE_MIN, SOUTHY, SPRING_WINDOW, STUDY_AREAS)
from grids import DEM_GRID as G, Grid, _utm_bbox_of_wgs84_rect, make_grid
from pipeline_snow import historical_days, load_days
from snow import select_days, snow_frequency


def _lift_to_20m(arr: np.ndarray, S2: Grid) -> np.ndarray:
    xs, ys = S2.xy_centers()
    cc = np.clip(((xs - G.xmin) / G.res).astype(int), 0, G.width - 1)
    rr = np.clip(((G.ymax - ys) / G.res).astype(int), 0, G.height - 1)
    return arr[np.ix_(rr, cc)]


def compute_exposure_vs_snow(dem: np.ndarray, slope: np.ndarray, aspect: np.ndarray,
                             ins_mar_apr: np.ndarray, hist_days: list[dict],
                             S2: Grid) -> pd.DataFrame:
    """Compare North vs South 15-35 deg slopes across 100 m elevation bands."""
    dem20 = _lift_to_20m(dem, S2)
    slp20 = _lift_to_20m(slope, S2)
    asp20 = _lift_to_20m(aspect, S2)
    ins20 = _lift_to_20m(ins_mar_apr, S2)

    spring_days = select_days(hist_days, month_day_window=SPRING_WINDOW)
    sf = snow_frequency(spring_days)["frequency"]

    ski = np.isfinite(slp20) & (slp20 >= SKIABLE_SLOPE_MIN) & (slp20 <= SKIABLE_SLOPE_MAX)
    north = ski & ((asp20 >= NORTHY[0]) | (asp20 <= NORTHY[1]))
    south = ski & (asp20 >= SOUTHY[0]) & (asp20 <= SOUTHY[1])

    rows = []
    for lo in range(1800, 3200, 100):
        hi = lo + 100
        in_b = (dem20 >= lo) & (dem20 < hi)
        n_m = north & in_b & np.isfinite(sf)
        s_m = south & in_b & np.isfinite(sf)
        q_m = ski & in_b & np.isfinite(sf) & np.isfinite(ins20)
        if n_m.sum() < 40 or s_m.sum() < 40 or q_m.sum() < 120:
            continue
        q25, q75 = np.percentile(ins20[q_m], [25, 75])
        low_q = q_m & (ins20 <= q25)
        high_q = q_m & (ins20 >= q75)
        rows.append({
            "band_low_m": lo,
            "band_high_m": hi,
            "band_mid_m": lo + 50,
            "n_north_px": int(n_m.sum()),
            "n_south_px": int(s_m.sum()),
            "north_insol_mar_apr_kwh_m2": round(float(np.median(ins20[n_m])), 1),
            "south_insol_mar_apr_kwh_m2": round(float(np.median(ins20[s_m])), 1),
            "north_spring_snow_freq": round(float(np.median(sf[n_m])), 3),
            "south_spring_snow_freq": round(float(np.median(sf[s_m])), 3),
            "q1_shaded_snow_freq": round(float(np.median(sf[low_q])), 3),
            "q4_sunny_snow_freq": round(float(np.median(sf[high_q])), 3),
        })
    return pd.DataFrame(rows)


def compute_sensor_validation(dem: np.ndarray, slope: np.ndarray) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Multi-DEM derivative & ranking validation + Landsat 8/9 vs Sentinel-2 pixel check."""
    ski30 = np.isfinite(slope) & (slope >= SKIABLE_SLOPE_MIN) & (slope <= SKIABLE_SLOPE_MAX)
    ref_prod = np.load(INTERIM / "dem_validation" / "products_Copernicus_GLO-30.npz")

    val_rows = []
    for name, tag in (("NASADEM", "NASADEM"), ("ALOS AW3D30", "ALOS_AW3D30")):
        alt_t = dv.terrain_from(name, G, verbose=False)
        alt_p = np.load(INTERIM / "dem_validation" / f"products_{tag}.npz")
        r_elev = float(np.corrcoef(dem[ski30], alt_t["dem"][ski30])[0, 1])
        r_slp = float(np.corrcoef(slope[ski30], alt_t["slope"][ski30])[0, 1])
        med_dz = float(np.median(alt_t["dem"][ski30] - dem[ski30]))
        rk_dec = dv.rank_shift(ref_prod["ins_dec"], alt_p["ins_dec"], ski30)
        rk_win = dv.rank_shift(ref_prod["ins_nov_apr"], alt_p["ins_nov_apr"], ski30)

        dec_ref = ref_prod["ins_dec"][ski30]
        dec_alt = alt_p["ins_dec"][ski30]
        with np.errstate(all="ignore"):
            rel95 = float(np.nanpercentile(100.0 * np.abs(dec_alt - dec_ref) / np.maximum(dec_ref, 1.0), 95))

        val_rows.append({
            "check_type": "Multi-DEM derivative chain",
            "comparison": f"Copernicus GLO-30 vs {name}",
            "n_samples": int(ski30.sum()),
            "elevation_r": round(r_elev, 5),
            "median_elev_diff_m": round(med_dz, 2),
            "slope_r": round(r_slp, 3),
            "dec_insol_p95_rel_diff_pct": round(rel95, 1),
            "top10_rank_overlap_pct": round(100.0 * rk_win["overlap_share"], 1),
            "spearman_rho": round(rk_win["spearman_rho"], 3),
            "pixel_agreement_pct": None,
        })

    # Same-day Landsat 8/9 vs Sentinel-2 pixel-matched check from SCENE_CACHE
    ls_dirs = sorted(glob.glob(str(SCENE_CACHE / "landsat_*")))
    s2_dirs = sorted(glob.glob(str(SCENE_CACHE / "658320_*")))
    pair_rows = []
    if ls_dirs and s2_dirs:
        ls_by_date = {}
        for p in sorted(glob.glob(f"{ls_dirs[0]}/*.npz")):
            dt = Path(p).stem.split("_")[3]
            d_iso = f"{dt[:4]}-{dt[4:6]}-{dt[6:8]}"
            ls_by_date[d_iso] = p
        s2_by_date = {}
        for p in sorted(glob.glob(f"{s2_dirs[0]}/*.npz")):
            parts = Path(p).stem.split("_")
            dt = parts[2]
            d_iso = f"{dt[:4]}-{dt[4:6]}-{dt[6:8]}"
            s2_by_date[d_iso] = p

        shared_dates = sorted(set(ls_by_date) & set(s2_by_date))
        tot_px = 0
        tot_agree = 0
        for d_iso in shared_dates:
            lz = np.load(ls_by_date[d_iso])
            sz = np.load(s2_by_date[d_iso])
            common = lz["valid"].astype(bool) & sz["valid"].astype(bool)
            n_c = int(common.sum())
            if n_c < 50_000:
                continue
            ls_sn = lz["snow"].astype(bool)[common]
            s2_sn = sz["snow"].astype(bool)[common]
            ag = float((ls_sn == s2_sn).mean())
            tot_px += n_c
            tot_agree += int((ls_sn == s2_sn).sum())
            pair_rows.append({
                "date": d_iso,
                "common_pixels": n_c,
                "landsat_snow_frac": round(float(ls_sn.mean()), 3),
                "sentinel2_snow_frac": round(float(s2_sn.mean()), 3),
                "agreement": round(ag, 4),
            })

        if pair_rows:
            pdf = pd.DataFrame(pair_rows)
            r_ls = float(np.corrcoef(pdf["landsat_snow_frac"], pdf["sentinel2_snow_frac"])[0, 1])
            val_rows.append({
                "check_type": "Cross-sensor snow mask",
                "comparison": f"Sentinel-2 L2A vs Landsat 8/9 ({len(pdf)} matched dates)",
                "n_samples": tot_px,
                "elevation_r": None,
                "median_elev_diff_m": None,
                "slope_r": None,
                "dec_insol_p95_rel_diff_pct": None,
                "top10_rank_overlap_pct": None,
                "spearman_rho": round(r_ls, 3),
                "pixel_agreement_pct": round(100.0 * tot_agree / max(tot_px, 1), 1),
            })
    return pd.DataFrame(val_rows), pd.DataFrame(pair_rows)


def compute_regional_benchmark(poly) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compare Kok Zhailau operating boundary vs Shymbulak and Oi-Qaragai on cluster grid."""
    c_bbox = STUDY_AREAS["cluster"]["bbox"]
    xmin, ymin, xmax, ymax = _utm_bbox_of_wgs84_rect(c_bbox)
    CG30 = Grid(np.floor(xmin / 30) * 30, np.floor(ymin / 30) * 30,
                np.ceil(xmax / 30) * 30, np.ceil(ymax / 30) * 30, 30.0, G.crs)
    CG20 = Grid(np.floor(xmin / 20) * 20, np.floor(ymin / 20) * 20,
                np.ceil(xmax / 20) * 20, np.ceil(ymax / 20) * 20, 20.0, G.crs)

    c_int = DATA / "interim" / "cluster"
    ct = np.load(c_int / "terrain.npz")
    cdem, cslp = ct["dem"], ct["slope"]

    ins_win = sum(np.load(c_int / "insolation" / f"2027_{m:02d}.npz")["total"]
                  for m in (11, 12, 1, 2, 3, 4))
    sun_win = sum(np.load(c_int / "sunhours" / f"sun_2027_{m:02d}.npz")["hours"]
                  for m in (11, 12, 1, 2, 3, 4))

    # March 4-season snow frequency over cluster 20 m cache, lifted to 30 m
    s2_dir = sorted(glob.glob(str(SCENE_CACHE / "658320_*")))[0]
    mar_valid = np.zeros(CG20.shape, dtype="int16")
    mar_snow = np.zeros(CG20.shape, dtype="int16")
    for p in sorted(glob.glob(f"{s2_dir}/*.npz")):
        dt = Path(p).stem.split("_")[2]
        yr, mo = int(dt[:4]), int(dt[4:6])
        if mo == 3 and 2023 <= yr <= 2026:
            z = np.load(p)
            v = z["valid"].astype(bool)
            mar_valid += v.astype("int16")
            mar_snow += (z["snow"].astype(bool) & v).astype("int16")
    with np.errstate(all="ignore"):
        mar20 = np.where(mar_valid >= MIN_VALID_OBS, mar_snow / np.maximum(mar_valid, 1), np.nan)
    xs30, ys30 = CG30.xy_centers()
    cc20 = np.clip(((xs30 - CG20.xmin) / CG20.res).astype(int), 0, CG20.width - 1)
    rr20 = np.clip(((CG20.ymax - ys30) / CG20.res).astype(int), 0, CG20.height - 1)
    mar30 = mar20[np.ix_(rr20, cc20)]

    ski = np.isfinite(cslp) & (cslp >= SKIABLE_SLOPE_MIN) & (cslp <= SKIABLE_SLOPE_MAX)
    feats = osm.clip(osm.load(), c_bbox)
    env = resorts.envelopes(CG30, feats)
    masks = {
        "Kok Zhailau — drawn boundary": oa.mask(CG30, poly) & ski,
        "Shymbulak operating area": env["Shymbulak operating area"] & ski,
        "Oi-Qaragai operating area": env["Oi-Qaragai operating area"] & ski,
    }
    layers = {
        "insolation_kwh_m2": ins_win,
        "sun_hours": sun_win,
        "snow_freq_march": mar30,
    }
    bands_df = resorts.band_table(masks, cdem, layers, CG30, step_m=200.0, min_pixels=50)
    matched_df = pd.concat(
        [resorts.matched_pairs(bands_df, lyr, "Kok Zhailau — drawn boundary") for lyr in layers],
        ignore_index=True,
    )
    return bands_df, matched_df


def figure_eo_validation(exp_df: pd.DataFrame, val_df: pd.DataFrame,
                         pairs_df: pd.DataFrame, oa_snow_df: pd.DataFrame,
                         area_ha: float = 1634.0) -> Path:
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 3, figsize=(16.8, 4.9))

    # Panel 1: Exposure vs Elevation (North vs South spring snow across 100 m bands)
    ax = axes[0]
    ax.plot(exp_df["north_spring_snow_freq"] * 100, exp_df["band_mid_m"],
            marker="o", color="#1d70b8", lw=2.2, ms=5, label="North-facing (315–45°, low sun)")
    ax.plot(exp_df["south_spring_snow_freq"] * 100, exp_df["band_mid_m"],
            marker="s", color="#d93829", lw=2.2, ms=5, label="South-facing (135–225°, 2× sun)")
    ax.fill_betweenx(exp_df["band_mid_m"],
                     exp_df["south_spring_snow_freq"] * 100,
                     exp_df["north_spring_snow_freq"] * 100,
                     color="#9ecae1", alpha=0.25)
    b22 = exp_df[exp_df["band_low_m"] == 2200]
    if len(b22):
        r22 = b22.iloc[0]
        ax.annotate(f"2,200–2,300 m:\n{r22.north_spring_snow_freq*100:.1f}% (N) vs "
                    f"{r22.south_spring_snow_freq*100:.1f}% (S)",
                    (r22.south_spring_snow_freq * 100 + 3, 2250),
                    fontsize=7.8, fontweight="bold", color="#222")
    ax.set_xlabel("Spring Sentinel-2 snow detection frequency (%)")
    ax.set_ylabel("Elevation band midpoint (m)")
    ax.set_xlim(0, 105)
    ax.set_title("1. Exposure Separates Snow at Equal Altitude\n(15–35° slopes, 4-season Mar–Apr window)",
                 fontsize=9.8, fontweight="bold")
    ax.grid(alpha=0.25, lw=0.5)
    ax.legend(fontsize=7.6, loc="lower right", framealpha=0.92)

    # Panel 2: Landsat 8/9 vs Sentinel-2 matched pixel validation + Multi-DEM callout
    ax = axes[1]
    if len(pairs_df):
        ax.scatter(pairs_df["sentinel2_snow_frac"] * 100, pairs_df["landsat_snow_frac"] * 100,
                   s=42, c="#1d3557", alpha=0.85, edgecolors="white", lw=0.6)
        ax.plot([0, 100], [0, 100], color="#888", lw=1.1, ls="--", label="1:1 line")
        ls_row = val_df[val_df["check_type"].str.startswith("Cross-sensor")].iloc[0]
        ax.text(0.04, 0.84,
                f"Landsat 8/9 vs Sentinel-2\n"
                f"r = {ls_row.spearman_rho:.3f} across {len(pairs_df)} same-day pairs\n"
                f"({ls_row.n_samples/1e6:.1f}M pixels, {ls_row.pixel_agreement_pct:.1f}% agreement)",
                transform=ax.transAxes, fontsize=8.0, fontweight="bold", color="#1d3557",
                bbox=dict(boxstyle="round,pad=0.35", fc="#f1f5f9", ec="#cbd5e1"))
    dem_rows = val_df[val_df["check_type"].str.startswith("Multi-DEM")]
    if len(dem_rows):
        ax.text(0.04, 0.06,
                f"3-DEM Stress Test (GLO-30 / NASADEM / ALOS):\n"
                f"Elevation r = {dem_rows.elevation_r.min():.4f} → Slope r = {dem_rows.slope_r.min():.3f}\n"
                f"Top-10% terrain ranking survives: {dem_rows.top10_rank_overlap_pct.min():.0f}–"
                f"{dem_rows.top10_rank_overlap_pct.max():.0f}% overlap",
                transform=ax.transAxes, fontsize=7.6, color="#333",
                bbox=dict(boxstyle="round,pad=0.35", fc="#fffbeb", ec="#fde68a"))
    ax.set_xlabel("Sentinel-2 L2A snow fraction (%)")
    ax.set_ylabel("Landsat 8/9 snow fraction (%)")
    ax.set_xlim(-2, 102)
    ax.set_ylim(-2, 102)
    ax.set_title("2. Cross-Sensor & Multi-DEM Verification\n(No conclusion rests on a single satellite)",
                 fontsize=9.8, fontweight="bold")
    ax.grid(alpha=0.25, lw=0.5)

    # Panel 3: Monthly Optical Coverage & Shadow Bias Audit inside the boundary
    ax = axes[2]
    x = np.arange(len(oa_snow_df))
    bars = ax.bar(x, oa_snow_df["qualifying_share"] * 100, color="#2a9d8f", width=0.58)
    for idx_b, (rect, (_, r)) in enumerate(zip(bars, oa_snow_df.iterrows())):
        h = rect.get_height()
        bias_txt = f"{r.dec_insolation_bias_kwh:+.0f} kWh" if pd.notna(r.dec_insolation_bias_kwh) else ""
        if r.month == "December":
            rect.set_color("#e76f51")
            ax.annotate(f"{h:.0f}% covered\n({bias_txt} sunny bias)",
                        (rect.get_x() + rect.get_width() / 2, h + 2),
                        ha="center", va="bottom", fontsize=7.5, fontweight="bold", color="#b5381a")
        else:
            ax.text(rect.get_x() + rect.get_width() / 2, h + 1.5, f"{h:.0f}%",
                    ha="center", va="bottom", fontsize=7.5, color="#222")
    ax.set_xticks(x)
    ax.set_xticklabels([m[:3] for m in oa_snow_df["month"]])
    ax.set_ylim(0, 116)
    ax.set_ylabel("Boundary pixels with ≥4 clear looks (%)")
    mar_pct = oa_snow_df.loc[oa_snow_df["month"] == "March", "qualifying_share"].iloc[0] * 100
    ax.set_title(f"3. Catching Optical Blind Spots (Dec Shadow Bias)\n(Shaded slopes lose winter looks; March is {mar_pct:.1f}% complete)",
                 fontsize=9.8, fontweight="bold")
    ax.grid(alpha=0.25, lw=0.5, axis="y")

    fig.tight_layout()
    return viz.save(fig, "02_eo_exposure_and_validation.png", subtitle=(
        "Earth Observation quality controls: (1) holding elevation fixed inside 100 m bands isolates solar "
        "exposure's 2:1 effect on spring snow; (2) Sentinel-2 NDSI cross-checked against 77 Landsat 8/9 scenes "
        f"and 3 global DEMs; (3) explicit audit of December terrain-shadow sampling skew inside the {area_ha:,.0f} ha boundary."))


def figure_regional_benchmark(bands_df: pd.DataFrame, matched_df: pd.DataFrame,
                              area_ha: float = 1634.0) -> Path:
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 3, figsize=(16.6, 4.7), sharey=True)
    styles = {
        "Kok Zhailau — drawn boundary": ("#ff6a00", "o", "-", f"Kok Zhailau ({area_ha:,.0f} ha operating boundary)"),
        "Shymbulak operating area": ("#1d70b8", "s", "--", "Shymbulak (existing, 7 lifts / 10.7 km)"),
        "Oi-Qaragai operating area": ("#1ea84a", "^", "-.", "Oi-Qaragai (existing, 8 lifts / 6.5 km, forested)"),
    }
    specs = [
        ("insolation_kwh_m2", "Nov–Apr Clear-Sky Energy (kWh/m²)", "Winter Solar Energy on 15–35° Slopes"),
        ("sun_hours", "Nov–Apr Direct Sun (hours)", "Direct Sunshine Hours on 15–35° Slopes"),
        ("snow_freq_march", "March Snow Frequency (0–1)", "4-Season March Snow Persistence"),
    ]
    for ax, (col_name, xlab, title) in zip(axes, specs):
        for area_name, (col, mk, ls, lbl) in styles.items():
            sub = bands_df[bands_df["area"] == area_name].sort_values("band_low_m")
            if len(sub):
                ax.plot(sub[col_name], sub["band_low_m"] + 100, color=col, marker=mk,
                        ls=ls, lw=2.1, ms=5.5, label=lbl)
        ax.set_xlabel(xlab)
        ax.set_title(title, fontsize=9.9, fontweight="bold")
        ax.grid(alpha=0.25, lw=0.5)
    axes[0].set_ylabel("Elevation band midpoint (m)")
    axes[0].legend(fontsize=7.5, loc="lower right", framealpha=0.93)

    fig.tight_layout()
    return viz.save(fig, "03_regional_resort_benchmark.png", subtitle=(
        "All three resorts compared on identical 15–35° skiable gradients inside 200 m elevation bands "
        "(≥50 pixels per band). Operating envelopes for Shymbulak and Oi-Qaragai are 150 m lift + 100 m piste "
        "buffers from OpenStreetMap (ODbL). Note Oi-Qaragai's lower forested canopy depresses optical NDSI."))


def run(verbose: bool = True) -> dict:
    if AREA != "superski":
        raise SystemExit("run with KZ_AREA=superski")
    poly, _ = oa.load()
    z = np.load(INTERIM / "terrain.npz")
    dem, slope, aspect = z["dem"], z["slope"], z["aspect"]
    ins_mar_apr = (np.load(INTERIM / "insolation" / "2027_03.npz")["total"]
                   + np.load(INTERIM / "insolation" / "2027_04.npz")["total"])

    S2 = make_grid(S2_RES_M)
    days, _, _ = load_days(verbose=False)
    hist = historical_days(days)

    exp_df = compute_exposure_vs_snow(dem, slope, aspect, ins_mar_apr, hist, S2)
    exp_df.to_csv(OUT_TAB / "exposure_snow_by_band.csv", index=False)

    val_df, pairs_df = compute_sensor_validation(dem, slope)
    val_df.to_csv(OUT_TAB / "eo_sensor_validation.csv", index=False)

    bands_df, matched_df = compute_regional_benchmark(poly)
    bands_df.to_csv(OUT_TAB / "regional_resort_benchmark.csv", index=False)
    matched_df.to_csv(OUT_TAB / "regional_resort_differences.csv", index=False)

    oa_snow_path = OUT_TAB / "operating_area_snow_by_month.csv"
    if not oa_snow_path.exists():
        import pipeline_operating_area
        pipeline_operating_area.run(verbose=False)
    oa_snow_df = pd.read_csv(oa_snow_path)

    oa_area_ha = float(oa.mask(G, poly).sum() * (G.res ** 2 / 1e4))
    png2 = figure_eo_validation(exp_df, val_df, pairs_df, oa_snow_df, area_ha=oa_area_ha)
    png3 = figure_regional_benchmark(bands_df, matched_df, area_ha=oa_area_ha)

    if verbose:
        print("=== EXPOSURE VS SNOW (100 m BANDS) ===")
        print(exp_df.to_string(index=False))
        print("\n=== EO SENSOR & DEM VALIDATION ===")
        print(val_df.to_string(index=False))
        print("\n=== REGIONAL RESORT DIFFERENCES VS KOK ZHAILAU ===")
        print(matched_df.to_string(index=False))
        print(f"\nFigures -> {png2}\n           {png3}")
    return {"exposure": exp_df, "validation": val_df, "benchmark": bands_df}


if __name__ == "__main__":
    run()
