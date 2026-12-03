# %% [markdown]
# # 06 — The operating boundary: where the study area came from, and what is inside it
#
# **Almaty SuperSki terrain analytics — an independent open-data case study**
# Dias Irishev · Geo & Weather Data Scientist, Almaty
#
# This release has one study area: a boundary drawn by hand over satellite
# imagery. Everything else is a working window around it.
#
# A polygon, not a rectangle, and the first section shows why: the named features
# on the operator's general plan run from Medeu at the city edge up to the
# Kumbeltau range, so any box holding them all reaches about 3 km north of
# anywhere skiing is planned, over the dacha belt below the plateau, and most of
# what it would measure is not ski terrain. The drawn boundary avoids that; the
# rectangle around it exists only to give the rasters a margin.
#
# Everything here is computed by `src/pipeline_operating_area.py`. This notebook
# calls that module rather than reimplementing it, so there is exactly one
# implementation of every number and the PDF, the tables and this page can never
# drift apart. Redraw `qgis/operating_area.geojson`, re-run, and every figure
# below follows.
#
# > **This boundary is not official.** Kazakh Tourism Development states a
# > territory of 1,022 ha and has published no coordinates. Nothing here is
# > commissioned by, affiliated with or endorsed by any operator or public body.

# %%
import os

os.environ["KZ_AREA"] = "superski"        # must be set before importing config

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path.cwd().parent / "src"))

import operating_area as OA
import pipeline_operating_area as PL
import ski_terrain as ST
import viz
from config import (AOI_BBOX_WGS84, AREA_LABEL, AREA_NOTE, HORIZON_N_AZIMUTH,
                    INTERIM, MIN_VALID_OBS, OUT_PNG, OUT_TAB, PROJECT_AREA_HA,
                    PROJECT_GREEN_BLUE_SHARE, PROJECT_GREEN_BLUE_SHARE_PRESS,
                    PROJECT_LIFTS, PROJECT_LIFTS_PRESS, PROJECT_PISTE_KM,
                    PROJECT_SNOWMAKING_SHARE, STUDY_AREAS, SUN_HOUR_STEP_MIN)
from grids import DEM_GRID

pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 40)

print(f"area        : {AREA_LABEL}")
print(f"grid        : {DEM_GRID.width} x {DEM_GRID.height} @ {DEM_GRID.res:.0f} m "
      f"= {DEM_GRID.area_km2:.0f} km2, {DEM_GRID.crs}")
print(f"horizon     : {HORIZON_N_AZIMUTH} azimuths ({360//HORIZON_N_AZIMUTH} deg)")
print(f"sun step    : {SUN_HOUR_STEP_MIN} min")

# %% [markdown]
# ## 1. Where the study area sits, and why it is a polygon
#
# The operator's general plan is a perspective panorama — no projection, no scale
# bar, no graticule — so **nothing is traced from it**. What it carries is *named
# features*, and those can be located independently in OpenStreetMap. Those seven
# points are how the boundary is placed and checked.

# %%
CONTROL_POINTS = {
    "MEDEU":                    (77.05757, 43.15944, "OSM place, suburb"),
    "KOKGAILAU PLATEAU 1951 m":  (77.00433, 43.14239, "project reference point"),
    "THREE BROTHERS ROCKS":     (77.01337, 43.12687, "OSM peak «Три брата», 2860 m"),
    "MOUNTAIN KUMBEL 3250 m":   (77.03130, 43.11934, "OSM peak «Qumbel», 3221 m"),
    "KUMBELTAU RANGE 3500 m":   (77.04056, 43.08490, "OSM peak «Qumbeltau», 3618 m"),
    "KIMASAR":                  (77.08281, 43.17116, "OSM saddle «Кімасар», 2080 m"),
    "SHYMBULAK":                (77.09312, 43.12275, "OSM landuse=winter_sports"),
}
# Two candidate rectangles, as literals, to show what a box costs you here:
# a compact one around the plateau, and the envelope of all seven named points.
CANDIDATE_BOXES = {
    "compact box around the plateau": (76.960, 43.105, 77.065, 43.174),
    "envelope of all seven named points": (76.955, 43.078, 77.095, 43.172),
}
cp = pd.DataFrame([{"sheet_label": k, "lon": v[0], "lat": v[1], "located_as": v[2]}
                   for k, v in CONTROL_POINTS.items()])
