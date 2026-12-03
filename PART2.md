# Part 2 — Where the runs go, and what it costs to cover them

**Status: planned, not built.** This file is the scope, the method and the
honest limits of the next stage. Nothing in it is measured yet; when a stage is
built, its numbers move into `METHODS.md` and `README.md` and this file shrinks
to a pointer.

Part 1 measures the mountain: gradient, winter sun, snow persistence, and
whether the snow adds up to a season (`METHODS.md` §1–21). It stops at the
boundary of a plan. Part 2 turns the measurements into one: *where can green,
blue and red runs actually go, where will nature not keep them covered, and
what does covering them cost?*

---

## The three stages

### Stage 1 — Piste corridors

**Question.** Where on this terrain can a run of each difficulty class be laid,
as a continuous route from top to bottom rather than as scattered pixels?

Part 1 counts gentle ground — 364 ha at green/blue gradients, half of it one
182 ha field — but a hectare count is not a run. A run is a *path* that holds
its gradient class for its whole length, is wide enough, and connects a top
station to a bottom one.

**Method.**

1. Classify every pixel by gradient as now (BC classes, `ski_terrain.py`).
2. Build a cost surface per class: inside the class is cheap, adjacent classes
   are expensive, above the class ceiling is impassable. Add cost for
   cross-slope (a run that traverses is harder to build than one that descends)
   and for convergence (gullies).
3. Least-cost descent from candidate top points to candidate bottom points,
   per class. Candidate points come from the elevation band structure, not from
   any published alignment — none exists.
4. Buffer each route to the three piste widths already carried (30 / 40 / 50 m)
   and check the buffered corridor still holds its class.
5. Report km per class, total km, and the share of the 182 ha field used.

**Outputs.** `piste_corridors.geojson` (routes, class, length, mean gradient),
`piste_corridor_summary.csv`, a map figure. Compared against the published
60 km and the 60.9 % / 70 % green-and-blue split, both already in `config.py`.

**What it cannot do.** A 30 m DEM smooths exactly the features a run is graded
around. These are *corridors*, not alignments: the claim is "a run of this
class can be routed through here", never "the run goes here". Lift lines are a
separate problem and are not attempted — tower placement needs ground survey.

### Stage 2 — Snow sufficiency per corridor

**Question.** For each corridor, how long is the natural season, how often does
the cover break, and how many days fall short of a usable surface?

This is Part 1's machinery (`snow_sufficiency.py`) re-aimed: instead of
elevation bands crossed with gradient classes, the unit becomes the corridor.
Everything already exists — observed season span with its brackets and
censoring, breaks, thaw and freeze-thaw days, rain-on-snow, wet-bulb hours.

**Method.** Mask each corridor on the 20 m snow grid, run the same tables, and
add one new quantity: the **shortfall**, the days between a target operating
window (e.g. 15 December – 31 March) and the observed natural season, per
corridor, per season. The target window is an input, not a finding — it is a
business decision and is swept, not assumed.

**Outputs.** `corridor_snow_season.csv`, `corridor_shortfall_by_season.csv`.
The corridors that need snowmaking fall out of this, ranked by how much.

**What it cannot do.** Still no depth. "Shortfall" is a count of days without
observed natural cover, not a volume of missing snow — that comes next, and it
comes from an assumption about target depth, which must be stated.

### Stage 3 — Snowmaking economics

**Question.** For the corridors that need it, what does covering them cost in
water, energy and hours, and under what conditions does the answer change?

**Method.** A parametric model, not a single number. Four blocks:

1. **Demand.** Corridor area × target depth × snow density ÷ water density,
   plus a loss fraction. Target depth and density are inputs with ranges.
2. **Supply.** Production rate as a function of wet-bulb temperature (a gun
   curve), multiplied by the hours below each threshold that Part 1 already
   measured per elevation band, with the same ±2 °C lapse sweep.
3. **Feasibility.** Can the required volume be made inside the available window
   before the target opening date? This is the question that actually matters
   for a December launch, and it is answerable from 1 and 2.
4. **Cost.** Water volume × water tariff + energy × electricity tariff +
   capital amortisation, each as a sourced range.

**Parameters to source before building this** — every one of them with a
citation, as `DATA.md` §11 does now:

| parameter | why it matters | where to look |
|---|---|---|
| target snow depth on piste | drives the whole water volume | resort operating practice, literature |
| machine-snow density | converts depth to water | snow-management literature |
| water loss fraction | 2–13 % in published energy-balance work | Hanzer et al. / Eisel et al. |
| gun production curve vs wet bulb | converts hours to cubic metres | manufacturer data sheets |
| electricity tariff, Almaty | the dominant operating cost | published Kazakh tariffs |
| water tariff or abstraction cost | second cost, and a permitting question | published tariffs |
| capital cost per gun, per km of line | amortisation | manufacturer and trade sources |

**What it cannot do.** Water availability and abstraction rights, pumping head
and reservoir siting are physical and legal constraints this study has no data
for. Nothing here is a budget; it is an order-of-magnitude envelope with every
input visible and swept. **No probabilities are attached to any scenario**, in
line with the rest of the project.

---

## Proposed layout

```
src/pistes.py                  gradient cost surface, least-cost corridors
src/snowmaking.py              demand, supply, feasibility, cost
src/pipeline_pistes.py         stage 1 -> corridors + summary + figure
src/pipeline_snowmaking.py     stages 2-3 -> corridor snow + economics
notebooks/08_piste_corridors.ipynb
notebooks/09_snowmaking_economics.ipynb
outputs/superski/tables/       corridor_*.csv, snowmaking_*.csv
qgis/05_piste_corridors.geojson
```

Each stage reuses Part 1 rather than reimplementing it: `ski_terrain.py` for
classes, `snow_sufficiency.py` for seasons, `weather.py` for wet bulb. One
implementation per number stays the rule.

## What "done" means

* Every quoted number traceable to a CSV written by the code, as now.
* Nothing assumed where three values can be carried instead — widths,
  thresholds, target depths, tariffs.
* Every elevation-dependent result swept across the ±2 °C lapse error, as in
  `METHODS.md` §21.4.
* A section in `METHODS.md` saying plainly what the stage cannot tell you,
  before the results are quoted anywhere else.
* The corridors drawn in `qgis/` so they can be reshaped by hand, the same way
  the boundary can.
