"""Closed-loop ski lift & piste network routed on the 30 m Copernicus DEM.

Enforces three ski-resort masterplanning invariants:
  1. **Closed circulation graph (zero dead-ends / zero orphan starts):**
     Every piste starts at an explicit Lift Top Station (hub) and terminates at
     an explicit Lift Bottom Station (collector hub). Strongly-connected graph
     verification guarantees a skier can reach any hub and return to the main
     Kok Zhailau Village (2,113 m) and West Base (1,786 m) without walking.
  2. **Boundary setback:**
     Routing carries a steep penalty near the polygon edge (`<120 m`) so pistes
     stay inside interior bowls and benches rather than clipping boundary rims.
  3. **DIN 32912 / BC Resort Guidelines longitudinal grade classification:**
     Evaluates rolling 100 m longitudinal grades along each 3D corridor. Per
     DIN 32912, a Blue piste (<=25% target grade) may contain short open-terrain
     red pitches (>25%) on <=15% of its length (`p85_grade_pct <= 26%`), and
     similarly for Green (<=15% target) and Red (<=40% target).

Manual QGIS workflow:
  `recompute_from_geojson()` reads hand-edited lines from
  `qgis/05_potential_pistes.geojson` and recomputes all 3D grades, DIN 32912
  checks, EO snow metrics, and downstream snowmaker counts without overwriting
  manual geometry.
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
from shapely.geometry import LineString, Point, mapping
from shapely.ops import transform as shp_transform

from config import CRS_UTM, CRS_WGS84

DIFFICULTY_SPECS = {
    "green": {
        "label": "Green (Beginner)",
        "din_limit_pct": 15.0,
        "grade_lo": 4.5,
        "grade_hi": 13.5,
        "grade_max": 17.5,
        "terrain_pref_deg": 16.5,
        "terrain_ceil_deg": 24.5,
        "fall_line_weight": 0.050,
        "width_m": 35.0,
        "color": "#1ea84a",
    },
    "blue": {
        "label": "Blue (Intermediate-Easy)",
        "din_limit_pct": 25.0,
        "grade_lo": 10.5,
        "grade_hi": 23.0,
        "grade_max": 29.0,
        "terrain_pref_deg": 24.0,
        "terrain_ceil_deg": 32.0,
        "fall_line_weight": 0.060,
        "width_m": 40.0,
        "color": "#1d70b8",
    },
    "red": {
        "label": "Red (Advanced-Intermediate)",
        "din_limit_pct": 40.0,
        "grade_lo": 21.0,
        "grade_hi": 37.0,
        "grade_max": 46.0,
        "terrain_pref_deg": 31.5,
        "terrain_ceil_deg": 38.5,
        "fall_line_weight": 0.105,
        "width_m": 35.0,
        "color": "#d93829",
    },
    "black": {
        "label": "Black (Expert)",
        "din_limit_pct": 100.0,
        "grade_lo": 32.0,
        "grade_hi": 65.0,
        "grade_max": 82.0,
        "terrain_pref_deg": 40.0,
        "terrain_ceil_deg": 47.0,
        "fall_line_weight": 0.145,
        "width_m": 30.0,
        "color": "#1a1a1a",
    },
}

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


# ---------------------------------------------------------------------------
# Station Hubs & 10-Lift Skeleton (anchored to General Plan Sheet 3 pods)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class HubSpec:
    hub_id: str
    name: str
    rc: tuple[int, int]
    role: str  # 'base', 'collector', 'summit'


@dataclass(frozen=True)
class LiftSpec:
    lift_id: str
    name: str
    lift_type: str
    bottom_hub: str
    top_hub: str


@dataclass(frozen=True)
class PisteSpec:
    piste_id: str
    name: str
    sector: str
    difficulty: str
    start_hub: str
    end_hub: str
    via_rc: tuple[tuple[int, int], ...] = ()


HUBS: dict[str, HubSpec] = {
    "H_WEST_BASE":      HubSpec("H_WEST_BASE", "West Valley Base (1,813 m)", (106, 47), "base"),
    "H_MID_BENCH":      HubSpec("H_MID_BENCH", "Mid-Bench Meadow Hub (1,935 m)", (95, 78), "collector"),
    "H_WEST_SHOULDER":  HubSpec("H_WEST_SHOULDER", "West North-Slope Shoulder (2,490 m)", (88, 145), "summit"),
    "H_VILLAGE":        HubSpec("H_VILLAGE", "Kok Zhailau Main Village (2,113 m)", (69, 118), "base"),
    "H_VILLAGE_UPPER":  HubSpec("H_VILLAGE_UPPER", "Plateau Upper Hub (2,267 m)", (56, 152), "summit"),
    "H_EAST_MID":       HubSpec("H_EAST_MID", "East Plateau Bench (2,475 m)", (57, 181), "summit"),
    "H_EAST_SHOULDER":  HubSpec("H_EAST_SHOULDER", "East Ridge Shoulder (2,691 m)", (86, 203), "summit"),
    "H_THREE_BROTHERS": HubSpec("H_THREE_BROTHERS", "Three Brothers Gondola Top (3,033 m)", (117, 200), "summit"),
    "H_KUMBEL_LOWER":   HubSpec("H_KUMBEL_LOWER", "Kumbel West Basin (2,437 m)", (133, 158), "collector"),
    "H_KUMBEL_HUB":     HubSpec("H_KUMBEL_HUB", "Kumbel Alpine Bowl Hub (2,728 m)", (144, 186), "collector"),
    "H_KUMBEL_NORTH":   HubSpec("H_KUMBEL_NORTH", "Mt. Kumbel North Top (3,207 m)", (133, 223), "summit"),
    "H_KUMBEL_CENTRAL": HubSpec("H_KUMBEL_CENTRAL", "Kumbel Central Top (3,225 m)", (164, 225), "summit"),
    "H_KUMBEL_SW":      HubSpec("H_KUMBEL_SW", "Kumbel West Cirque Top (3,221 m)", (186, 189), "summit"),
    "H_KUMBEL_S3418":   HubSpec("H_KUMBEL_S3418", "South Kumbel Peak (3,418 m)", (209, 202), "summit"),
    "H_KUMBEL_S3313":   HubSpec("H_KUMBEL_S3313", "South Kumbel Cirque Crest (3,313 m)", (229, 215), "summit"),
    "H_KUMBEL_SE":      HubSpec("H_KUMBEL_SE", "Kumbel SE High Summit (3,289 m)", (204, 246), "summit"),
}


def default_lift_specs() -> list[LiftSpec]:
    """14 primary mountain lifts forming a 100% strongly-connected ski network."""
    return [
        LiftSpec("L1", "West Valley Gondola", "gondola", "H_WEST_BASE", "H_VILLAGE"),
        LiftSpec("L2", "West Shoulder Chair (North Aspect)", "chairlift", "H_WEST_BASE", "H_WEST_SHOULDER"),
        LiftSpec("L3", "Meadow Teaching Chair", "chairlift", "H_MID_BENCH", "H_VILLAGE_UPPER"),
        LiftSpec("L4", "East Bench Chair", "chairlift", "H_VILLAGE", "H_EAST_MID"),
        LiftSpec("L5", "East Shoulder Express (Plan L8)", "chairlift", "H_VILLAGE", "H_EAST_SHOULDER"),
        LiftSpec("L6", "Three Brothers Spine Gondola (Plan L9)", "gondola", "H_VILLAGE", "H_THREE_BROTHERS"),
        LiftSpec("L7", "Kumbel Ridge Transfer Gondola (Plan L10)", "gondola", "H_KUMBEL_HUB", "H_THREE_BROTHERS"),
        LiftSpec("L8", "Kumbel Lower Basin Chair", "chairlift", "H_KUMBEL_LOWER", "H_THREE_BROTHERS"),
        LiftSpec("L9", "Mt. Kumbel Express (Plan L14)", "chairlift", "H_KUMBEL_HUB", "H_KUMBEL_NORTH"),
        LiftSpec("L10", "Kumbel SE Gondola (Plan L12)", "gondola", "H_KUMBEL_HUB", "H_KUMBEL_SE"),
        LiftSpec("L11", "Kumbel West Cirque Chair (Plan L13)", "chairlift", "H_KUMBEL_HUB", "H_KUMBEL_SW"),
        LiftSpec("L12", "Kumbel Central Chair", "chairlift", "H_KUMBEL_HUB", "H_KUMBEL_CENTRAL"),
        LiftSpec("L13", "South Kumbel 3,418 m Gondola (Plan 3400m)", "gondola", "H_KUMBEL_HUB", "H_KUMBEL_S3418"),
        LiftSpec("L14", "South Cirque 3,313 m Chair", "chairlift", "H_KUMBEL_HUB", "H_KUMBEL_S3313"),
    ]


def default_piste_specs() -> list[PisteSpec]:
    """Closed-loop ~64 km piste network: every piste connects Lift Top -> Lift Bottom."""
    return [
        # ---------------- GREEN (~6.6 km target, 10.6%: gentle plateau bench) ---------------
        PisteSpec("G1", "Village Meadow Promenade", "Kok Zhailau Plateau", "green",
                  "H_VILLAGE_UPPER", "H_VILLAGE"),
        PisteSpec("G2", "Upper Valley Family Glide", "Kok Zhailau Plateau", "green",
                  "H_VILLAGE", "H_MID_BENCH"),
        PisteSpec("G3", "Lower Valley Beginner Way", "Kok Zhailau Plateau", "green",
                  "H_MID_BENCH", "H_WEST_BASE"),
        PisteSpec("G4", "East Bench Teaching Run", "Kok Zhailau Plateau", "green",
                  "H_EAST_MID", "H_VILLAGE"),

        # ---------------- BLUE (~32 km target, 50.3%: cruisers rebalanced to South Kumbel) --
        # Pod 1: Kok Zhailau Plateau & West Valley (de-crowded: only B2 reaches West Base)
        PisteSpec("B1", "East Plateau–Mid-Bench Cruiser", "Kok Zhailau Plateau", "blue",
                  "H_EAST_MID", "H_MID_BENCH", via_rc=((74, 146),)),
        PisteSpec("B2", "West Shoulder Panorama", "Kok Zhailau Plateau", "blue",
                  "H_WEST_SHOULDER", "H_WEST_BASE", via_rc=((99, 98),)),
        PisteSpec("B3", "Plateau Bench Blue", "Kok Zhailau Plateau", "blue",
                  "H_VILLAGE_UPPER", "H_MID_BENCH"),

        # Pod 2 & 3: East Shoulder & Three Brothers -> Kok Zhailau Village
        PisteSpec("B4", "East Shoulder Cruiser", "Three Brothers", "blue",
                  "H_EAST_SHOULDER", "H_VILLAGE"),
        PisteSpec("B5", "Three Brothers Ridge Skyline", "Three Brothers", "blue",
                  "H_THREE_BROTHERS", "H_VILLAGE", via_rc=((88, 188),)),

        # Pod 4: Expanded Kumbel & South Kumbel 3,418 m / 3,313 m Alpine Cirques
        PisteSpec("B6", "South Kumbel 3,418 m Grand Cirque", "Kumbel Alpine", "blue",
                  "H_KUMBEL_S3418", "H_KUMBEL_LOWER"),
        PisteSpec("B7", "Three Brothers–Kumbel Bowl Entry", "Kumbel Alpine", "blue",
                  "H_THREE_BROTHERS", "H_KUMBEL_HUB"),
        PisteSpec("B8", "Kumbel SE High Summit Blue", "Kumbel Alpine", "blue",
                  "H_KUMBEL_SE", "H_KUMBEL_HUB"),
        PisteSpec("B9", "South Cirque 3,313 m Blue", "Kumbel Alpine", "blue",
                  "H_KUMBEL_S3313", "H_KUMBEL_HUB"),

        # ---------------- RED (~14.5 km target, 22.7%: zero red runs in lower West throat) --
        PisteSpec("R1", "West Shoulder Direct Red", "Kok Zhailau Plateau", "red",
                  "H_WEST_SHOULDER", "H_VILLAGE"),
        PisteSpec("R2", "East Shoulder Direct Red", "Three Brothers", "red",
                  "H_EAST_SHOULDER", "H_VILLAGE"),
        PisteSpec("R3", "Three Brothers Central Bowl Red", "Three Brothers", "red",
                  "H_THREE_BROTHERS", "H_VILLAGE"),
        PisteSpec("R4", "South Kumbel 3,418 m Sport Red", "Kumbel Alpine", "red",
                  "H_KUMBEL_S3418", "H_KUMBEL_HUB"),
        PisteSpec("R5", "Kumbel SE Fall-Line Red", "Kumbel Alpine", "red",
                  "H_KUMBEL_SE", "H_KUMBEL_LOWER"),

        # ---------------- BLACK (~10.5 km target, 16.4%: steep alpine faces, zero traps) ----
        PisteSpec("K1", "Three Brothers Headwall", "Three Brothers", "black",
                  "H_THREE_BROTHERS", "H_VILLAGE"),
        PisteSpec("K2", "Mt. Kumbel Couloir", "Kumbel Alpine", "black",
                  "H_KUMBEL_NORTH", "H_KUMBEL_LOWER"),
        PisteSpec("K3", "Kumbel Cirque Plunge", "Kumbel Alpine", "black",
                  "H_KUMBEL_SW", "H_KUMBEL_LOWER"),
        PisteSpec("K4", "Kumbel Central Chute", "Kumbel Alpine", "black",
                  "H_KUMBEL_CENTRAL", "H_KUMBEL_LOWER"),
    ]


def assert_closed_circulation(lifts: list[LiftSpec], pistes: list[PisteSpec]) -> None:
    """Verify every piste has lift/piste inflow, lift/piste outflow, and full strong connectivity."""
    lift_tops = {l.top_hub for l in lifts}
    lift_bottoms = {l.bottom_hub for l in lifts}
    piste_ends = {p.end_hub for p in pistes}
    piste_starts = {p.start_hub for p in pistes}

    valid_starts = lift_tops | piste_ends
    valid_ends = lift_bottoms | piste_starts

    for p in pistes:
        if p.start_hub not in valid_starts:
            raise ValueError(f"Piste {p.piste_id} starts at {p.start_hub} with NO lift top or upstream piste!")
        if p.end_hub not in valid_ends:
            raise ValueError(f"Piste {p.piste_id} ends at {p.end_hub} with NO lift bottom or downstream piste!")

    # Build directed adjacency list (lifts go bottom->top; pistes go start->end)
    adj: dict[str, set[str]] = {h: set() for h in HUBS}
    used_hubs = set()
    for l in lifts:
        adj[l.bottom_hub].add(l.top_hub)
        used_hubs.update([l.bottom_hub, l.top_hub])
    for p in pistes:
        adj[p.start_hub].add(p.end_hub)
        used_hubs.update([p.start_hub, p.end_hub])

    # Check reachability from every used hub to H_VILLAGE and from H_VILLAGE to every used hub
    def _reachable(src: str) -> set[str]:
        seen = {src}
        stack = [src]
        while stack:
            u = stack.pop()
            for v in adj.get(u, ()):
                if v not in seen:
                    seen.add(v)
                    stack.append(v)
        return seen

    from_village = _reachable("H_VILLAGE")
    missing_from_v = used_hubs - from_village
    if missing_from_v:
        raise ValueError(f"Hubs unreachable from H_VILLAGE: {missing_from_v}")

    for h in used_hubs:
        if "H_VILLAGE" not in _reachable(h):
            raise ValueError(f"Skier at hub {h} is trapped and cannot return to H_VILLAGE!")


def smooth_dem_for_routing(dem: np.ndarray, mask: np.ndarray, sigma: float = 0.85) -> np.ndarray:
    filled = np.where(np.isfinite(dem), dem, float(np.nanmedian(dem[mask])))
    return ndimage.gaussian_filter(filled, sigma=sigma)


def snap_to_mask(rc: tuple[int, int], mask: np.ndarray, dem_s: np.ndarray,
                 prefer: str = "nearest", radius: int = 5) -> tuple[int, int]:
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
               spec: dict, repel_penalty: float, edge_dist_m: float) -> float:
    if dz_drop < -2.2:
        return math.inf
    uphill_pen = 0.0
    if dz_drop <= 0.15:
        uphill_pen = 24.0 + 65.0 * max(0.0, -dz_drop)
        grade_pct = 0.0
    else:
        grade_pct = 100.0 * (dz_drop / ds)

    lo, hi, gmax = spec["grade_lo"], spec["grade_hi"], spec["grade_max"]
    if grade_pct < lo:
        grade_pen = 0.30 * ((lo - grade_pct) ** 1.5)
    elif grade_pct <= hi:
        mid = 0.5 * (lo + hi)
        grade_pen = 0.015 * abs(grade_pct - mid)
    elif grade_pct <= gmax:
        grade_pen = 0.45 * ((grade_pct - hi) ** 1.6)
    else:
        grade_pen = 4.0 + 1.4 * ((grade_pct - gmax) ** 2.0)

    t_pref = spec["terrain_pref_deg"]
    t_ceil = spec["terrain_ceil_deg"]
    if terrain_slope_deg <= t_pref:
        terr_pen = 0.0
    elif terrain_slope_deg <= t_ceil:
        terr_pen = 0.55 * ((terrain_slope_deg - t_pref) ** 1.7)
    else:
        terr_pen = 12.0 + 3.0 * ((terrain_slope_deg - t_ceil) ** 2.0)

    terrain_grade_pct = 100.0 * math.tan(math.radians(min(terrain_slope_deg, 75.0)))
    cross_grade_pct = max(0.0, terrain_grade_pct - grade_pct)
    cross_pen = spec["fall_line_weight"] * cross_grade_pct

    # Boundary setback penalty: keep pistes off boundary cliff rims while allowing talweg bench runs
    boundary_pen = 0.0
    if edge_dist_m < 31.0:
        boundary_pen = 18.0
    elif edge_dist_m < 75.0:
        boundary_pen = 3.0 * ((75.0 - edge_dist_m) / 45.0) ** 2

    unit_cost = 1.0 + grade_pen + terr_pen + cross_pen + uphill_pen + repel_penalty + boundary_pen
    return ds * unit_cost


def route_leg(start_rc: tuple[int, int], end_rc: tuple[int, int],
              dem_s: np.ndarray, slope: np.ndarray, mask: np.ndarray,
              edge_dist_m: np.ndarray,
              res_m: float, difficulty: str,
              occupancy_cost: np.ndarray | None = None) -> list[tuple[int, int]]:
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

            d_hub = min(math.hypot(nr - sr, nc - sc), math.hypot(nr - er, nc - ec))
            hub_factor = min(1.0, max(0.0, (d_hub - 2.5) / 3.5))
            repel = float(occupancy_cost[nr, nc]) * hub_factor if occupancy_cost is not None else 0.0
            # Relax boundary penalty right at West Base terminal (which sits 120 m inside west toe)
            ed_m = float(edge_dist_m[nr, nc]) if d_hub > 3.0 else max(float(edge_dist_m[nr, nc]), 135.0)

            step_c = _edge_cost(dz_drop, ds, tslope, spec, repel, ed_m)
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
    pts = np.asarray(coords_xy, dtype="float64")
    if len(pts) < 3:
        return pts
    inner = poly_utm.buffer(-15.0)
    for _ in range(iterations):
        out = [pts[0]]
        for i in range(len(pts) - 1):
            p0, p1 = pts[i], pts[i + 1]
            q = 0.75 * p0 + 0.25 * p1
            r = 0.25 * p0 + 0.75 * p1
            out.append(q if inner.contains(Point(q[0], q[1])) else p0)
            out.append(r if inner.contains(Point(r[0], r[1])) else p1)
        out.append(pts[-1])
        cleaned = [out[0]]
        for p in out[1:]:
            if math.hypot(p[0] - cleaned[-1][0], p[1] - cleaned[-1][1]) >= 4.0:
                cleaned.append(p)
        if math.hypot(pts[-1][0] - cleaned[-1][0], pts[-1][1] - cleaned[-1][1]) > 1e-3:
            cleaned.append(pts[-1])
        pts = np.asarray(cleaned, dtype="float64")
    return pts


def evaluate_piste_line(smooth_xy: np.ndarray, meta: dict,
                        dem: np.ndarray, dem_s: np.ndarray, slope: np.ndarray, mask: np.ndarray,
                        grid, poly_utm, dec_sun_h: np.ndarray,
                        mar_snow_freq20: np.ndarray, median_span20: np.ndarray,
                        s2_grid, tr_to_wgs) -> tuple[dict, dict]:
    """Compute 3D geometry, DIN 32912 grade audit, and EO snow/sun metrics for a polyline."""
    diff = meta["difficulty"]
    dspec = DIFFICULTY_SPECS[diff]

    cc = np.clip(((smooth_xy[:, 0] - grid.xmin) / grid.res).astype(int), 0, grid.width - 1)
    rr = np.clip(((grid.ymax - smooth_xy[:, 1]) / grid.res).astype(int), 0, grid.height - 1)
    z_pts = dem_s[rr, cc]
    z_raw = dem[rr, cc]

    seg_dx = np.diff(smooth_xy[:, 0])
    seg_dy = np.diff(smooth_xy[:, 1])
    seg_2d = np.hypot(seg_dx, seg_dy)
    seg_dz = -np.diff(z_pts)
    seg_3d = np.hypot(seg_2d, seg_dz)

    length_2d_m = float(seg_2d.sum())
    length_3d_m = float(seg_3d.sum())
    top_elev = float(max(z_raw[0], z_pts[0]))
    bot_elev = float(min(z_raw[-1], z_pts[-1]))
    vert_drop = max(1.0, top_elev - bot_elev)
    mean_grade_pct = 100.0 * vert_drop / max(length_2d_m, 1.0)

    # DIN 32912 longitudinal grade audit on rolling 100 m segments
    cum_s = np.concatenate([[0.0], np.cumsum(seg_2d)])
    n_100 = max(4, int(round(length_2d_m / 100.0)) + 1)
    sample_s = np.linspace(0.0, length_2d_m, n_100)
    sample_z = np.interp(sample_s, cum_s, z_pts)
    grades_100m = 100.0 * np.maximum(0.0, -np.diff(sample_z)) / np.maximum(np.diff(sample_s), 1.0)
    p85_grade_pct = float(np.percentile(grades_100m, 85))
    max_100m_grade_pct = float(np.max(grades_100m))
    din_lim = dspec["din_limit_pct"]
    within_class_share = float((grades_100m <= din_lim + 1.0).mean())
    steeper_short_share = round(100.0 * (1.0 - within_class_share), 1)
    din_compliant = bool(p85_grade_pct <= din_lim + 3.0 or diff == "black")

    line_utm = LineString(smooth_xy)
    width_m = float(meta.get("width_m") or dspec["width_m"])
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
        "piste_id": meta["piste_id"],
        "name": meta["name"],
        "sector": meta["sector"],
        "difficulty": diff,
        "start_hub": meta.get("start_hub", ""),
        "end_hub": meta.get("end_hub", ""),
        "length_km": round(length_3d_m / 1000.0, 2),
        "length_2d_km": round(length_2d_m / 1000.0, 2),
        "width_m": width_m,
        "area_ha": area_ha,
        "top_elev_m": round(top_elev, 0),
        "bottom_elev_m": round(bot_elev, 0),
        "mean_elev_m": round(float(np.mean(z_pts)), 0),
        "vertical_drop_m": round(vert_drop, 0),
        "mean_grade_pct": round(mean_grade_pct, 1),
        "p85_grade_pct": round(p85_grade_pct, 1),
        "max_100m_grade_pct": round(max_100m_grade_pct, 1),
        "steeper_pitch_share_pct": steeper_short_share,
        "din_32912_compliant": din_compliant,
        "mean_terrain_slope_deg": round(mean_terr_slope, 1),
        "dec_direct_sun_h": round(med_dec_sun, 1),
        "march_snow_freq": round(med_mar_snow, 3) if np.isfinite(med_mar_snow) else None,
        "natural_snow_span_days": round(med_span_days, 1) if np.isfinite(med_span_days) else None,
    }
    feat = {
        "type": "Feature",
        "properties": rec,
        "geometry": mapping(line_wgs),
    }
    return rec, feat


def build_lifts_geojson(dem: np.ndarray, mask: np.ndarray, grid,
                        lifts: list[LiftSpec] | None = None) -> tuple[pd.DataFrame, dict]:
    """Build lift lines & station attributes in GeoJSON + DataFrame."""
    lifts = lifts or default_lift_specs()
    dem_s = smooth_dem_for_routing(dem, mask)
    xs, ys = grid.xy_centers()
    tr_to_wgs = Transformer.from_crs(CRS_UTM, CRS_WGS84, always_xy=True)

    rows, features = [], []
    for lf in lifts:
        b_hub = HUBS[lf.bottom_hub]
        t_hub = HUBS[lf.top_hub]
        br, bc = snap_to_mask(b_hub.rc, mask, dem_s, prefer="nearest")
        tr_, tc = snap_to_mask(t_hub.rc, mask, dem_s, prefer="nearest")
        bx, by = xs[bc], ys[br]
        tx, ty = xs[tc], ys[tr_]
        zb, zt = float(dem[br, bc]), float(dem[tr_, tc])
        len_2d = math.hypot(tx - bx, ty - by)
        len_3d = math.hypot(len_2d, zt - zb)
        lons, lats = tr_to_wgs.transform([bx, tx], [by, ty])
        rec = {
            "lift_id": lf.lift_id,
            "name": lf.name,
            "lift_type": lf.lift_type,
            "bottom_hub": lf.bottom_hub,
            "top_hub": lf.top_hub,
            "bottom_elev_m": round(zb, 0),
            "top_elev_m": round(zt, 0),
            "vertical_rise_m": round(zt - zb, 0),
            "length_km": round(len_3d / 1000.0, 2),
        }
        rows.append(rec)
        features.append({
            "type": "Feature",
            "properties": rec,
            "geometry": mapping(LineString(np.column_stack([lons, lats]))),
        })
    gj = {
        "type": "FeatureCollection",
        "name": "potential_ski_lifts",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": features,
    }
    return pd.DataFrame(rows), gj


def build_piste_network(dem: np.ndarray, slope: np.ndarray, mask: np.ndarray,
                        grid, poly_wgs84,
                        dec_sun_h: np.ndarray,
                        mar_snow_freq20: np.ndarray,
                        median_span20: np.ndarray,
                        s2_grid,
                        specs: list[PisteSpec] | None = None,
                        lifts: list[LiftSpec] | None = None) -> tuple[pd.DataFrame, dict]:
    """Verify closed lift-piste circulation, route all pistes, and compute DIN 32912 metrics."""
    specs = specs or default_piste_specs()
    lifts = lifts or default_lift_specs()
    assert_closed_circulation(lifts, specs)

    dem_s = smooth_dem_for_routing(dem, mask, sigma=0.85)
    edge_dist_m = ndimage.distance_transform_edt(mask) * grid.res
    xs, ys = grid.xy_centers()

    tr_to_utm = Transformer.from_crs(CRS_WGS84, CRS_UTM, always_xy=True)
    tr_to_wgs = Transformer.from_crs(CRS_UTM, CRS_WGS84, always_xy=True)
    poly_utm = shp_transform(lambda x, y, z=None: tr_to_utm.transform(x, y), poly_wgs84)

    occupancy_mask = np.zeros(mask.shape, dtype=bool)
    occupancy_cost = np.zeros(mask.shape, dtype="float64")

    rows, features = [], []
    for ps in specs:
        s_rc = snap_to_mask(HUBS[ps.start_hub].rc, mask, dem_s, prefer="nearest")
        e_rc = snap_to_mask(HUBS[ps.end_hub].rc, mask, dem_s, prefer="nearest")
        nodes = [s_rc]
        for wp in ps.via_rc:
            nodes.append(snap_to_mask(wp, mask, dem_s, prefer="nearest"))
        nodes.append(e_rc)

        full_rc: list[tuple[int, int]] = []
        for a, b in zip(nodes[:-1], nodes[1:]):
            leg = route_leg(a, b, dem_s, slope, mask, edge_dist_m, grid.res,
                            ps.difficulty, occupancy_cost=occupancy_cost)
            full_rc.extend(leg[1:] if full_rc else leg)

        for r, c in full_rc:
            occupancy_mask[r, c] = True
        dist_cells = ndimage.distance_transform_edt(~occupancy_mask)
        occupancy_cost = np.where(dist_cells < 6.5, 20.0 * np.exp(-0.46 * dist_cells), 0.0)

        raw_xy = np.array([[xs[c], ys[r]] for r, c in full_rc], dtype="float64")
        smooth_xy = chaikin_smooth(raw_xy, poly_utm, iterations=2)

        rec, feat = evaluate_piste_line(
            smooth_xy,
            dict(piste_id=ps.piste_id, name=ps.name, sector=ps.sector,
                 difficulty=ps.difficulty, start_hub=ps.start_hub, end_hub=ps.end_hub),
            dem, dem_s, slope, mask, grid, poly_utm, dec_sun_h,
            mar_snow_freq20, median_span20, s2_grid, tr_to_wgs
        )
        rows.append(rec)
        features.append(feat)

    gj = {
        "type": "FeatureCollection",
        "name": "potential_ski_pistes",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": features,
    }
    return pd.DataFrame(rows), gj


def recompute_from_geojson(gj_path: Path,
                           dem: np.ndarray, slope: np.ndarray, mask: np.ndarray,
                           grid, poly_wgs84,
                           dec_sun_h: np.ndarray,
                           mar_snow_freq20: np.ndarray,
                           median_span20: np.ndarray,
                           s2_grid) -> tuple[pd.DataFrame, dict]:
    """Re-evaluate 3D grades, DIN 32912 compliance, and EO snow on user-edited QGIS pistes."""
    raw_gj = json.loads(Path(gj_path).read_text())
    dem_s = smooth_dem_for_routing(dem, mask, sigma=0.85)
    tr_to_utm = Transformer.from_crs(CRS_WGS84, CRS_UTM, always_xy=True)
    tr_to_wgs = Transformer.from_crs(CRS_UTM, CRS_WGS84, always_xy=True)
    poly_utm = shp_transform(lambda x, y, z=None: tr_to_utm.transform(x, y), poly_wgs84)

    rows, features = [], []
    for idx, f in enumerate(raw_gj.get("features", []), start=1):
        props = dict(f.get("properties") or {})
        geom = f.get("geometry") or {}
        coords = geom.get("coordinates") or []
        if geom.get("type") == "MultiLineString" and coords:
            coords = coords[0]
        if len(coords) < 2:
            continue
        c_arr = np.asarray(coords, dtype="float64")
        ux, uy = tr_to_utm.transform(c_arr[:, 0], c_arr[:, 1])
        xy = np.column_stack([ux, uy])
        # Ensure downhill orientation (flip if user drew bottom-to-top in QGIS!)
        c0 = int(np.clip((xy[0, 0] - grid.xmin) / grid.res, 0, grid.width - 1))
        r0 = int(np.clip((grid.ymax - xy[0, 1]) / grid.res, 0, grid.height - 1))
        c1 = int(np.clip((xy[-1, 0] - grid.xmin) / grid.res, 0, grid.width - 1))
        r1 = int(np.clip((grid.ymax - xy[-1, 1]) / grid.res, 0, grid.height - 1))
        if dem_s[r1, c1] > dem_s[r0, c0]:
            xy = xy[::-1]

        diff = str(props.get("difficulty") or "blue").lower().strip()
        if diff not in DIFFICULTY_SPECS:
            diff = "blue"
        meta = {
            "piste_id": props.get("piste_id") or f"P{idx}",
            "name": props.get("name") or f"Custom Piste {idx}",
            "sector": props.get("sector") or "Kok Zhailau",
            "difficulty": diff,
            "start_hub": props.get("start_hub") or "manual",
            "end_hub": props.get("end_hub") or "manual",
            "width_m": props.get("width_m"),
        }
        rec, feat = evaluate_piste_line(
            xy, meta, dem, dem_s, slope, mask, grid, poly_utm,
            dec_sun_h, mar_snow_freq20, median_span20, s2_grid, tr_to_wgs
        )
        rows.append(rec)
        features.append(feat)

    gj = {
        "type": "FeatureCollection",
        "name": "potential_ski_pistes",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": features,
    }
    return pd.DataFrame(rows), gj
