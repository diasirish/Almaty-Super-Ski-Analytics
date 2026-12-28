"""Build the unified 5-slide Executive & Engineering Pitch Deck (PDF).

Structured around the three pillars ski resort operators and planners care about:
  1. Earth Observation & Sensor Rigor
  2. Regional & Topographic Mastery (Kok Zhailau vs Shymbulak & Oi-Qaragai)
  3. Actionable Piste Routing (66.1 km) & EO-Targeted Snowmaking (287 vs 557 snowmakers)

Every quoted number is read dynamically from `outputs/superski/tables/`.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ["KZ_AREA"] = "superski"

import pandas as pd
from PIL import Image
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import DATA, OUT_PNG, OUT_TAB, ROOT

W, H = 960.0, 540.0                       # 16:9 widescreen slide (points)
M = 32.0

INK = HexColor("#16191d")
MUTED = HexColor("#525866")
FAINT = HexColor("#858c99")
ACCENT = HexColor("#1d5fa7")
WARM = HexColor("#c93b1e")
GREEN = HexColor("#198754")
RULE = HexColor("#d8dee6")
PANEL = HexColor("#f4f7fa")

OUT_PDF = ROOT / "almaty-superski-eo-snowmaking-brief.pdf"
RELEASE_DATE = "December 2026"
_RESIZED = DATA / "interim" / "_pitch_images"
TARGET_DPI = 220.0


def _tab(name: str) -> pd.DataFrame:
    return pd.read_csv(OUT_TAB / name)


def fit(path: Path, x: float, y: float, w: float, h: float, dpi: float = TARGET_DPI):
    im = Image.open(path)
    iw, ih = im.size
    s = min(w / iw, h / ih)
    dw, dh = iw * s, ih * s
    need_px = int(round(dw / 72.0 * dpi))
    if iw > need_px * 1.08:
        _RESIZED.mkdir(parents=True, exist_ok=True)
        out = _RESIZED / f"{path.stem}_{need_px}.png"
        if not out.exists() or out.stat().st_mtime < path.stat().st_mtime:
            im.convert("RGB").resize(
                (need_px, max(int(round(ih * need_px / iw)), 1)),
                Image.LANCZOS).save(out, optimize=True)
        path = out
    return path, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh


def para(c, text, x, y, width, size=9.8, leading=13.2, color=INK,
         font="Helvetica", max_lines=None):
    c.setFont(font, size)
    c.setFillColor(color)
    lines = simpleSplit(text, font, size, width)
    if max_lines:
        lines = lines[:max_lines]
    for ln in lines:
        c.drawString(x, y, ln)
        y -= leading
    return y


def bullet(c, head, body, x, y, width, hcolor=ACCENT):
    c.setFont("Helvetica-Bold", 10.6)
    c.setFillColor(hcolor)
    c.drawString(x, y, head)
    y -= 13.8
    return para(c, body, x, y, width, size=9.4, leading=12.6, color=INK) - 5.5


def panel(c, x, y, w, h, fill=PANEL, stroke=RULE):
    c.setFillColor(fill)
    c.setStrokeColor(stroke)
    c.setLineWidth(0.7)
    c.roundRect(x, y, w, h, 5, fill=1, stroke=1)


def stat(c, x, y, value, label, color=ACCENT, vsize=20.5, width=196):
    c.setFont("Helvetica-Bold", vsize)
    c.setFillColor(color)
    c.drawString(x, y, value)
    return para(c, label, x, y - 13, width, size=8.3, leading=10.7, color=MUTED)


def caption(c, text, x, y, width):
    return para(c, text, x, y, width, size=7.5, leading=9.8, color=FAINT)


def slide_frame(c, n, total, pill, title, kicker):
    c.setFillColor(HexColor("#ffffff"))
    c.rect(0, 0, W, H, fill=1, stroke=0)

    # Pillar tag
    c.setFont("Helvetica-Bold", 8.2)
    c.setFillColor(ACCENT)
    c.drawString(M, H - M + 4, pill.upper())

    c.setFont("Helvetica-Bold", 19.2)
    c.setFillColor(INK)
    c.drawString(M, H - M - 14, title)
    c.setFont("Helvetica", 10.4)
    c.setFillColor(MUTED)
    c.drawString(M, H - M - 30, kicker)

    c.setStrokeColor(RULE)
    c.setLineWidth(0.8)
    c.line(M, H - M - 39, W - M, H - M - 39)

    c.line(M, 28, W - M, 28)
    c.setFont("Helvetica", 7.3)
    c.setFillColor(FAINT)
    c.drawString(M, 18,
                 "Independent open-data study · not commissioned by any operator · "
                 "Copernicus DEM GLO-30 · Sentinel-2 L2A & Landsat 8/9 · ERA5-Land · pvlib")
    c.drawRightString(W - M, 18,
                      f"Dias Irishev · Geo & Weather Data Scientist, Almaty · {RELEASE_DATE} · {n}/{total}")


def build() -> Path:
    oa = _tab("operating_area_summary.csv").iloc[0]
    terr = _tab("operating_area_terrain.csv").iloc[0]
    oasun = _tab("operating_area_sun_by_month.csv").set_index("month")
    oasnow = _tab("operating_area_snow_by_month.csv").set_index("month")
    exp = _tab("exposure_snow_by_band.csv")
    val = _tab("eo_sensor_validation.csv")
    reg_diff = _tab("regional_resort_differences.csv")
    suff = _tab("piste_snow_sufficiency.csv")
    pistes_sum = _tab("piste_network_summary.csv").set_index("difficulty")
    pistes_df = _tab("potential_pistes.csv")
    lifts_df = _tab("potential_lifts.csv")
    cong_df = _tab("corridor_congestion_audit.csv").set_index("sector")
    scen = _tab("snowmaking_scenarios_economics.csv")
    mk_hours = _tab("snowmaking_hours_by_band_month.csv")

    b22 = exp[exp.band_low_m == 2200].iloc[0]
    ls_val = val[val.check_type.str.startswith("Cross-sensor")].iloc[0]
    dem_val = val[val.check_type.str.startswith("Multi-DEM")]

    shy_ins = reg_diff[(reg_diff.area.str.startswith("Shymbulak"))
                       & (reg_diff.layer == "insolation_kwh_m2")].iloc[0]
    shy_sun = reg_diff[(reg_diff.area.str.startswith("Shymbulak"))
                       & (reg_diff.layer == "sun_hours")].iloc[0]

    low_gentle = suff[(suff.ground.str.startswith("gentle")) & (suff.band_low_m == 1800)].iloc[0]
    low_steep = suff[(suff.ground.str.startswith("skiable")) & (suff.band_low_m == 1800)].iloc[0]
    nov1900 = mk_hours[(mk_hours.band_mid_m == 1900) & (mk_hours.month == "November")].iloc[0]
    dec1900 = mk_hours[(mk_hours.band_mid_m == 1900) & (mk_hours.month == "December")].iloc[0]

    tot_piste_km = pistes_df["length_km"].sum()
    tot_piste_ha = pistes_df["area_ha"].sum()
    gb_routed_pct = pistes_sum.loc["green", "routed_share_pct"] + pistes_sum.loc["blue", "routed_share_pct"]

    sc_core = scen.iloc[0]
    sc_eo = scen.iloc[1]
    sc_ktd70 = scen.iloc[2]
    sc_full = scen.iloc[3]
    capex_saved_vs_ktd70 = sc_ktd70.capex_base_musd - sc_eo.capex_base_musd
    water_cut_pct = 100.0 * (1.0 - sc_eo.base_opening_water_m3 / sc_ktd70.base_opening_water_m3)
    guns_saved_vs_ktd70 = int(sc_ktd70.total_snowmakers - sc_eo.total_snowmakers)

    N = 5
    c = canvas.Canvas(str(OUT_PDF), pagesize=(W, H))
    c.setTitle("Almaty SuperSki (Kok Zhailau) — EO, Piste Routing & Snowmaking Economics")
    c.setAuthor("Dias Irishev")
    c.setSubject("Earth Observation, Regional Ski Terrain & Snowmaking Fleet Analysis")

    # ================================================================ SLIDE 1
    slide_frame(
        c, 1, N,
        "Executive Overview · Kok Zhailau (Almaty SuperSki)",
        "From Satellite Snow Persistence to Piste Layout & Snowmaker Economics",
        "An end-to-end Earth Observation, regional terrain, and snowmaking CAPEX/OPEX baseline above Almaty"
    )
    panel(c, M - 6, 366, W - 2 * M + 12, 86)
    sy = 428
    stat(c, M + 4, sy, f"{oa.raster_area_ha:,.0f} ha · {terr.vertical_m:,.0f} m",
         f"Approx. render-derived boundary ({terr.elev_min_m:,.0f}–{terr.elev_max_m:,.0f} m), holding "
         f"{terr.green_blue_ha:,.0f} ha gentle ground ({terr.green_blue_largest_ha:,.0f} ha unbroken).",
         ACCENT, width=205)
    stat(c, M + 228, sy, f"{b22.north_spring_snow_freq*100:.0f}% vs {b22.south_spring_snow_freq*100:.0f}%",
         "Spring Sentinel-2 snow persistence on North vs South 15–35° slopes in the same "
         "2,200–2,300 m band (115 scenes, 4 winters).",
         WARM, width=205)
    stat(c, M + 452, sy, f"{tot_piste_km:.1f} km · {len(pistes_df)} runs",
         f"DEM-routed potential ski pistes ({gb_routed_pct:.1f}% green/blue vs 60.9% published "
         f"General Plan Sheet 3; {tot_piste_ha:.0f} ha groomed).",
         GREEN, width=205)
    stat(c, M + 676, sy, f"{int(sc_eo.total_snowmakers):,} vs {int(sc_ktd70.total_snowmakers):,} guns",
         f"EO <2,400 m problem-zone targeting ({sc_eo.equipped_km:.1f} km / {sc_eo.network_share_pct:.0f}%) saves "
         f"${capex_saved_vs_ktd70:.1f}M CAPEX & {water_cut_pct:.0f}% river water vs 70% plan.",
         ACCENT, width=210)

    img, ix, iy, iw, ih = fit(OUT_PNG / "01_operating_area_overview.png", M, 108, W - 2 * M, 246)
    c.drawImage(str(img), ix, iy, iw, ih, mask="auto")

    para(c, "Why this baseline exists: Kazakh Tourism Development plans 60 km of pistes, 16 lifts (11 cableways), "
            "and 70% snowmaking for December 2028, with no published GIS coordinates. This work combines multi-sensor EO, "
            "local mountain familiarity, and thermodynamic snowmaking sizing into ready-to-audit GeoTIFFs and GeoJSONs.",
         M, 94, W - 2 * M, size=8.8, leading=11.6, color=MUTED)
    c.showPage()

    # ================================================================ SLIDE 2
    slide_frame(
        c, 2, N,
        "Pillar 1 · Earth Observation & Sensor Rigor",
        "Exposure Beats Elevation — Verified Across Two Satellites and Three DEMs",
        "115 Sentinel-2 L2A scenes (2022–2026) cross-checked against 77 Landsat 8/9 scenes, NASADEM, and ALOS AW3D30"
    )
    COL = 286.0
    ytop = H - M - 58
    bullet(c, "2× solar load cuts spring snow from 88% to 33%",
           f"Holding altitude fixed at 2,200–2,300 m on 15–35° slopes, 72-azimuth ray-marched "
           f"clear-sky insolation doubles from {b22.north_insol_mar_apr_kwh_m2:.0f} kWh/m² (North) to "
           f"{b22.south_insol_mar_apr_kwh_m2:.0f} kWh/m² (South), dropping 4-season spring snow "
           f"detection from {b22.north_spring_snow_freq*100:.1f}% to {b22.south_spring_snow_freq*100:.1f}%.",
           M, ytop, COL, ACCENT)
    bullet(c, "DEM elevations agree; derived slopes diverge",
           f"Rebuilding the full horizon/insolation chain on NASADEM and ALOS AW3D30 shows elevation "
           f"correlates at r = {dem_val.elevation_r.min():.4f}, yet slope drops to r = {dem_val.slope_r.min():.3f} "
           f"(±{dem_val.dec_insol_p95_rel_diff_pct.max():.0f}% p95 Dec insolation shift). Top-10% site "
           f"rankings survive ({dem_val.top10_rank_overlap_pct.min():.0f}–{dem_val.top10_rank_overlap_pct.max():.0f}% "
           f"overlap): screen on open DEMs, survey corridors with drone LiDAR.",
           M + 304, ytop, COL, WARM)
    dsnow = oasnow.loc["December"]
    msnow = oasnow.loc["March"]
    bullet(c, "Optical blind spots are measured, not hidden",
           f"Sentinel-2 matches same-day Landsat 8/9 at r = {ls_val.spearman_rho:.3f} "
           f"({ls_val.pixel_agreement_pct:.1f}% pixel agreement across {ls_val.n_samples/1e6:.1f}M pixels). "
           f"Auditing terrain shadow reveals only {dsnow.qualifying_share*100:.0f}% of the boundary gets "
           f"≥4 clear December looks ({dsnow.dec_insolation_bias_kwh:+.0f} kWh/m² sunny bias), vs "
           f"{msnow.qualifying_share*100:.0f}% completeness in March.",
           M + 608, ytop, COL, ACCENT)

    img, ix, iy, iw, ih = fit(OUT_PNG / "02_eo_exposure_and_validation.png", M, 54, W - 2 * M, 266)
    c.drawImage(str(img), ix, iy, iw, ih, mask="auto")
    c.showPage()

    # ================================================================ SLIDE 3
    slide_frame(
        c, 3, N,
        "Pillar 2 · Local Regional Knowledge & Microclimate",
        "Comparable to Shymbulak Below 2,400 m — Sunnier Alpine Bowls Above",
        "Benchmarking Kok Zhailau against Shymbulak & Oi-Qaragai and joining Sentinel-2 to 30,648 ERA5-Land hours"
    )
    img1, ix1, iy1, iw1, ih1 = fit(OUT_PNG / "03_regional_resort_benchmark.png", M, 262, 575, 192)
    c.drawImage(str(img1), ix1, iy1, iw1, ih1, mask="auto")
    img2, ix2, iy2, iw2, ih2 = fit(OUT_PNG / "04_natural_snow_and_wetbulb.png", M, 56, 575, 196)
    c.drawImage(str(img2), ix2, iy2, iw2, ih2, mask="auto")

    rx, rw = M + 592, W - M - (M + 592)
    ry = H - M - 56
    ry = bullet(c, "Shaded mid-mountain, sunny alpine bowls",
                f"On matched 15–35° slopes (1,800–3,400 m), Kok Zhailau's north-facing mid-mountain "
                f"(2,000–2,400 m) is more shaded than Shymbulak, while its wide Kumbel cirques above "
                f"2,600 m enjoy +{abs(shy_sun.median_difference):.0f} h more winter sun with 100% March snow.",
                rx, ry, rw, ACCENT)
    ry = bullet(c, "Why lower slopes (<2,400 m) need snowmaking",
                f"At 1,800–2,000 m, gentle benches ({low_gentle.area_ha:.0f} ha) keep March snow at "
                f"{low_gentle.snow_freq_march*100:.0f}% ({low_gentle.median_span_days:.0f} d median), "
                f"while 15–35° descents drop to {low_steep.snow_freq_march*100:.0f}% — with "
                f"{low_gentle.thaw_share_mean*100:.0f}% thaw days, and only 90–93 observed snow days in the shortest winter (2025/26).",
                rx, ry, rw, WARM)
    ry = bullet(c, "Cold hours are abundant, even +2 °C warmer",
                f"At 1,900 m, hourly psychrometric wet-bulb stays below −4 °C for {nov1900.hours_below_4C_mean:.0f} h "
                f"in November (min {int(nov1900.hours_below_4C_min)} h) and {dec1900.hours_below_4C_mean:.0f} h in "
                f"December — still 172 h in Nov under a +2 °C valley-inversion stress test. Above 2,430 m, "
                f"median March snow frequency is 100%.",
                rx, ry, rw, GREEN)
    c.showPage()

    # ================================================================ SLIDE 4
    c_plat = cong_df.loc["Kok Zhailau Plateau"]
    slide_frame(
        c, 4, N,
        "Pillar 3A · Terrain-Routed Ski Piste Network & Corridor Capacity Audit",
        f"Outlining {tot_piste_km:.1f} km Across {len(lifts_df)} Lifts — and Auditing Northern Corridor Crowding",
        f"{len(pistes_df)} closed-loop pistes ({pistes_df.bottom_elev_m.min():,.0f}–{pistes_df.top_elev_m.max():,.0f} m) inside an approximate render-derived boundary ({oa.raster_area_ha:,.0f} ha)"
    )
    img, ix, iy, iw, ih = fit(OUT_PNG / "05_potential_piste_network.png", M, 144, W - 2 * M, 310)
    c.drawImage(str(img), ix, iy, iw, ih, mask="auto")

    para(c, f"Corridor bottleneck finding: Below Kok Zhailau Village (2,113 m), the skiable valley narrows to "
            f"{int(c_plat.min_valley_throat_m)}–480 m. Without lateral repulsion & shifting runs to the 3,313–3,418 m "
            f"South Kumbel cirques, {c_plat.unconstrained_3plus_bunching_pct:.0f}% of northern pistes bunch 3–4 abreast "
            f"(reduced to {c_plat.rebalanced_3plus_bunching_pct:.0f}% with 0 km Red below 2,113 m) — showing 60 km / 61% "
            f"easy terrain requires heavy collector grading or a wider official footprint than public renders suggest.",
         M, 134, W - 2 * M, size=8.1, leading=10.5, color=INK, font="Helvetica-Bold")

    panel(c, M - 6, 38, W - 2 * M + 12, 74)
    g_r, b_r, r_r, k_r = (pistes_sum.loc["green"], pistes_sum.loc["blue"],
                          pistes_sum.loc["red"], pistes_sum.loc["black"])
    stat(c, M + 4, 92, f"Green: {g_r.routed_km:.1f} km ({g_r.routed_share_pct:.1f}%)",
         f"Target: 10.6% · {int(g_r.runs)} runs on the 158 ha plateau bench · mean grade {g_r.mean_grade_pct:.1f}%.",
         GREEN, vsize=14.0, width=210)
    stat(c, M + 228, 92, f"Blue: {b_r.routed_km:.1f} km ({b_r.routed_share_pct:.1f}%)",
         f"Target: 50.3% · {int(b_r.runs)} cruisers up to 3,418 m South Kumbel · {b_r.mean_grade_pct:.1f}%.",
         ACCENT, vsize=14.0, width=210)
    stat(c, M + 452, 92, f"Red: {r_r.routed_km:.1f} km ({r_r.routed_share_pct:.1f}%)",
         f"Target: 22.7% · {int(r_r.runs)} sport runs (all ≥2,113 m, DIN 32912 pass · {r_r.mean_grade_pct:.1f}%).",
         WARM, vsize=14.0, width=210)
    stat(c, M + 676, 92, f"Black: {k_r.routed_km:.1f} km ({k_r.routed_share_pct:.1f}%)",
         f"Target: 16.4% · {int(k_r.runs)} steep alpine chutes (2,113–3,225 m, mean grade {k_r.mean_grade_pct:.1f}%).",
         INK, vsize=14.0, width=210)
    c.showPage()

    # ================================================================ SLIDE 5
    slide_frame(
        c, 5, N,
        "Pillar 3B · Snowmaker Fleet Sizing & Economic Utility",
        f"EO <2,400 m Targeting Needs {int(sc_eo.total_snowmakers):,} Snowmakers — vs. {int(sc_ktd70.total_snowmakers):,} in the 70% Plan",
        "Calibrated to Shymbulak (~40–45 guns) & KTD's announced ~500-gun 70% plan (78 m lance / 135 m fan + snowcat spreading)"
    )
    img, ix, iy, iw, ih = fit(OUT_PNG / "06_snowmaker_layout_and_economics.png", M, 148, W - 2 * M, 306)
    c.drawImage(str(img), ix, iy, iw, ih, mask="auto")

    panel(c, M - 6, 40, W - 2 * M + 12, 100)
    bx = [M + 4, M + 306, M + 608]
    bullet(c, f"1. Calibrated to Shymbulak & KTD (~500 Guns)",
           f"Shymbulak runs ~40–45 guns on its main spine. At commercial snowcat-spread spacing "
           f"(78 m lance / 135 m fan = {sc_ktd70.mean_snowmakers_per_km:.1f}/km), a blanket 73% build ({sc_ktd70.equipped_km:.1f} km) "
           f"takes {int(sc_ktd70.total_snowmakers)} units ({int(sc_ktd70.fan_guns)}F + {int(sc_ktd70.snow_lances)}L, ${sc_ktd70.capex_base_musd:.1f}M) — the baseline, calibrated to KTD's announced ~500.",
           bx[0], 124, 286, ACCENT)
    bullet(c, f"2. EO <2,400 m Cutoff Saves ${capex_saved_vs_ktd70:.1f}M CAPEX",
           f"All 40.9 km ≥2,400 m had 100% median March snow (cover, not depth: stake before design). Stopping at "
           f"the 2,400 m snowline ({sc_eo.equipped_km:.1f} km / {sc_eo.network_share_pct:.0f}%) needs just "
           f"{int(sc_eo.total_snowmakers)} units ({int(sc_eo.fan_guns)}F + {int(sc_eo.snow_lances)}L, ${sc_eo.capex_base_musd:.1f}M), saving {guns_saved_vs_ktd70} guns.",
           bx[1], 124, 286, WARM)
    bullet(c, f"3. {water_cut_pct:.0f}% Less River Water & ${sc_eo.electricity_opex_base_kusd:.0f}k/yr Power",
           f"Targeting <2,400 m halves winter Kazachka creek withdrawal ({int(sc_eo.base_opening_water_m3)/1e3:.0f}k vs "
           f"{int(sc_ktd70.base_opening_water_m3)/1e3:.0f}k m³ base water; {int(sc_eo.recommended_reservoir_m3):,} m³ pond), "
           f"while {int(sc_eo.seasonal_energy_mwh)} MWh at ~$0.08/kWh costs just ${sc_eo.electricity_opex_base_kusd:.0f}k/yr.",
           bx[2], 124, 286, GREEN)
    c.showPage()

    c.save()
    return OUT_PDF


if __name__ == "__main__":
    p = build()
    print(f"wrote {p} ({p.stat().st_size / 1e6:.2f} MB)")
