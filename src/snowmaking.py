"""Snowmaker fleet sizing, spatial placement, wet-bulb capacity, and economics.

Combines the terrain-routed piste corridors (`pistes.py`) with the 4-season
Sentinel-2 snow record and 30,648-hour ERA5-Land wet-bulb temperature record
to answer three engineering & economic questions calibrated to Almaty reality
(Shymbulak's ~40-45 snow guns on its ~8 km main spine; Kazakh Tourism
Development's announced ~500 snowmakers / ~65 fan guns for a blanket 70% plan):
  1. Which exact slope segments actually suffer snow deficits (< 2,400 m EO
     thaw/warm-winter line) versus holding 161-175+ days of natural snow?
  2. How many snowmakers (fixed lances + fan guns, spaced for snowcat spreading)
     are needed on those < 2,400 m problem segments versus a blanket 70% build,
     checked against worst-season (1 Nov - 15 Dec) wet-bulb capacity?
  3. How much CAPEX, OPEX, electricity, and winter creek water abstraction does
     EO-targeted (< 2,400 m) snowmaking save compared to the blanket 70% plan?
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from pyproj import Transformer
from shapely.geometry import LineString, Point, mapping

import weather
from config import CRS_UTM, CRS_WGS84, LAPSE_RATE_C_PER_KM, SEASONS

# ---------------------------------------------------------------------------
# Sourced engineering & economic parameters (calibrated to commercial resorts
# with PistenBully snowcat spreading, Shymbulak ~40-45 guns, KTD ~500-gun plan)
# ---------------------------------------------------------------------------

# Commercial spacing with snowcat push-spreading (~11-12 units/km average):
# - Fixed snow lances (TechnoAlpin TL4/TL8 class): 78 m single-edge spacing
# - Tower/mobile fan guns (TechnoAlpin TF10/TR10 class, 45-60 m throw): 135 m spacing
LANCE_SPACING_M = 78.0
FAN_SPACING_M = 135.0
LANCE_POWER_KW = 4.0               # on-gun air/nucleator & control power
FAN_POWER_KW = 22.0                # fan motor + onboard compressor + valve heating

# EO-derived snowmaking elevation thresholds (from 4-season Sentinel-2 + ERA5 thaw audit)
SEVERE_THAW_SNOWLINE_M = 2200.0    # acute lower-valley thaw zone (62-90 d warm-winter floor)
EO_PROBLEM_SNOWLINE_M = 2400.0     # EO snowline: 100% March snow & 161-175+ d natural cover above

# Piecewise linear water throughput (m3 water / hour) vs wet-bulb temperature (C).
LANCE_TW_POINTS = np.array([-15.0, -10.0, -7.0, -4.0, -2.5, -2.49])
LANCE_FLOW_M3_H = np.array([  6.0,   6.0,  4.5,  2.4,  1.2,  0.0])

FAN_TW_POINTS = np.array([-15.0, -10.0, -7.0, -4.0, -2.0, -1.99])
FAN_FLOW_M3_H = np.array([ 20.0,  20.0, 14.5,  7.5,  3.2,  0.0])

# Snowpack & operational targets
BASE_DEPTH_M_DEFAULT = 0.35        # 35 cm compacted machine-snow base for Dec 15 opening
BASE_DEPTH_SWEEP_M = (0.30, 0.35, 0.40)
RESURFACE_FACTOR = 0.40            # seasonal top-up (+40% of base) for traffic & thaws
SNOW_DENSITY_KG_M3 = 420.0         # compacted machine snow density (kg/m3)
WATER_LOSS_FRAC = 0.10             # evaporation, sublimation & wind loss (10%, Hanzer et al.)
OPERATIONAL_DUTY_FACTOR = 0.75     # fraction of cold wet-bulb hours utilized in practice
PRE_OPENING_END_MD = (12, 15)      # 1 Nov - 15 Dec base-building campaign

# Hydraulic pumping parameters
RESERVOIR_ELEV_M = 1980.0          # main buffer pond elevation on Kok Zhailau bench
NOZZLE_PRESSURE_HEAD_M = 350.0     # ~35 bar operating line pressure at hydrants
PUMP_EFFICIENCY = 0.78             # multi-stage centrifugal pump + VFD efficiency

# Economic parameters (USD, Kazakhstan / international turnkey resort benchmarks)
ELEC_TARIFF_USD_KWH = (0.065, 0.080, 0.095)    # Almaty industrial tariff (~35-45 KZT/kWh)
WATER_SUPPLY_USD_M3 = (0.15, 0.30, 0.50)       # raw water intake, filtration & pumping prep
MAINT_LABOR_PER_GUN_SEASON_USD = 650.0         # seasonal nozzle/filter service & snowmaking crew

# Turnkey CAPEX unit ranges (USD): (low, base, high)
CAPEX_FAN_GUN_USD = (38_000, 43_000, 48_000)                 # automated tower fan gun + hydrant
CAPEX_LANCE_USD = (12_000, 14_500, 17_000)                   # automated snow lance + hydrant
CAPEX_PIPE_TRENCH_PER_KM_USD = (165_000, 205_000, 245_000)   # ductile iron water/air/power line
CAPEX_PUMP_STATION_PER_M3H_USD = (3_200, 3_900, 4_600)       # pump house, cooling towers, SCADA
CAPEX_RESERVOIR_PER_M3_USD = (24.0, 32.0, 40.0)              # lined high-altitude storage pond
RESERVOIR_BUFFER_SHARE = 0.45                                # pond stores 45% of base-campaign water


def gun_water_flow_m3h(tw_c: np.ndarray, kind: str) -> np.ndarray:
    """Instantaneous water throughput (m3/h) for a fan gun or snow lance at wet bulb `tw_c`."""
    tw = np.asarray(tw_c, dtype="float64")
    if kind == "fan":
        return np.interp(tw, FAN_TW_POINTS, FAN_FLOW_M3_H)
    if kind == "lance":
        return np.interp(tw, LANCE_TW_POINTS, LANCE_FLOW_M3_H)
    raise ValueError(f"Unknown snowmaker kind: {kind}")


def water_per_ha_m3(depth_m: float = BASE_DEPTH_M_DEFAULT) -> float:
    """Cubic metres of input water required per hectare for compacted depth `depth_m`."""
    swe_m = depth_m * (SNOW_DENSITY_KG_M3 / 1000.0)
    return (10_000.0 * swe_m) / (1.0 - WATER_LOSS_FRAC)


def pumping_kwh_per_m3(target_elev_m: float, reservoir_elev_m: float = RESERVOIR_ELEV_M) -> float:
    """Electrical energy (kWh) to pressurize and lift 1 m3 of water to `target_elev_m`."""
    static_lift_m = max(0.0, target_elev_m - reservoir_elev_m)
    total_head_m = NOZZLE_PRESSURE_HEAD_M + static_lift_m
    return (1000.0 * 9.80665 * total_head_m) / (3.6e6 * PUMP_EFFICIENCY)


def pre_opening_capacity_per_gun(hourly: pd.DataFrame, cell_m: float,
                                 elev_m: float, offset_c: float = 0.0) -> dict:
    """Cumulative water-to-snow conversion (m3 water) of 1 gun during 1 Nov - 15 Dec."""
    df = weather.at_elevation(hourly, elev_m, cell_m, LAPSE_RATE_C_PER_KM, offset_c=offset_c)
    mo = df["time"].dt.month
    dy = df["time"].dt.day
    in_win = (mo == 11) | ((mo == 12) & (dy <= PRE_OPENING_END_MD[1]))
    sub = df[in_win].copy()

    seasons = []
    for ts in sub["time"]:
        d_iso = ts.date().isoformat()
        s_found = None
        for sname, (s0, s1) in SEASONS.items():
            if s0 <= d_iso <= s1:
                s_found = sname
                break
        seasons.append(s_found)
    sub["season"] = seasons
    sub = sub[sub["season"].notna()]

    fan_q = gun_water_flow_m3h(sub["wet_bulb_c"].values, "fan") * OPERATIONAL_DUTY_FACTOR
    lan_q = gun_water_flow_m3h(sub["wet_bulb_c"].values, "lance") * OPERATIONAL_DUTY_FACTOR
    sub["fan_m3"] = fan_q
    sub["lance_m3"] = lan_q
    sub["fan_on"] = (fan_q > 0).astype(float) * OPERATIONAL_DUTY_FACTOR
    sub["lance_on"] = (lan_q > 0).astype(float) * OPERATIONAL_DUTY_FACTOR

    by_s = sub.groupby("season").agg(
        fan_m3=("fan_m3", "sum"),
        lance_m3=("lance_m3", "sum"),
        fan_run_h=("fan_on", "sum"),
        lance_run_h=("lance_on", "sum"),
        hours_tw_below_2=("wet_bulb_c", lambda s: int((s < -2.0).sum())),
        hours_tw_below_4=("wet_bulb_c", lambda s: int((s < -4.0).sum())),
    )
    return {
        "fan_m3_mean": float(by_s["fan_m3"].mean()),
        "fan_m3_worst": float(by_s["fan_m3"].min()),
        "lance_m3_mean": float(by_s["lance_m3"].mean()),
        "lance_m3_worst": float(by_s["lance_m3"].min()),
        "fan_run_h_mean": float(by_s["fan_run_h"].mean()),
        "lance_run_h_mean": float(by_s["lance_run_h"].mean()),
        "tw_below_2_h_mean": float(by_s["hours_tw_below_2"].mean()),
        "tw_below_4_h_mean": float(by_s["hours_tw_below_4"].mean()),
        "tw_below_4_h_worst": int(by_s["hours_tw_below_4"].min()),
    }


def in_published_70pct_blanket(row: pd.Series) -> bool:
    """Whether a full piste is included in the operator's blanket ~70% snowmaking envelope."""
    pid = row["piste_id"]
    diff = row["difficulty"]
    bot = float(row["bottom_elev_m"])
    if diff == "black":
        return False
    if diff in ("green", "blue"):
        return True
    return bot <= 2360.0 or pid in ("R1", "R2", "R3")


