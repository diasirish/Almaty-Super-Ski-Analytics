"""Terrain-routed potential ski piste network inside the operating boundary.

Routes continuous downhill piste corridors across the 30 m Copernicus DEM using
an anisotropic 16-neighbour shortest-path solver. Each difficulty class carries:
  1. Target longitudinal grade (-dz / ds) along the run
  2. Terrain cross-slope / earthwork penalty (preferring natural benches for
     easy runs and fall-line descents for advanced runs)
  3. Corridor separation penalty so runs fan across bowls and benches rather
     than collapsing onto a single pixel thread, while converging cleanly at
     shared lift hubs.

Note: On a 30 m DEM, micro-terrain features (rolls, rock outcrops, creek cuts)
are smoothed. These lines represent feasible topographic piste *corridors* for
snowmaking and capacity sizing, not surveyed civil alignments.
"""
from __future__ import annotations

import heapq
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer
from rasterio.features import rasterize
from scipy import ndimage
from shapely.geometry import LineString, mapping
from shapely.ops import transform as shp_transform

from config import CRS_UTM, CRS_WGS84

# Difficulty specifications:
#   grade_lo / grade_hi : target longitudinal grade (%) along the piste
#   grade_max           : local longitudinal grade (%) above which steep penalty applies
#   terrain_pref_deg    : preferred maximum hillside slope (deg)
#   terrain_ceil_deg    : maximum hillside slope (deg) traversed without extreme penalty
#   fall_line_weight    : penalty weight on traversing across steep cross-slopes
#   width_m             : representative groomed width (m) for area & snowmaking volume
#   color               : standard European/international trail map colour
DIFFICULTY_SPECS = {
    "green": {
        "label": "Green (Beginner)",
        "grade_lo": 4.5,
        "grade_hi": 13.5,
        "grade_max": 17.0,
        "terrain_pref_deg": 16.5,
        "terrain_ceil_deg": 25.0,
        "fall_line_weight": 0.055,
        "width_m": 35.0,
        "color": "#1ea84a",
    },
    "blue": {
        "label": "Blue (Intermediate-Easy)",
        "grade_lo": 11.0,
        "grade_hi": 24.0,
        "grade_max": 29.0,
        "terrain_pref_deg": 23.5,
        "terrain_ceil_deg": 32.0,
        "fall_line_weight": 0.065,
        "width_m": 40.0,
        "color": "#1d70b8",
    },
    "red": {
        "label": "Red (Advanced-Intermediate)",
        "grade_lo": 22.0,
        "grade_hi": 38.0,
        "grade_max": 46.0,
        "terrain_pref_deg": 31.0,
        "terrain_ceil_deg": 38.0,
        "fall_line_weight": 0.110,
        "width_m": 35.0,
        "color": "#d93829",
    },
    "black": {
        "label": "Black (Expert)",
        "grade_lo": 34.0,
        "grade_hi": 65.0,
        "grade_max": 80.0,
        "terrain_pref_deg": 39.0,
        "terrain_ceil_deg": 46.0,
        "fall_line_weight": 0.150,
        "width_m": 30.0,
        "color": "#1a1a1a",
    },
}

# 16-neighbour steps: 8 immediate neighbours + 8 knight moves for smooth angles.
# Each entry: (dr, dc, intermediate_offsets_to_check)
NEIGHBOURS_16 = [
    (-1, 0, ()), (1, 0, ()), (0, -1, ()), (0, 1, ()),
    (-1, -1, ()), (-1, 1, ()), (1, -1, ()), (1, 1, ()),
    (-2, -1, ((-1, 0), (-1, -1))),
    (-2, 1, ((-1, 0), (-1, 1))),
    (2, -1, ((1, 0), (1, -1))),
    (2, 1, ((1, 0), (1, 1))),
    (-1, -2, ((0, -1), (-1, -1))),
    (1, -2, ((0, -1), (1, -1))),
    (-1, 2, ((0, 1), (-1, 1))),
    (1, 2, ((0, 1), (1, 1))),
]