for label, bb in CANDIDATE_BOXES.items():
    cp[label] = [(bb[0] <= r.lon <= bb[2]) and (bb[1] <= r.lat <= bb[3])
                 for r in cp.itertuples()]
print(cp.to_string(index=False))
for label in CANDIDATE_BOXES:
    print(f"named points the {label} misses: "
          f"{(~cp[label]).sum()} of {len(cp)}")

# %% [markdown]
# Neither box works. The compact one stops 2.6 km short of the Kumbeltau range
# and excludes the whole high half of the plan. The envelope fixes that and takes
# the opposite fault: holding Medeu and Kimasar at the city edge drags it about
# 3 km north, so most of what it would measure is not ski terrain at all. The
# table below is pure geometry — no raster needed — and it is why the study area
# is a drawn polygon.

# %%
import math

poly_pre, _ = OA.load()
bl, bs, br, bn = poly_pre.bounds
KM_LAT, KM_LON = 110.57, 111.32 * math.cos(math.radians(43.12))
rows = []
for label, bb in list(CANDIDATE_BOXES.items()) + [
        ("the boundary's own working window", tuple(AOI_BBOX_WGS84))]:
    w, h = (bb[2] - bb[0]) * KM_LON, (bb[3] - bb[1]) * KM_LAT
    rows.append({
        "rectangle": label,
        "km²": round(w * h, 1),
        "km north of the boundary": round(max(bb[3] - bn, 0) * KM_LAT, 1),
        "km south of the boundary": round(max(bs - bb[1], 0) * KM_LAT, 1),
        "boundary as % of it": round(100 * 17.76 / (w * h)),
    })
extent = pd.DataFrame(rows)
print(extent.to_string(index=False))
print("\nThe drawn boundary is 17.8 km². Everything else in any of these")
print("rectangles is margin, and margin is not a study area.")

# %% [markdown]
# ## 2. The boundary itself
#
# The reporting boundary is a polygon digitised by hand over satellite imagery and
# exported as KML. `operating_area.py` loads it, refuses anything that is not a
# single valid polygon, rasterises it onto any grid, and carries one provenance
# sentence into every caption so a reader never has to ask which boundary a number
# came from.

# %%
poly, props = OA.load()
_t = np.load(INTERIM / "terrain.npz")
summary = OA.summary(poly, DEM_GRID, _t["dem"], _t["slope"])
print(f"provenance : {OA.provenance(props)}\n")
for k, v in summary.items():
    print(f"  {k:24s} {v}")
print(f"\nstated territory         {PROJECT_AREA_HA:,.0f} ha")
print(f"drawn boundary           {summary['raster_area_ha']:,.0f} ha "
      f"= {100 * summary['raster_area_ha'] / PROJECT_AREA_HA:.0f} % of it")

# %% [markdown]
# **The 74 % gap is recorded, not reconciled away.** 1,022 ha is a stated
# territory with no published coordinates; this polygon is a reading of the
# *operating area*, which may legitimately extend beyond a land allocation. If the
# operator publishes a boundary, it replaces this one file and every number below
# re-derives.

# %% [markdown]
# ## 3. What is inside it
#
# One boundary, one row. `pipeline_operating_area.terrain_inside` reports size,
# vertical, gradient and — the column that matters for a lift network —
# contiguity.

# %%
terrain = np.load(INTERIM / "terrain.npz")
dem, slope, svf = terrain["dem"], terrain["slope"], terrain["svf"]
mask = OA.mask(DEM_GRID, poly)
cmp_df = PL.terrain_inside(dem, slope, mask)
print(cmp_df.T.to_string(header=False))

# %% [markdown]
# **Half of the gentle ground is in one field.** 364 ha lies at green/blue
# gradients, scattered over 133 fragments, but the largest single unbroken piece
# is 182 ha — 50 % of the total. Quantity is not the constraint here;
# connectivity is, and connectivity is what a lift network consumes.
#
# One row, one boundary. Nothing stands in for it: a reconstruction of the
# operator's stated 1,022 ha would be a guess at where a resort might go, and a
# guess is not an operating area.

# %%
PL.figure_gentle_ground(dem, slope, mask)

# %% [markdown]
# ## 4. The published mix of runs, against the gradients that exist
#
# Two published sources disagree, so both are carried and every table names which
# one it used. The operator's own general plan gives a four-way difficulty split;
# press reporting of the April 2026 statement gave a round number. The plan
# attaches its own 70 % to **snowmaking**, which is the most economical
# explanation of where the press figure came from.

