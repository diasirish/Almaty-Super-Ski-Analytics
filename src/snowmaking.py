"""Snowmaker fleet sizing, spatial placement, wet-bulb capacity, and economics.

Combines the terrain-routed piste corridors (`pistes.py`) with the 4-season
Sentinel-2 snow record and 30,648-hour ERA5-Land wet-bulb temperature record
to answer three engineering & economic questions:
  1. Which slopes require artificial snowmaking (and why)?
  2. How many snowmakers (fixed lances + fan guns) must be installed on each
     slope, accounting for BOTH hydraulic/geometric spacing AND pre-opening
     (1 Nov - 15 Dec) thermodynamic production capacity?
  3. What water storage, electrical power, CAPEX, and seasonal OPEX does that
     snowmaking system require under Almaty mountain conditions?
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from pyproj import Transformer
from shapely.geometry import LineString, Point, mapping

import weather
from config import CRS_UTM, CRS_WGS84, LAPSE_RATE_C_PER_KM, SEASONS

# ---------------------------------------------------------------------------
# Sourced engineering & economic parameters (carried as explicit constants/ranges)
# ---------------------------------------------------------------------------

# Hardware specifications representative of modern automated systems
# (e.g., TechnoAlpin TL-series lances and TF10/TR10 tower fan guns).
LANCE_SPACING_M = 32.0             # standard single-edge spacing along 30-35 m runs
FAN_SPACING_M = 55.0               # standard spacing for wide/base/wind-exposed runs
LANCE_POWER_KW = 4.0               # on-gun air/nucleator & control power
FAN_POWER_KW = 22.0                # fan motor + onboard compressor + valve heating

# Piecewise linear water throughput (m3 water / hour) vs wet-bulb temperature (C).
# Machine snow volume = water_m3 * (1 - WATER_LOSS_FRAC) * (1000 / SNOW_DENSITY_KG_M3).
LANCE_TW_POINTS = np.array([-15.0, -10.0, -7.0, -4.0, -2.5, -2.49])
LANCE_FLOW_M3_H = np.array([  6.0,   6.0,  4.5,  2.4,  1.2,  0.0])

FAN_TW_POINTS = np.array([-15.0, -10.0, -7.0, -4.0, -2.0, -1.99])
FAN_FLOW_M3_H = np.array([ 20.0,  20.0, 14.5,  7.5,  3.2,  0.0])

# Snowpack & operational targets
BASE_DEPTH_M_DEFAULT = 0.35        # 35 cm compacted machine-snow base for opening
BASE_DEPTH_SWEEP_M = (0.30, 0.35, 0.40)
RESURFACE_FACTOR = 0.40            # seasonal top-up (+40% of base) for traffic & thaws
SNOW_DENSITY_KG_M3 = 420.0         # compacted machine snow density (kg/m3)
WATER_LOSS_FRAC = 0.10             # evaporation, sublimation & wind loss (10%, Hanzer et al.)
OPERATIONAL_DUTY_FACTOR = 0.75     # fraction of cold wet-bulb hours utilized in practice
PRE_OPENING_START_MD = (11, 1)     # 1 November start of base-building campaign
PRE_OPENING_END_MD = (12, 15)      # 15 December target commercial opening

# Hydraulic pumping parameters
RESERVOIR_ELEV_M = 1980.0          # assumed main buffer pond elevation on Kok Zhailau bench
NOZZLE_PRESSURE_HEAD_M = 350.0     # ~35 bar operating line pressure at hydrants
PUMP_EFFICIENCY = 0.78             # multi-stage centrifugal pump + VFD efficiency

# Economic parameters (USD, Kazakhstan / international turnkey resort benchmarks)
# Electricity: Almaty commercial/industrial tariff ~35-45 KZT/kWh (~$0.07-$0.09/kWh)
ELEC_TARIFF_USD_KWH = (0.065, 0.080, 0.095)    # (low, base, high)
WATER_SUPPLY_USD_M3 = (0.15, 0.30, 0.50)       # raw water abstraction, treatment & intake
MAINT_LABOR_PER_GUN_SEASON_USD = 650.0         # seasonal nozzle/filter service & snowmaking crew

# Turnkey CAPEX unit ranges (USD): (low, base, high)
CAPEX_FAN_GUN_USD = (38_000, 43_000, 48_000)          # automated tower fan gun + hydrant
CAPEX_LANCE_USD = (12_000, 14_500, 17_000)            # automated snow lance + hydrant
CAPEX_PIPE_TRENCH_PER_KM_USD = (165_000, 205_000, 245_000)  # ductile iron water/air/power line
CAPEX_PUMP_STATION_PER_M3H_USD = (3_200, 3_900, 4_600)      # pump house, cooling towers, SCADA
CAPEX_RESERVOIR_PER_M3_USD = (24.0, 32.0, 40.0)             # lined high-altitude storage pond
RESERVOIR_BUFFER_SHARE = 0.45                               # pond stores 45% of base-campaign water


def gun_water_flow_m3h(tw_c: np.ndarray, kind: str) -> np.ndarray:
    """Instantaneous water throughput (m3/h) for a fan gun or snow lance at wet bulb `tw_c`."""
    tw = np.asarray(tw_c, dtype="float64")
    if kind == "fan":
        return np.interp(tw, FAN_TW_POINTS, FAN_FLOW_M3_H)
    elif kind == "lance":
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
    # E = rho * g * H / (3.6e6 * eta)
    return (1000.0 * 9.80665 * total_head_m) / (3.6e6 * PUMP_EFFICIENCY)


def pre_opening_capacity_per_gun(hourly: pd.DataFrame, cell_m: float,
                                 elev_m: float, offset_c: float = 0.0) -> dict:
    """Cumulative water-to-snow conversion (m3 water) of 1 gun during 1 Nov - 15 Dec."""
    df = weather.at_elevation(hourly, elev_m, cell_m, LAPSE_RATE_C_PER_KM, offset_c=offset_c)
    mo = df["time"].dt.month
    dy = df["time"].dt.day
    in_win = (mo == 11) | ((mo == 12) & (dy <= PRE_OPENING_END_MD[1]))
    sub = df[in_win].copy()

    # Assign winter season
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


def classify_snowmaking_tier(row: pd.Series) -> tuple[str, bool, str]:
    """Assign each piste to a snowmaking priority tier anchored to EO snow persistence.

    Tier 1 - Base & Beginner Critical: all Green runs + runs terminating <= 1,950 m.
    Tier 2 - Mid-Mountain Core Cruisers: main Blue/Red cruisers connecting Three Brothers
             and the lower Kumbel basin into the main network (~70% masterplan target).
    Tier 3 - High-Alpine Natural Reserve: high-altitude (>2,360 m) runs & expert chutes
             where 4-season Sentinel-2 shows >=167-day natural snow cover.
    """
    pid = row["piste_id"]
    diff = row["difficulty"]
    bot = float(row["bottom_elev_m"])
    span = float(row["natural_snow_span_days"] or 0.0)

    if diff == "green" or bot <= 1950.0:
        if diff == "black":
            # K2 drops to 1,940 m north gorge; expert steep chute kept natural in 70% plan
            return ("Tier 3: High-Alpine / Steep Natural", False,
                    "Steep north-aspect expert wall; kept natural outside 70% core")
        return ("Tier 1: Base & Beginner Critical", True,
                "Low elevation (<1,950 m) or beginner bench; high thaw exposure")

    if diff in ("blue", "red") and (bot < 2370.0 or pid == "B7"):
        if pid in ("R5", "B6"):
            return ("Tier 3: High-Alpine / Steep Natural", False,
                    f"High alpine ({int(bot)}-{int(row['top_elev_m'])} m); {span:.0f} d natural snow")
        return ("Tier 2: Core Mid-Mountain Cruiser", True,
                "Primary commercial cruiser guaranteeing Dec 15 upper-lower connectivity")

    return ("Tier 3: High-Alpine / Steep Natural", False,
            f"High alpine / expert ({int(bot)}-{int(row['top_elev_m'])} m); {span:.0f} d natural snow")


def fan_share_for_segment(elev_m: float, width_m: float, difficulty: str) -> float:
    """Fraction of segment length covered by fan guns vs fixed snow lances."""
    if elev_m < 2000.0:
        return 0.60   # warmer base zone: marginal wet-bulb advantage of fan nucleators
    if elev_m > 2650.0:
        return 0.55   # exposed upper ridges: wind-throw control
    if width_m >= 40.0 or difficulty == "blue":
        return 0.40   # wide 40 m cruisers: fan guns at broad pitches + lances on straightaways
    return 0.25       # 35 m sheltered slopes: lance-dominated


def size_piste_snowmakers(pistes_df: pd.DataFrame, pistes_gj: dict,
                          hourly: pd.DataFrame, cell_m: float,
                          dem: np.ndarray, grid,
                          base_depth_m: float = BASE_DEPTH_M_DEFAULT,
                          offset_c: float = 0.0) -> tuple[pd.DataFrame, dict]:
    """Compute exact fan-gun & lance counts, spatial points, water, and power per piste."""
    tr_to_utm = Transformer.from_crs(CRS_WGS84, CRS_UTM, always_xy=True)
    tr_to_wgs = Transformer.from_crs(CRS_UTM, CRS_WGS84, always_xy=True)

    # Pre-cache wet-bulb gun capacities at 50 m elevation steps for speed and exactness
    elev_bins = np.arange(1750.0, 3350.0, 50.0)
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
        tier, equipped_70pct, rationale = classify_snowmaking_tier(r)
        feat = feat_by_id[pid]
        coords_wgs = np.asarray(feat["geometry"]["coordinates"])
        xs, ys = tr_to_utm.transform(coords_wgs[:, 0], coords_wgs[:, 1])
        line_utm = LineString(np.column_stack([xs, ys]))
        L_2d = float(line_utm.length)
        L_3d = float(r["length_km"]) * 1000.0
        scale_3d = L_3d / max(L_2d, 1.0)
        width_m = float(r["width_m"])

        # Discretize piste into ~200 m sub-segments to account for elevation change along run
        n_seg = max(1, int(round(L_3d / 200.0)))
        s_edges_2d = np.linspace(0.0, L_2d, n_seg + 1)

        fan_geom_total = 0.0
        lan_geom_total = 0.0
        fan_final_total = 0
        lan_final_total = 0
        thermal_boost_fans = 0
        cap_worst_m3 = 0.0
        cap_mean_m3 = 0.0
        tw4_worst_list = []
        pumping_kwh_base = 0.0
        gun_elec_kwh_base = 0.0

        seg_placements: list[tuple[float, str, float]] = []  # (dist_2d, kind, elev_m)

        for i in range(n_seg):
            s0, s1 = float(s_edges_2d[i]), float(s_edges_2d[i + 1])
            smid = 0.5 * (s0 + s1)
            pt = line_utm.interpolate(smid)
            cc = int(np.clip((pt.x - grid.xmin) / grid.res, 0, grid.width - 1))
            rr = int(np.clip((grid.ymax - pt.y) / grid.res, 0, grid.height - 1))
            z_seg = float(dem[rr, cc])

            seg_len_3d = (s1 - s0) * scale_3d
            seg_ha = (seg_len_3d * width_m) / 1e4
            seg_water_need = seg_ha * w_per_ha_base

            f_share = fan_share_for_segment(z_seg, width_m, r["difficulty"])
            nf_f = (seg_len_3d * f_share) / FAN_SPACING_M
            nl_f = (seg_len_3d * (1.0 - f_share)) / LANCE_SPACING_M
            fan_geom_total += nf_f
            lan_geom_total += nl_f

            cap = _lookup_cap(z_seg)
            tw4_worst_list.append(cap["tw_below_4_h_worst"])

            # Integer guns for this sub-segment using error-diffusion rounding across segments
            nf_target = int(round(fan_geom_total)) - (fan_final_total - thermal_boost_fans)
            nl_target = int(round(lan_geom_total)) - lan_final_total
            nf_seg = max(0, nf_target)
            nl_seg = max(0, nl_target)
            if nf_seg + nl_seg == 0:
                nl_seg = 1

            # Thermal capacity check against WORST of 4 historical pre-opening windows (1 Nov-15 Dec)
            prod_worst = nf_seg * cap["fan_m3_worst"] + nl_seg * cap["lance_m3_worst"]
            extra_fans = 0
            if prod_worst < seg_water_need and cap["fan_m3_worst"] > 0:
                deficit = seg_water_need - prod_worst
                extra_fans = int(math.ceil(deficit / cap["fan_m3_worst"]))
                nf_seg += extra_fans
                thermal_boost_fans += extra_fans
                prod_worst += extra_fans * cap["fan_m3_worst"]

            prod_mean = nf_seg * cap["fan_m3_mean"] + nl_seg * cap["lance_m3_mean"]
            cap_worst_m3 += prod_worst
            cap_mean_m3 += prod_mean
            fan_final_total += nf_seg
            lan_final_total += nl_seg

            # Energy for base-building water on this segment
            pumping_kwh_base += seg_water_need * pumping_kwh_per_m3(z_seg)
            # Runtime hours needed to deliver seg_water_need in mean season
            util_ratio = min(1.0, seg_water_need / max(prod_mean, 1.0))
            fan_h = nf_seg * cap["fan_run_h_mean"] * util_ratio
            lan_h = nl_seg * cap["lance_run_h_mean"] * util_ratio
            gun_elec_kwh_base += fan_h * FAN_POWER_KW + lan_h * LANCE_POWER_KW

            # Record spatial positions along segment for QGIS layer (if equipped in 70% plan)
            n_tot_seg = nf_seg + nl_seg
            if equipped_70pct and n_tot_seg > 0:
                # Interleave fan guns and lances evenly along [s0, s1]
                kinds = (["fan_gun"] * nf_seg) + (["snow_lance"] * nl_seg)
                if nf_seg > 0 and nl_seg > 0:
                    # Spread fan guns evenly among lances
                    kinds = []
                    f_rem, l_rem = nf_seg, nl_seg
                    for k_idx in range(n_tot_seg):
                        if f_rem > 0 and (l_rem == 0 or (k_idx * nf_seg) // n_tot_seg < (nf_seg - f_rem + 1)):
                            kinds.append("fan_gun")
                            f_rem -= 1
                        else:
                            kinds.append("snow_lance")
                            l_rem -= 1
                positions = np.linspace(s0 + 0.5 * (s1 - s0) / n_tot_seg,
                                        s1 - 0.5 * (s1 - s0) / n_tot_seg, n_tot_seg)
                for pos_2d, k_name in zip(positions, kinds):
                    seg_placements.append((float(pos_2d), k_name, round(z_seg, 0)))

        base_water_m3 = float(r["area_ha"]) * w_per_ha_base
        season_water_m3 = base_water_m3 * (1.0 + RESURFACE_FACTOR)
        season_snow_m3 = season_water_m3 * (1.0 - WATER_LOSS_FRAC) * (1000.0 / SNOW_DENSITY_KG_M3)
        season_energy_mwh = ((pumping_kwh_base + gun_elec_kwh_base) * (1.0 + RESURFACE_FACTOR)) / 1000.0
        connected_gun_kw = fan_final_total * FAN_POWER_KW + lan_final_total * LANCE_POWER_KW

        if equipped_70pct:
            for g_idx, (pos_2d, k_name, z_g) in enumerate(seg_placements, start=1):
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
                        "tier": tier,
                    },
                    "geometry": mapping(Point(glon, glat)),
                })

        rows.append({
            "piste_id": pid,
            "name": r["name"],
            "sector": r["sector"],
            "difficulty": r["difficulty"],
            "tier": tier,
            "equipped_in_70pct_plan": equipped_70pct,
            "rationale": rationale,
            "length_km": r["length_km"],
            "width_m": width_m,
            "area_ha": r["area_ha"],
            "bottom_elev_m": r["bottom_elev_m"],
            "top_elev_m": r["top_elev_m"],
            "march_snow_freq": r["march_snow_freq"],
            "natural_snow_span_days": r["natural_snow_span_days"],
            "preopen_tw_below_4C_h_worst": int(min(tw4_worst_list)),
            "fan_guns_full": fan_final_total,
            "snow_lances_full": lan_final_total,
            "total_snowmakers_full": fan_final_total + lan_final_total,
            "thermal_booster_fans": thermal_boost_fans,
            "fan_guns_equipped": fan_final_total if equipped_70pct else 0,
            "snow_lances_equipped": lan_final_total if equipped_70pct else 0,
            "total_snowmakers_equipped": (fan_final_total + lan_final_total) if equipped_70pct else 0,
            "snowmakers_per_km": round((fan_final_total + lan_final_total) / max(float(r["length_km"]), 0.1), 1),
            "base_water_m3": round(base_water_m3, 0),
            "preopen_worst_capacity_m3": round(cap_worst_m3, 0),
            "preopen_capacity_margin_pct": round(100.0 * (cap_worst_m3 / max(base_water_m3, 1.0) - 1.0), 1),
            "season_water_m3": round(season_water_m3, 0),
            "season_machine_snow_m3": round(season_snow_m3, 0),
            "season_energy_mwh": round(season_energy_mwh, 1),
            "connected_gun_power_kw": round(connected_gun_kw, 0),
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
    """Compare three investment envelopes: Tier 1 Minimum, 70% Masterplan Target, and 100% Full."""
    tot_km = float(sized_df["length_km"].sum())
    scenarios = [
        ("Scenario A — Minimum Base & Beginner Opening (Tier 1)",
         sized_df[sized_df["tier"].str.startswith("Tier 1")], False),
        ("Scenario B1 — 70% Target, Staged Mobile-Fan Fleet (Tiers 1 + 2)",
         sized_df[sized_df["equipped_in_70pct_plan"]], True),
        ("Scenario B2 — 70% Target, Full Automated Fixed Fleet (Tiers 1 + 2)",
         sized_df[sized_df["equipped_in_70pct_plan"]], False),
        ("Scenario C — 100% Full-Mountain Coverage (Tiers 1 + 2 + 3)",
         sized_df, False),
    ]
    rows = []
    for label, sub, staged_mobile in scenarios:
        km = float(sub["length_km"].sum())
        ha = float(sub["area_ha"].sum())
        n_fan_hydrants = int(sub["fan_guns_full"].sum())
        # Staged mobile option: install all fan hydrants/pits (~$6k each), buy 50% mobile fan guns
        n_fan = int(math.ceil(0.50 * n_fan_hydrants)) if staged_mobile else n_fan_hydrants
        extra_hydrants = n_fan_hydrants - n_fan
        n_lan = int(sub["snow_lances_full"].sum())
        n_tot = n_fan + n_lan
        n_positions = n_fan_hydrants + n_lan
        base_w = float(sub["base_water_m3"].sum())
        seas_w = float(sub["season_water_m3"].sum())
        seas_snow = float(sub["season_machine_snow_m3"].sum())
        seas_mwh = float(sub["season_energy_mwh"].sum())

        # Simultaneous fleet water rate at Tw = -6 C (fan ~12.2 m3/h, lance ~3.8 m3/h)
        fleet_flow_m6 = n_fan * float(gun_water_flow_m3h(-6.0, "fan")) + n_lan * float(gun_water_flow_m3h(-6.0, "lance"))
        blitz_hours_m6 = round(base_w / max(fleet_flow_m6, 1.0), 0)

        # Reservoir sized to 45% of base-campaign water (assuming creek recharge over 45 days)
        pond_m3 = round(base_w * RESERVOIR_BUFFER_SHARE, -2)
        # Peak pumping throughput: sized for ~140-180 h campaign
        peak_pump_m3h = round(base_w / (200.0 if staged_mobile else 140.0), 0)

        capex_vals = []
        for idx in range(3):  # low, base, high
            # Mobile fan gun costs ~15% less than tower-mounted gun; extra hydrant pit ~$6k
            fan_unit = CAPEX_FAN_GUN_USD[idx] * (0.86 if staged_mobile else 1.0)
            c_guns = n_fan * fan_unit + extra_hydrants * 6_000 + n_lan * CAPEX_LANCE_USD[idx]
            c_pipe = km * CAPEX_PIPE_TRENCH_PER_KM_USD[idx]
            c_pump = peak_pump_m3h * CAPEX_PUMP_STATION_PER_M3H_USD[idx]
            c_pond = pond_m3 * CAPEX_RESERVOIR_PER_M3_USD[idx]
            capex_vals.append((c_guns + c_pipe + c_pump + c_pond) / 1e6)

        opex_vals = []
        elec_base_kusd = (seas_mwh * 1000.0 * ELEC_TARIFF_USD_KWH[1]) / 1e3
        for idx in range(3):
            o_elec = seas_mwh * 1000.0 * ELEC_TARIFF_USD_KWH[idx]
            o_wat = seas_w * WATER_SUPPLY_USD_M3[idx]
            # Mobile rotation requires slightly more crew hours per gun (+20%)
            crew_mult = 1.20 if staged_mobile else 1.0
            o_maint = n_tot * MAINT_LABOR_PER_GUN_SEASON_USD * crew_mult * (0.85 + 0.15 * idx)
            opex_vals.append((o_elec + o_wat + o_maint) / 1e3)

        rows.append({
            "scenario": label,
            "pistes_equipped": int(len(sub)),
            "equipped_km": round(km, 2),
            "network_share_pct": round(100.0 * km / tot_km, 1),
            "equipped_area_ha": round(ha, 1),
            "hydrant_positions": n_positions,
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
    """Sweep snowmaker counts & water demand across +/-2 C lapse/climate error and target depths."""
    rows = []
    for depth_m in BASE_DEPTH_SWEEP_M:
        for off_c in (-2.0, 0.0, 2.0):
            df_s, _ = size_piste_snowmakers(pistes_df, pistes_gj, hourly, cell_m, dem, grid,
                                            base_depth_m=depth_m, offset_c=off_c)
            eq = df_s[df_s["equipped_in_70pct_plan"]]
            rows.append({
                "target_base_depth_cm": int(round(depth_m * 100)),
                "temperature_offset_C": off_c,
                "equipped_km": round(float(eq["length_km"].sum()), 2),
                "fan_guns": int(eq["fan_guns_equipped"].sum()),
                "snow_lances": int(eq["snow_lances_equipped"].sum()),
                "total_snowmakers": int(eq["total_snowmakers_equipped"].sum()),
                "thermal_booster_fans": int(eq["thermal_booster_fans"].sum()),
                "base_water_m3": int(round(float(eq["base_water_m3"].sum()))),
                "seasonal_water_m3": int(round(float(eq["season_water_m3"].sum()))),
                "seasonal_energy_mwh": round(float(eq["season_energy_mwh"].sum()), 0),
            })
    return pd.DataFrame(rows)