@dataclass(frozen=True)
class PisteSpec:
    piste_id: str
    name: str
    sector: str
    difficulty: str
    start_rc: tuple[int, int]
    end_rc: tuple[int, int]
    waypoints_rc: tuple[tuple[int, int], ...] = ()


def smooth_dem_for_routing(dem: np.ndarray, mask: np.ndarray, sigma: float = 0.85) -> np.ndarray:
    """Lightly smooth DEM (~25 m kernel) to filter single-pixel 30 m radar noise."""
    filled = np.where(np.isfinite(dem), dem, float(np.nanmedian(dem[mask])))
    return ndimage.gaussian_filter(filled, sigma=sigma)


def snap_to_mask(rc: tuple[int, int], mask: np.ndarray, dem_s: np.ndarray,
                 prefer: str = "nearest", radius: int = 5) -> tuple[int, int]:
    """Ensure a hub (row, col) lies strictly inside the operating boundary mask."""
    r0, c0 = rc
    H, W = mask.shape
    r0 = max(0, min(H - 1, r0))
    c0 = max(0, min(W - 1, c0))
    if mask[r0, c0] and prefer == "nearest":
        return (r0, c0)
    best = None
    best_score = 1e18
    for dr in range(-radius, radius + 1):
        for dc in range(-radius, radius + 1):
            r, c = r0 + dr, c0 + dc
            if 0 <= r < H and 0 <= c < W and mask[r, c]:
                dist = math.hypot(dr, dc)
                if prefer == "high":
                    score = -dem_s[r, c] + dist * 2.0
                elif prefer == "low":
                    score = dem_s[r, c] + dist * 2.0
                else:
                    score = dist
                if score < best_score:
                    best_score = score
                    best = (r, c)
    if best is None:
        rs, cs = np.where(mask)
        idx = int(np.argmin((rs - r0) ** 2 + (cs - c0) ** 2))
        return (int(rs[idx]), int(cs[idx]))
    return best


def _edge_cost(dz_drop: float, ds: float, terrain_slope_deg: float,
               spec: dict, repel_penalty: float) -> float:
    """Anisotropic downhill cost for a step of horizontal length `ds` and drop `dz_drop`."""
    # Allow at most 2.0 m of local DEM micro-undulation (standard trail grading cut/fill),
    # with steep penalty so uphill steps are avoided whenever a true downhill step exists.
    if dz_drop < -2.0:
        return math.inf
    uphill_pen = 0.0
    if dz_drop <= 0.15:
        uphill_pen = 22.0 + 65.0 * max(0.0, -dz_drop)
        grade_pct = 0.0
    else:
        grade_pct = 100.0 * (dz_drop / ds)

    lo, hi, gmax = spec["grade_lo"], spec["grade_hi"], spec["grade_max"]
    if grade_pct < lo:
        grade_pen = 0.30 * ((lo - grade_pct) ** 1.5)
    elif grade_pct <= hi:
        # Slight preference toward center of ideal grade band
        mid = 0.5 * (lo + hi)
        grade_pen = 0.015 * abs(grade_pct - mid)
    elif grade_pct <= gmax:
        grade_pen = 0.45 * ((grade_pct - hi) ** 1.6)
    else:
        grade_pen = 4.0 + 1.4 * ((grade_pct - gmax) ** 2.0)

    # Terrain cross-slope / earthwork feasibility
    t_pref = spec["terrain_pref_deg"]
    t_ceil = spec["terrain_ceil_deg"]
    if terrain_slope_deg <= t_pref:
        terr_pen = 0.0
    elif terrain_slope_deg <= t_ceil:
        terr_pen = 0.55 * ((terrain_slope_deg - t_pref) ** 1.7)
    else:
        terr_pen = 12.0 + 3.0 * ((terrain_slope_deg - t_ceil) ** 2.0)

    # Cross-slope traverse penalty: terrain grade minus along-track grade
    terrain_grade_pct = 100.0 * math.tan(math.radians(min(terrain_slope_deg, 75.0)))
    cross_grade_pct = max(0.0, terrain_grade_pct - grade_pct)
    cross_pen = spec["fall_line_weight"] * cross_grade_pct

    unit_cost = 1.0 + grade_pen + terr_pen + cross_pen + uphill_pen + repel_penalty
    return ds * unit_cost