def fan_share_for_segment(elev_m: float, width_m: float, difficulty: str) -> float:
    """Fraction of segment length covered by fan guns vs fixed snow lances.

    Calibrated to commercial resort ratios (e.g. KTD's ~65-80 fan guns out of ~500
    total snowmakers: fan guns concentrated at warmer <2,000 m base aprons and
    wide merge zones; lances along the bulk of continuous runs).
    """
    if elev_m < 2000.0:
        return 0.38   # warmer lower valley & base aprons: marginal wet-bulb fan advantage
    if elev_m < 2400.0:
        return 0.24 if (width_m >= 40.0 or difficulty == "green") else 0.18
    return 0.20       # high-alpine ridges (only active in blanket 70%/100% scenarios)


def _empty_bucket() -> dict:
    return {
        "km": 0.0, "ha": 0.0,
        "fan_geom": 0.0, "lan_geom": 0.0,
        "fan": 0, "lan": 0, "boost": 0,
        "base_w": 0.0, "cap_worst": 0.0,
        "pump_kwh": 0.0, "gun_kwh": 0.0,
    }


def _accumulate_segment(b: dict, seg_len_3d: float, width_m: float, z_seg: float,
                        difficulty: str, w_per_ha_base: float, cap: dict) -> tuple[int, int]:
    """Add one ~100 m piste segment into bucket `b` and return `(nf_seg, nl_seg)`."""
    seg_ha = (seg_len_3d * width_m) / 1e4
    seg_w = seg_ha * w_per_ha_base
    f_share = fan_share_for_segment(z_seg, width_m, difficulty)
    b["km"] += seg_len_3d / 1000.0
    b["ha"] += seg_ha
    b["base_w"] += seg_w
    b["fan_geom"] += (seg_len_3d * f_share) / FAN_SPACING_M
    b["lan_geom"] += (seg_len_3d * (1.0 - f_share)) / LANCE_SPACING_M

    nf_seg = max(0, int(round(b["fan_geom"])) - (b["fan"] - b["boost"]))
    nl_seg = max(0, int(round(b["lan_geom"])) - b["lan"])

    prod_worst = nf_seg * cap["fan_m3_worst"] + nl_seg * cap["lance_m3_worst"]
    if prod_worst < seg_w and cap["fan_m3_worst"] > 0 and (nf_seg + nl_seg) > 0:
        extra = int(math.ceil((seg_w - prod_worst) / cap["fan_m3_worst"]))
        nf_seg += extra
        b["boost"] += extra
        prod_worst += extra * cap["fan_m3_worst"]

    prod_mean = nf_seg * cap["fan_m3_mean"] + nl_seg * cap["lance_m3_mean"]
    b["fan"] += nf_seg
    b["lan"] += nl_seg
    b["cap_worst"] += prod_worst
    b["pump_kwh"] += seg_w * pumping_kwh_per_m3(z_seg)
    util = min(1.0, seg_w / max(prod_mean, 1.0)) if prod_mean > 0 else 0.0
    b["gun_kwh"] += (nf_seg * cap["fan_run_h_mean"] * FAN_POWER_KW
                     + nl_seg * cap["lance_run_h_mean"] * LANCE_POWER_KW) * util
    return nf_seg, nl_seg