# %%
print(f"general plan : {PROJECT_LIFTS} lifts, "
      f"{100 * PROJECT_GREEN_BLUE_SHARE:.1f} % green+blue, "
      f"{100 * PROJECT_SNOWMAKING_SHARE:.0f} % snowmaking")
print(f"press        : {PROJECT_LIFTS_PRESS} lifts, "
      f"about {100 * PROJECT_GREEN_BLUE_SHARE_PRESS:.0f} % green+blue")
print()
print(PL.published_parameters().to_string(index=False))

# %%
grad = PL.gradients(slope, mask)
print(grad.pivot(index="gradient_class", columns="area", values="area_ha")
          .reindex([c[0] for c in ST.GRADIENT_CLASSES]).to_string())

# %%
gb_ha = float(cmp_df.green_blue_ha.iloc[0])
feas = PL.feasibility(gb_ha)
print(feas[["green_blue_source", "assumed_mean_piste_width_m", "green_blue_piste_ha",
            "available_green_blue_ha", "share_of_available_consumed"]].to_string(index=False))

# %% [markdown]
# **The easy-terrain budget closes with room** — 30–50 % of available gentle
# ground on the plan's own mix, 35–58 % on the press figure.
#
# So the gradient is not the binding constraint on a beginner-led resort here.
# What a 30 m DEM cannot show is whether two gentle benches can be joined by a
# lift. That is a survey question.

# %% [markdown]
# ## 5. Sun inside the boundary
#
# Energy and duration answer different questions, and for a December launch the
# one that matters is *hours of direct sun on the ground people ski on*.

# %%
sun = PL.sun(mask, slope)
print(sun.to_string(index=False))

# %% [markdown]
# The important column is the last pair. **The median pixel sees 3.6 h of direct
# sun a day in December and the bottom tenth sees none — but the green and blue
# ground sees 5.4 h.** The plateau faces the city, which is north; the gentle
# shelves that would carry beginner runs are not the north-facing part of it.
#
# That inverts an earlier reading of this site, which took the whole area's
# December median as the number a beginner area would live with.

# %% [markdown]
# ## 6. Snow, and the snow record's own blind spot
#
# A pixel needs four cloud- and shadow-free observations before it enters a monthly
# map. Shaded ground fails that test more often, so in mid-winter the pixels that
# survive are the sunniest and flattest — and the median then describes *that
# ground*, not the site. The bias columns measure it instead of leaving it to a
# caveat.

# %%
snow, ctx = PL.snow(poly, dem, slope)
print(snow.to_string(index=False))

# %% [markdown]
# March is sound: 97.9 % of the area qualifies on a median of 24 observations with
# a bias near zero. **December is not**: barely half the area qualifies, on a
# median of 5 observations, and those pixels are ~43 kWh/m² sunnier and 4° flatter
# than the site. The December snow figure is real, but it is a figure about the
# sunnier half of the boundary and is labelled as such everywhere it appears.

# %%
PL.figure(poly, props, dem, slope, mask, ctx)

# %% [markdown]
# ## 7. How this sits with the other notebooks
#
# Notebook 04 (the 404 km² cluster) answers questions about the range rather than
# the site, so it does not depend on where this boundary is drawn. Notebook 05
# tests this boundary: its three-area comparison uses the drawn polygon as the
# Kok Zhailau reference, and its DEM propagation check runs on the window around
# it. Notebook 07 asks whether the snow inside it adds up to a season.
#
# Two published figures disagree and both are carried — 16 lifts and 60.9 %
# green-and-blue from the operator's own general plan, 17 lifts and about 70 %
# from press reporting of the April 2026 statement. Every table names which one
# it used; `METHODS.md` §9 sets out the conflict.

# ## 8. Outputs
#
# Everything on this page is written by one command:
#
# ```bash
# KZ_AREA=superski python src/pipeline_operating_area.py
# ```

# %%
print(f"tables  -> {OUT_TAB}")
for p in sorted(OUT_TAB.glob("operating_area_*.csv")) + sorted(OUT_TAB.glob("published_*.csv")):
    print(f"   {p.name:46s} {p.stat().st_size/1024:6.1f} KB")
print(f"\nfigures -> {OUT_PNG}")
for p in sorted(OUT_PNG.glob("*.png")):
    print(f"   {p.name:46s} {p.stat().st_size/1e6:6.2f} MB")
print(f"\nboundary -> qgis/operating_area.geojson  ({int(summary['n_vertices'])} vertices)")