def route_leg(start_rc: tuple[int, int], end_rc: tuple[int, int],
              dem_s: np.ndarray, slope: np.ndarray, mask: np.ndarray,
              res_m: float, difficulty: str,
              occupancy_cost: np.ndarray | None = None) -> list[tuple[int, int]]:
    """Shortest downhill path between two raster cells inside `mask`."""
    H, W = mask.shape
    spec = DIFFICULTY_SPECS[difficulty]
    dist = np.full((H, W), np.inf, dtype="float64")
    prev_r = np.full((H, W), -1, dtype="int16")
    prev_c = np.full((H, W), -1, dtype="int16")

    sr, sc = start_rc
    er, ec = end_rc
    dist[sr, sc] = 0.0
    pq = [(0.0, sr, sc)]

    while pq:
        d, r, c = heapq.heappop(pq)
        if (r, c) == (er, ec):
            break
        if d > dist[r, c]:
            continue
        z0 = float(dem_s[r, c])
        for dr, dc, mids in NEIGHBOURS_16:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < H and 0 <= nc < W) or not mask[nr, nc]:
                continue
            if mids and not all(mask[r + mr, c + mc] for mr, mc in mids):
                continue
            ds = math.hypot(dr, dc) * res_m
            dz_drop = z0 - float(dem_s[nr, nc])
            tslope = 0.5 * (float(slope[r, c]) + float(slope[nr, nc]))

            # Relax corridor repulsion near the start and end lift hubs (within 4 cells = 120 m)
            repel = 0.0
            if occupancy_cost is not None:
                d_hub = min(math.hypot(nr - sr, nc - sc), math.hypot(nr - er, nc - ec))
                hub_factor = min(1.0, max(0.0, (d_hub - 2.5) / 3.5))
                repel = float(occupancy_cost[nr, nc]) * hub_factor

            step_c = _edge_cost(dz_drop, ds, tslope, spec, repel)
            if math.isinf(step_c):
                continue
            nd = d + step_c
            if nd < dist[nr, nc]:
                dist[nr, nc] = nd
                prev_r[nr, nc] = r
                prev_c[nr, nc] = c
                heapq.heappush(pq, (nd, nr, nc))

    if math.isinf(dist[er, ec]):
        raise RuntimeError(f"No downhill path found from {start_rc} ({dem_s[sr,sc]:.0f}m) "
                           f"to {end_rc} ({dem_s[er,ec]:.0f}m) for {difficulty}")

    path = []
    cr, cc = er, ec
    while (cr, cc) != (-1, -1):
        path.append((int(cr), int(cc)))
        if (cr, cc) == (sr, sc):
            break
        cr, cc = int(prev_r[cr, cc]), int(prev_c[cr, cc])
    path.reverse()
    return path