def _finalize_bucket(b: dict) -> None:
    """Guarantee at least 1 snowmaker if the bucket has non-trivial equipped length (>=150 m)."""
    if b["km"] >= 0.15 and (b["fan"] + b["lan"]) == 0:
        b["lan"] = 1


def size_piste_snowmakers(pistes_df: pd.DataFrame, pistes_gj: dict,
                          hourly: pd.DataFrame, cell_m: float,
                          dem: np.ndarray, grid,
                          base_depth_m: float = BASE_DEPTH_M_DEFAULT,
                          offset_c: float = 0.0) -> tuple[pd.DataFrame, dict]:
    """Compute segment-level (<2,200 m, <2,400 m EO target, 70% blanket, 100%) snowmaker counts."""
    tr_to_utm = Transformer.from_crs(CRS_WGS84, CRS_UTM, always_xy=True)
    tr_to_wgs = Transformer.from_crs(CRS_UTM, CRS_WGS84, always_xy=True)

    elev_bins = np.arange(1750.0, 3450.0, 50.0)
    cap_cache = {float(e): pre_opening_capacity_per_gun(hourly, cell_m, float(e), offset_c=offset_c)
                 for e in elev_bins}

    def _lookup_cap(z: float) -> dict:
        nearest = float(elev_bins[int(np.argmin(np.abs(elev_bins - z)))])
        return cap_cache[nearest]

    w_per_ha_base = water_per_ha_m3(base_depth_m)
    feat_by_id = {f["properties"]["piste_id"]: f for f in pistes_gj["features"]}

    rows = []
    gun_features = []

    for _, r in pistes_df.iterrows():
        pid = r["piste_id"]
        in_70 = in_published_70pct_blanket(r)
        feat = feat_by_id[pid]
        coords_wgs = np.asarray(feat["geometry"]["coordinates"])
        xs, ys = tr_to_utm.transform(coords_wgs[:, 0], coords_wgs[:, 1])
        line_utm = LineString(np.column_stack([xs, ys]))
        L_2d = float(line_utm.length)
        L_3d = float(r["length_km"]) * 1000.0
        scale_3d = L_3d / max(L_2d, 1.0)
        width_m = float(r["width_m"])

        # ~100 m sub-segments so the 2,400 m EO snowline cutoff is spatially exact
        n_seg = max(1, int(round(L_3d / 100.0)))
        s_edges_2d = np.linspace(0.0, L_2d, n_seg + 1)

        b_2200 = _empty_bucket()
        b_eo24 = _empty_bucket()
        b_full = _empty_bucket()
        tw4_worst_list = []
        eo_placements: list[tuple[float, str, float]] = []

        for i in range(n_seg):
            s0, s1 = float(s_edges_2d[i]), float(s_edges_2d[i + 1])
            smid = 0.5 * (s0 + s1)
            pt = line_utm.interpolate(smid)
            cc = int(np.clip((pt.x - grid.xmin) / grid.res, 0, grid.width - 1))
            rr = int(np.clip((grid.ymax - pt.y) / grid.res, 0, grid.height - 1))
            z_seg = float(dem[rr, cc])
            seg_len_3d = (s1 - s0) * scale_3d
            cap = _lookup_cap(z_seg)
            tw4_worst_list.append(cap["tw_below_4_h_worst"])

            _accumulate_segment(b_full, seg_len_3d, width_m, z_seg, r["difficulty"], w_per_ha_base, cap)
            if z_seg < SEVERE_THAW_SNOWLINE_M:
                _accumulate_segment(b_2200, seg_len_3d, width_m, z_seg, r["difficulty"], w_per_ha_base, cap)
            if z_seg < EO_PROBLEM_SNOWLINE_M:
                nf_eo, nl_eo = _accumulate_segment(
                    b_eo24, seg_len_3d, width_m, z_seg, r["difficulty"], w_per_ha_base, cap
                )
                n_tot_seg = nf_eo + nl_eo
                if n_tot_seg > 0:
                    kinds = (["fan_gun"] * nf_eo) + (["snow_lance"] * nl_eo)
                    if nf_eo > 0 and nl_eo > 0:
                        kinds = []
                        f_rem, l_rem = nf_eo, nl_eo
                        for k_idx in range(n_tot_seg):
                            if f_rem > 0 and (l_rem == 0 or (k_idx * nf_eo) // n_tot_seg < (nf_eo - f_rem + 1)):
                                kinds.append("fan_gun")
                                f_rem -= 1
                            else:
                                kinds.append("snow_lance")
                                l_rem -= 1
                    positions = np.linspace(s0 + 0.5 * (s1 - s0) / n_tot_seg,
                                            s1 - 0.5 * (s1 - s0) / n_tot_seg, n_tot_seg)
                    for pos_2d, k_name in zip(positions, kinds):
                        eo_placements.append((float(pos_2d), k_name, round(z_seg, 0)))

        for b in (b_2200, b_eo24, b_full):
            _finalize_bucket(b)

        # Finalize worst-season thermal capacity check at the piste-zone level as well
        if b_eo24["km"] > 0:
            cap_bot = _lookup_cap(float(r["bottom_elev_m"]))
            tot_prod_w = b_eo24["fan"] * cap_bot["fan_m3_worst"] + b_eo24["lan"] * cap_bot["lance_m3_worst"]
            if tot_prod_w < b_eo24["base_w"] and cap_bot["fan_m3_worst"] > 0:
                extra = int(math.ceil((b_eo24["base_w"] - tot_prod_w) / cap_bot["fan_m3_worst"]))
                b_eo24["fan"] += extra
                b_eo24["boost"] += extra
                tot_prod_w += extra * cap_bot["fan_m3_worst"]
            b_eo24["cap_worst"] = max(b_eo24["cap_worst"], tot_prod_w)

        eo_active = b_eo24["km"] >= 0.10 and (b_eo24["fan"] + b_eo24["lan"]) > 0
        bot_m, top_m = float(r["bottom_elev_m"]), float(r["top_elev_m"])
        if not eo_active:
            zone_tier = "Natural Snow (>2,400 m snow-sure)"
            rationale = f"100% above 2,400 m ({int(bot_m)}-{int(top_m)} m); {r['natural_snow_span_days']:.0f} d natural snow"
        elif top_m <= EO_PROBLEM_SNOWLINE_M + 30.0:
            zone_tier = "EO Problem Zone: Full Run (<2,400 m)"
            rationale = "Entire run sits in <2,400 m thaw/warm-winter deficit zone"
        else:
            zone_tier = "EO Problem Zone: Lower Segment Only (<2,400 m)"
            rationale = f"Pipe stops at 2,400 m snowline ({b_eo24['km']:.2f} of {r['length_km']:.2f} km equipped)"

        for g_idx, (pos_2d, k_name, z_g) in enumerate(eo_placements, start=1):
            gpt = line_utm.interpolate(pos_2d)
            glon, glat = tr_to_wgs.transform(gpt.x, gpt.y)
            gun_features.append({
                "type": "Feature",
                "properties": {
                    "gun_id": f"{pid}-{g_idx:03d}",
                    "piste_id": pid,
                    "piste_name": r["name"],
                    "sector": r["sector"],
                    "difficulty": r["difficulty"],
                    "snowmaker_type": k_name,
                    "elevation_m": z_g,
                    "tier": zone_tier,
                },
                "geometry": mapping(Point(glon, glat)),
            })

        def _seas_mwh(b: dict) -> float:
            return ((b["pump_kwh"] + b["gun_kwh"]) * (1.0 + RESURFACE_FACTOR)) / 1000.0

        eo_base_w = b_eo24["base_w"]
        eo_seas_w = eo_base_w * (1.0 + RESURFACE_FACTOR)
        eo_seas_snow = eo_seas_w * (1.0 - WATER_LOSS_FRAC) * (1000.0 / SNOW_DENSITY_KG_M3)
        eo_tot_guns = b_eo24["fan"] + b_eo24["lan"]

        full_base_w = b_full["base_w"]
        full_seas_w = full_base_w * (1.0 + RESURFACE_FACTOR)

        rows.append({
            "piste_id": pid,
            "name": r["name"],
            "sector": r["sector"],
            "difficulty": r["difficulty"],
            "tier": zone_tier,
            "equipped_in_eo_plan": eo_active,
            "equipped_in_70pct_blanket": in_70,
            "rationale": rationale,
            "length_km": r["length_km"],
            "eo_equipped_km": round(b_eo24["km"], 2),
            "width_m": width_m,
            "area_ha": r["area_ha"],
            "eo_equipped_area_ha": round(b_eo24["ha"], 2),
            "bottom_elev_m": r["bottom_elev_m"],
            "top_elev_m": r["top_elev_m"],
            "march_snow_freq": r["march_snow_freq"],
            "natural_snow_span_days": r["natural_snow_span_days"],
            "preopen_tw_below_4C_h_worst": int(min(tw4_worst_list)),
            # EO <2,400 m targeted counts (recommended)
            "fan_guns_equipped": b_eo24["fan"],
            "snow_lances_equipped": b_eo24["lan"],
            "total_snowmakers_equipped": eo_tot_guns,
            "thermal_booster_fans": b_eo24["boost"],
            "snowmakers_per_equipped_km": round(eo_tot_guns / max(b_eo24["km"], 0.1), 1) if eo_active else 0.0,
            "base_water_m3": round(eo_base_w, 0),
            "preopen_worst_capacity_m3": round(b_eo24["cap_worst"], 0),
            "preopen_capacity_margin_pct": round(100.0 * (b_eo24["cap_worst"] / max(eo_base_w, 1.0) - 1.0), 1) if eo_active else 0.0,
            "season_water_m3": round(eo_seas_w, 0),
            "season_machine_snow_m3": round(eo_seas_snow, 0),
            "season_energy_mwh": round(_seas_mwh(b_eo24), 1),
            "connected_gun_power_kw": round(b_eo24["fan"] * FAN_POWER_KW + b_eo24["lan"] * LANCE_POWER_KW, 0),
            # Severe <2,200 m core & Full-piste columns for scenario comparison
            "core2200_km": round(b_2200["km"], 2),
            "core2200_ha": round(b_2200["ha"], 2),
            "core2200_fan": b_2200["fan"],
            "core2200_lan": b_2200["lan"],
            "core2200_base_w": round(b_2200["base_w"], 0),
            "core2200_mwh": round(_seas_mwh(b_2200), 1),
            "full_fan": b_full["fan"],
            "full_lan": b_full["lan"],
            "full_base_w": round(full_base_w, 0),
            "full_seas_w": round(full_seas_w, 0),
            "full_mwh": round(_seas_mwh(b_full), 1),
        })

    df = pd.DataFrame(rows)
    guns_gj = {
        "type": "FeatureCollection",
        "name": "potential_snowmaker_placements",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": gun_features,
    }
    return df, guns_gj


def build_economics_scenarios(sized_df: pd.DataFrame) -> pd.DataFrame:
    """Compare EO problem-zone targeting (<2,200 m & <2,400 m) against the blanket 70% (~500-gun) & 100% plans."""
    tot_km = float(sized_df["length_km"].sum())

    s_2200 = sized_df[sized_df["core2200_km"] >= 0.10]
    s_eo24 = sized_df[sized_df["equipped_in_eo_plan"]]
    s_70 = sized_df[sized_df["equipped_in_70pct_blanket"]]

    specs = [
        ("Scenario A — Acute Thaw Core Only (<2,200 m segments)",
         len(s_2200), float(s_2200["core2200_km"].sum()), float(s_2200["core2200_ha"].sum()),
         int(s_2200["core2200_fan"].sum()), int(s_2200["core2200_lan"].sum()),
         float(s_2200["core2200_base_w"].sum()), float(s_2200["core2200_mwh"].sum())),

        ("Scenario B — EO Problem-Zone Target (<2,400 m segments, Recommended)",
         len(s_eo24), float(s_eo24["eo_equipped_km"].sum()), float(s_eo24["eo_equipped_area_ha"].sum()),
         int(s_eo24["fan_guns_equipped"].sum()), int(s_eo24["snow_lances_equipped"].sum()),
         float(s_eo24["base_water_m3"].sum()), float(s_eo24["season_energy_mwh"].sum())),

        ("Scenario C — Published 70% Masterplan Blanket (~500-gun KTD Benchmark)",
         len(s_70), float(s_70["length_km"].sum()), float(s_70["area_ha"].sum()),
         int(s_70["full_fan"].sum()), int(s_70["full_lan"].sum()),
         float(s_70["full_base_w"].sum()), float(s_70["full_mwh"].sum())),

        ("Scenario D — 100% Full-Mountain Coverage (All 22 Pistes to 3,418 m)",
         len(sized_df), float(sized_df["length_km"].sum()), float(sized_df["area_ha"].sum()),
         int(sized_df["full_fan"].sum()), int(sized_df["full_lan"].sum()),
         float(sized_df["full_base_w"].sum()), float(sized_df["full_mwh"].sum())),
    ]

    rows = []
    for label, n_pistes, km, ha, n_fan, n_lan, base_w, seas_mwh in specs:
        n_tot = n_fan + n_lan
        seas_w = base_w * (1.0 + RESURFACE_FACTOR)
        seas_snow = seas_w * (1.0 - WATER_LOSS_FRAC) * (1000.0 / SNOW_DENSITY_KG_M3)

        fleet_flow_m6 = (n_fan * float(gun_water_flow_m3h(-6.0, "fan"))
                         + n_lan * float(gun_water_flow_m3h(-6.0, "lance")))
        blitz_hours_m6 = round(base_w / max(fleet_flow_m6, 1.0), 0)

        pond_m3 = round(base_w * RESERVOIR_BUFFER_SHARE, -2)
        peak_pump_m3h = round(base_w / 140.0, 0)

        capex_vals = []
        for idx in range(3):
            c_guns = n_fan * CAPEX_FAN_GUN_USD[idx] + n_lan * CAPEX_LANCE_USD[idx]
            c_pipe = km * CAPEX_PIPE_TRENCH_PER_KM_USD[idx]
            c_pump = peak_pump_m3h * CAPEX_PUMP_STATION_PER_M3H_USD[idx]
            c_pond = pond_m3 * CAPEX_RESERVOIR_PER_M3_USD[idx]
            capex_vals.append((c_guns + c_pipe + c_pump + c_pond) / 1e6)

        opex_vals = []
        elec_base_kusd = (seas_mwh * 1000.0 * ELEC_TARIFF_USD_KWH[1]) / 1e3
        for idx in range(3):
            o_elec = seas_mwh * 1000.0 * ELEC_TARIFF_USD_KWH[idx]
            o_wat = seas_w * WATER_SUPPLY_USD_M3[idx]
            o_maint = n_tot * MAINT_LABOR_PER_GUN_SEASON_USD * (0.85 + 0.15 * idx)
            opex_vals.append((o_elec + o_wat + o_maint) / 1e3)

        rows.append({
            "scenario": label,
            "pistes_touched": int(n_pistes),
            "equipped_km": round(km, 2),
            "network_share_pct": round(100.0 * km / tot_km, 1),
            "equipped_area_ha": round(ha, 1),
            "fan_guns": n_fan,
            "snow_lances": n_lan,
            "total_snowmakers": n_tot,
            "mean_snowmakers_per_km": round(n_tot / max(km, 0.1), 1),
            "blitz_base_hours_at_minus6C": int(blitz_hours_m6),
            "base_opening_water_m3": int(round(base_w)),
            "seasonal_water_m3": int(round(seas_w)),
            "seasonal_machine_snow_m3": int(round(seas_snow)),
            "recommended_reservoir_m3": int(pond_m3),
            "peak_pumping_m3_h": int(peak_pump_m3h),
            "seasonal_energy_mwh": round(seas_mwh, 0),
            "electricity_opex_base_kusd": round(elec_base_kusd, 1),
            "capex_low_musd": round(capex_vals[0], 2),
            "capex_base_musd": round(capex_vals[1], 2),
            "capex_high_musd": round(capex_vals[2], 2),
            "seasonal_opex_low_kusd": round(opex_vals[0], 1),
            "seasonal_opex_base_kusd": round(opex_vals[1], 1),
            "seasonal_opex_high_kusd": round(opex_vals[2], 1),
        })
    return pd.DataFrame(rows)


def build_sensitivity_sweep(pistes_df: pd.DataFrame, pistes_gj: dict,
                            hourly: pd.DataFrame, cell_m: float,
                            dem: np.ndarray, grid) -> pd.DataFrame:
    """Sweep EO <2,400 m snowmaker counts & water demand across +/-2 C lapse error and target depths."""
    rows = []
    for depth_m in BASE_DEPTH_SWEEP_M:
        for off_c in (-2.0, 0.0, 2.0):
            df_s, _ = size_piste_snowmakers(pistes_df, pistes_gj, hourly, cell_m, dem, grid,
                                            base_depth_m=depth_m, offset_c=off_c)
            eq = df_s[df_s["equipped_in_eo_plan"]]
            rows.append({
                "target_base_depth_cm": int(round(depth_m * 100)),
                "temperature_offset_C": off_c,
                "equipped_km": round(float(eq["eo_equipped_km"].sum()), 2),
                "fan_guns": int(eq["fan_guns_equipped"].sum()),
                "snow_lances": int(eq["snow_lances_equipped"].sum()),
                "total_snowmakers": int(eq["total_snowmakers_equipped"].sum()),
                "thermal_booster_fans": int(eq["thermal_booster_fans"].sum()),
                "base_water_m3": int(round(float(eq["base_water_m3"].sum()))),
                "seasonal_water_m3": int(round(float(eq["season_water_m3"].sum()))),
                "seasonal_energy_mwh": round(float(eq["season_energy_mwh"].sum()), 0),
            })
    return pd.DataFrame(rows)