def chaikin_smooth(coords_xy: np.ndarray, poly_utm, iterations: int = 2) -> np.ndarray:
    """Smooth polyline corners while keeping vertices inside `poly_utm`."""
    from shapely.geometry import Point
    pts = np.asarray(coords_xy, dtype="float64")
    if len(pts) < 3:
        return pts
    inner = poly_utm.buffer(-8.0)
    for _ in range(iterations):
        out = [pts[0]]
        for i in range(len(pts) - 1):
            p0, p1 = pts[i], pts[i + 1]
            q = 0.75 * p0 + 0.25 * p1
            r = 0.25 * p0 + 0.75 * p1
            out.append(q if inner.contains(Point(q[0], q[1])) else p0)
            out.append(r if inner.contains(Point(r[0], r[1])) else p1)
        out.append(pts[-1])
        # Deduplicate near-identical points
        cleaned = [out[0]]
        for p in out[1:]:
            if math.hypot(p[0] - cleaned[-1][0], p[1] - cleaned[-1][1]) >= 4.0:
                cleaned.append(p)
        if math.hypot(pts[-1][0] - cleaned[-1][0], pts[-1][1] - cleaned[-1][1]) > 1e-3:
            cleaned.append(pts[-1])
        pts = np.asarray(cleaned, dtype="float64")
    return pts


def default_piste_specs() -> list[PisteSpec]:
    """Candidate resort piste network anchored to real topographic peaks and basins.

    Three connected sectors inside the 1,776 ha operating boundary:
      - Kok Zhailau Plateau & West Valley (1,775-2,475 m): beginner/family core
      - Three Brothers Mid-Mountain (1,990-2,930 m): long blue/red cruisers & chutes
      - Kumbel High Alpine (2,375-3,291 m): high-altitude alpine bowls & steep faces
    Target scale matches the published General Plan Sheet 3 (~60 km total:
    10.6% green, 50.3% blue, 22.7% red, 16.4% black).
    """
    return [
        # ---------------- GREEN (~6.4 km target, 10.6%: Kok Zhailau gentle field) ---------
        PisteSpec("G1", "Plateau Promenade", "Kok Zhailau Plateau", "green",
                  (45, 137), (73, 103)),
        PisteSpec("G2", "Lower Valley Family Run", "Kok Zhailau Plateau", "green",
                  (73, 103), (103, 37)),
        PisteSpec("G3", "Village Meadow Glide", "Kok Zhailau Plateau", "green",
                  (56, 152), (62, 118)),

        # ---------------- BLUE (~30.2 km target, 50.3%: across all 3 sectors) -------------
        # Lower & Plateau Blues
        PisteSpec("B1", "Kok Zhailau Grand Cruiser", "Kok Zhailau Plateau", "blue",
                  (57, 181), (103, 37)),
        PisteSpec("B2", "North Crest Blue", "Kok Zhailau Plateau", "blue",
                  (44, 147), (103, 38)),
        PisteSpec("B3", "Bench Panorama", "Kok Zhailau Plateau", "blue",
                  (64, 176), (91, 79)),

        # Three Brothers Mid-Mountain Blues
        PisteSpec("B4", "Three Brothers Ridge Way", "Three Brothers", "blue",
                  (106, 174), (45, 137)),
        PisteSpec("B5", "Mid-Mountain Valley Cruiser", "Three Brothers", "blue",
                  (88, 195), (73, 103)),

        # Kumbel High Alpine Blues
        PisteSpec("B6", "Kumbel Summit Traverse", "Kumbel Alpine", "blue",
                  (205, 246), (133, 160)),
        PisteSpec("B7", "High Bowl Glacier Blue", "Kumbel Alpine", "blue",
                  (186, 189), (131, 148)),

        # ---------------- RED (~13.6 km target, 22.7%: fall-line mid & alpine runs) -------
        PisteSpec("R1", "Three Brothers Direct", "Three Brothers", "red",
                  (106, 174), (62, 128)),
        PisteSpec("R2", "Kumbel-Kimasar Link Red", "Three Brothers", "red",
                  (137, 226), (57, 240)),
        PisteSpec("R3", "North Ridge Sport", "Kok Zhailau Plateau", "red",
                  (57, 181), (40, 118)),
        PisteSpec("R4", "West Flank Express", "Kok Zhailau Plateau", "red",
                  (68, 86), (102, 38)),
        PisteSpec("R5", "Kumbel West Bowl Red", "Kumbel Alpine", "red",
                  (164, 225), (130, 146)),

        # ---------------- BLACK (~9.8 km target, 16.4%: steep chutes & faces) -------------
        PisteSpec("K1", "Kumbel Couloir", "Kumbel Alpine", "black",
                  (137, 226), (133, 160)),
        PisteSpec("K2", "Three Brothers North Wall", "Three Brothers", "black",
                  (106, 174), (40, 118)),
        PisteSpec("K3", "Kumbel Cirque Plunge", "Kumbel Alpine", "black",
                  (204, 190), (130, 146)),
    ]


def build_piste_network(dem: np.ndarray, slope: np.ndarray, mask: np.ndarray,
                        grid, poly_wgs84,
                        dec_sun_h: np.ndarray,
                        mar_snow_freq20: np.ndarray,
                        median_span20: np.ndarray,
                        s2_grid,
                        specs: list[PisteSpec] | None = None) -> tuple[pd.DataFrame, dict]:
    """Route all pistes, compute 3D geometry & EO snow/sun metrics, return DataFrame & GeoJSON."""
    specs = specs or default_piste_specs()
    dem_s = smooth_dem_for_routing(dem, mask, sigma=0.85)
    xs, ys = grid.xy_centers()

    tr_to_utm = Transformer.from_crs(CRS_WGS84, CRS_UTM, always_xy=True)
    tr_to_wgs = Transformer.from_crs(CRS_UTM, CRS_WGS84, always_xy=True)
    poly_utm = shp_transform(lambda x, y, z=None: tr_to_utm.transform(x, y), poly_wgs84)

    occupancy_mask = np.zeros(mask.shape, dtype=bool)
    occupancy_cost = np.zeros(mask.shape, dtype="float64")

    rows = []
    features = []

    for ps in specs:
        dspec = DIFFICULTY_SPECS[ps.difficulty]
        nodes = [snap_to_mask(ps.start_rc, mask, dem_s, prefer="high")]
        for wp in ps.waypoints_rc:
            nodes.append(snap_to_mask(wp, mask, dem_s, prefer="nearest"))
        nodes.append(snap_to_mask(ps.end_rc, mask, dem_s, prefer="low"))

        full_rc: list[tuple[int, int]] = []
        for a, b in zip(nodes[:-1], nodes[1:]):
            leg = route_leg(a, b, dem_s, slope, mask, grid.res, ps.difficulty,
                            occupancy_cost=occupancy_cost)
            if full_rc:
                full_rc.extend(leg[1:])
            else:
                full_rc.extend(leg)

        # Update spatial corridor repulsion for subsequent pistes
        for r, c in full_rc:
            occupancy_mask[r, c] = True
        dist_cells = ndimage.distance_transform_edt(~occupancy_mask)
        # Soft repulsion within ~3.5 cells (~105 m) so parallel pistes spread across bowls
        occupancy_cost = np.where(dist_cells < 3.5, 5.5 * np.exp(-0.65 * dist_cells), 0.0)

        raw_xy = np.array([[xs[c], ys[r]] for r, c in full_rc], dtype="float64")
        smooth_xy = chaikin_smooth(raw_xy, poly_utm, iterations=2)

        # Sample DEM, slope, and sun along smoothed vertices
        cc = np.clip(((smooth_xy[:, 0] - grid.xmin) / grid.res).astype(int), 0, grid.width - 1)
        rr = np.clip(((grid.ymax - smooth_xy[:, 1]) / grid.res).astype(int), 0, grid.height - 1)
        z_pts = dem_s[rr, cc]
        z_raw = dem[rr, cc]

        seg_dx = np.diff(smooth_xy[:, 0])
        seg_dy = np.diff(smooth_xy[:, 1])
        seg_2d = np.hypot(seg_dx, seg_dy)
        seg_dz = -np.diff(z_pts)  # positive downhill
        seg_3d = np.hypot(seg_2d, seg_dz)

        length_2d_m = float(seg_2d.sum())
        length_3d_m = float(seg_3d.sum())
        top_elev = float(max(z_raw[0], z_pts[0]))
        bot_elev = float(min(z_raw[-1], z_pts[-1]))
        vert_drop = max(1.0, top_elev - bot_elev)
        mean_grade_pct = 100.0 * vert_drop / max(length_2d_m, 1.0)

        # Local grade over ~90 m rolling segments so single-segment noise doesn't spike max_grade
        cum_s = np.concatenate([[0.0], np.cumsum(seg_2d)])
        sample_s = np.linspace(0.0, length_2d_m, max(4, int(round(length_2d_m / 90.0)) + 1))
        sample_z = np.interp(sample_s, cum_s, z_pts)
        local_grades = 100.0 * np.maximum(0.0, -np.diff(sample_z)) / np.maximum(np.diff(sample_s), 1.0)
        p90_grade_pct = float(np.percentile(local_grades, 90))

        # Buffered corridor mask on 30 m and 20 m grids for areal snow & sun statistics
        line_utm = LineString(smooth_xy)
        width_m = dspec["width_m"]
        corr_poly_utm = line_utm.buffer(width_m / 2.0).intersection(poly_utm)
        m30 = rasterize([(corr_poly_utm, 1)], out_shape=grid.shape,
                        transform=grid.transform, fill=0, all_touched=True, dtype="uint8").astype(bool) & mask
        m20 = rasterize([(corr_poly_utm, 1)], out_shape=s2_grid.shape,
                        transform=s2_grid.transform, fill=0, all_touched=True, dtype="uint8").astype(bool)

        area_ha = round(length_3d_m * width_m / 1e4, 2)
        mean_terr_slope = float(np.nanmean(slope[m30])) if m30.any() else float(np.nanmean(slope[rr, cc]))
        med_dec_sun = float(np.nanmedian(dec_sun_h[m30])) if m30.any() else float(np.nanmedian(dec_sun_h[rr, cc]))

        valid_mar = mar_snow_freq20[m20]
        valid_mar = valid_mar[np.isfinite(valid_mar)]
        med_mar_snow = float(np.median(valid_mar)) if valid_mar.size else float("nan")

        valid_span = median_span20[m20]
        valid_span = valid_span[np.isfinite(valid_span)]
        med_span_days = float(np.median(valid_span)) if valid_span.size else float("nan")

        lons, lats = tr_to_wgs.transform(smooth_xy[:, 0], smooth_xy[:, 1])
        line_wgs = LineString(np.column_stack([lons, lats]))

        rec = {
            "piste_id": ps.piste_id,
            "name": ps.name,
            "sector": ps.sector,
            "difficulty": ps.difficulty,
            "length_km": round(length_3d_m / 1000.0, 2),
            "length_2d_km": round(length_2d_m / 1000.0, 2),
            "width_m": width_m,
            "area_ha": area_ha,
            "top_elev_m": round(top_elev, 0),
            "bottom_elev_m": round(bot_elev, 0),
            "mean_elev_m": round(float(np.mean(z_pts)), 0),
            "vertical_drop_m": round(vert_drop, 0),
            "mean_grade_pct": round(mean_grade_pct, 1),
            "p90_grade_pct": round(p90_grade_pct, 1),
            "mean_terrain_slope_deg": round(mean_terr_slope, 1),
            "dec_direct_sun_h": round(med_dec_sun, 1),
            "march_snow_freq": round(med_mar_snow, 3) if np.isfinite(med_mar_snow) else None,
            "natural_snow_span_days": round(med_span_days, 1) if np.isfinite(med_span_days) else None,
        }
        rows.append(rec)
        features.append({
            "type": "Feature",
            "properties": rec,
            "geometry": mapping(line_wgs),
        })

    df = pd.DataFrame(rows)
    geojson = {
        "type": "FeatureCollection",
        "name": "potential_ski_pistes",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": features,
    }
    return df, geojson
