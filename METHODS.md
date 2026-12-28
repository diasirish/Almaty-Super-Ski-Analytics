# Methods & Engineering Specifications

Every figure in `README.md`, the three notebooks, and `almaty-superski-eo-snowmaking-brief.pdf` is produced deterministically by `src/` and written to `outputs/superski/tables/`. All spatial grids operate in **UTM Zone 43N (`EPSG:32643`)** at `30 m` (terrain/solar) and `20 m` (Sentinel-2 snow).

---

## 1. Study Boundary & Terrain Horizon (`dem.py`, `insolation.py`, `sunhours.py`)

* **Operating boundary (approximate render-derived envelope):** `qgis/operating_area.geojson` (28 vertices, `1,634.4 ha` rasterised at 30 m, `1,785–3,418 m`, `1,633 m` vertical), reconstructed from satellite terrain and published online Almaty SuperSki General Plan renders (since Kazakh Tourism Development states `1,022 ha` without publishing GIS coordinates). Bounded on the north by the Kazachka valley talweg and extending south across the `3,319–3,418 m` South Kumbel peaks. A `1 km` buffered compute window (`70.2 km²`, `292 × 267` @ 30 m) surrounds the boundary so slope and horizon operators never clip at edges.
* **Slope, aspect & horizon:** Slope $\beta$ and true-north aspect $\gamma$ use Horn's $3 \times 3$ finite-difference operator on Copernicus DEM GLO-30. Terrain horizon angles $H(\phi)$ are ray-marched out to `6 km` (`30 m` initial step, `1.02` geometric growth, `120 m` cap) across `72` azimuths (`5°` spacing) with Earth curvature and atmospheric refraction correction. Sky-view factor follows Dozier & Frew (1990).
* **Insolation & direct sun-hours:** Plane-of-array clear-sky irradiance is integrated at `30 min` steps (`pvlib` Ineichen–Perez clear sky, albedo `0.50`), masking direct beam whenever solar elevation falls below $H(\phi)$ or behind the local slope plane. Direct sun-hours are integrated separately at `10 min` steps (`sunhours.py`). `pipeline_station_sun.py` reads them at each potential lift station as the median, minimum and maximum over a `150 m` window (`station_sun_exposure.csv`), because station positions are approximate.
* **Gradient classification:** British Columbia *All Season Resort Guidelines* (Ch. II): Green/Blue ceiling `35%` grade (`19.29°`), Red `35–60%` (`19.29–30.96°`), Black `>60%` (`>30.96°`).

---

## 2. Optical Snow Persistence & Quality Audits (`s2.py`, `snow.py`, `pipeline_eo_benchmark.py`)

* **Sentinel-2 snow rule:** Across `115` Sentinel-2 L2A scenes on MGRS tile `43TFH` (scene cloud `< 15%`, four complete Nov–Apr seasons `2022/23–2025/26`), Sen2Cor `SCL` classes `{0, 1, 2, 3, 7, 8, 9, 10}` (no-data, saturated, cast/cloud shadow, unclassified, clouds, cirrus) are rejected as invalid looks; water (`SCL = 6`) is valid non-snow. Valid pixels are classified as snow when:
  $$\text{NDSI} = \frac{B03 - B11}{B03 + B11} > 0.40 \quad \text{and} \quad B08 > 0.11$$
* **Equal-season weighting & coverage audit:** Multi-year snow frequency averages per-season frequencies equally (`min_valid = 4` clear looks). Because steep north-shaded terrain fails shadow rejection more often in mid-winter, `operating_area_snow_by_month.csv` explicitly reports monthly qualifying area share (`53.3%` in December vs `99.6%` in March) and median insolation/slope skew (`+32.6 kWh/m²` sunnier in December).
* **Observed snow-season span:** Per pixel and season, `season_span()` records `span_days = last_snow_day - first_snow_day` (a strict lower bound, never interpolated across ~12-day satellite gaps), mid-season `breaks`, and left/right censoring shares (`>74%` censored above `2,400 m` where snow persists outside 1 Nov – 30 Apr).
* **Cross-sensor & multi-DEM checks:** Checked against `77` Landsat 8/9 Collection-2 L2 scenes (`25` same-day pairs, `8.38M` common valid pixels, `r = 0.969`, `86.2%` pixel agreement) and full terrain-to-insolation rebuilds on **NASADEM** and **ALOS AW3D30** (`eo_sensor_validation.csv`).

---

## 3. Regional Resort Benchmark (`resorts.py`, `pipeline_eo_benchmark.py`)

* To compare an unbuilt site against operating resorts without elevation or corridor bias, **Shymbulak** (`7` OSM lifts / `10.7 km`) and **Oi-Qaragai** (`8` lifts / `6.5 km`) operating envelopes are defined uniformly as the union of `150 m` lift buffers and `100 m` piste buffers. All three areas are restricted to `15–35°` skiable gradients and compared band-by-band across `200 m` elevation bins (`≥50` pixels required per bin).

---

## 4. Closed-Loop Lift Skeleton & Anisotropic Downhill Piste Routing (`pistes.py`, `pipeline_pistes.py`)

* **Closed circulation invariant & corridor capacity audit:** Fourteen interior lift lines (`qgis/07_potential_lifts.geojson`, `29.6 km`) connect 16 flat interior station platforms matching the four pods of General Plan Sheet 3 (West Base `1,813 m`, Kok Zhailau Village `2,113 m`, East Shoulder `2,691 m`, Three Brothers `3,033 m`, and Kumbel Bowl Hub `2,728 m` up to `3,289–3,418 m`). `assert_closed_circulation()` verifies that every piste connects a Lift Top to a Collector Lift Bottom and that the directed `(Lifts + Pistes)` graph is strongly connected (zero dead-ends). `build_corridor_congestion_audit()` (`corridor_congestion_audit.csv`) quantifies lateral piste spacing (`<75 m` multi-run bunching) and safety-buffered footprint (`width/2 + 25 m`) relative to gentle terrain in each sector, exposing the `270–480 m` lower-west valley bottleneck on Kok Zhailau Plateau.
* **Graph, boundary setback, lateral repulsion & DIN 32912 verification:** A lightly smoothed elevation surface ($\sigma = 0.85$ cells $\approx 25\text{ m}$) defines a 16-neighbour directed graph inside `operating_area.geojson` with a boundary setback penalty (`<75 m`) and an exponential `195 m` (`6.5`-cell) lateral repulsion halo ($P_{\text{repel}}$) around previously routed corridors.
* **Class-specific edge cost:** For horizontal step $\Delta s$ and drop $\Delta z$, longitudinal grade $g = 100 \cdot \Delta z / \Delta s$ and hillside terrain slope $\beta$ determine step cost:
  $$C = \Delta s \cdot \bigl(1 + P_{\text{grade}}(g) + P_{\text{terrain}}(\beta) + w_{\text{cross}} \max(0, 100\tan\beta - g) + P_{\text{repel}} + P_{\text{edge}}\bigr)$$
  Per **DIN 32912**, longitudinal grades on rolling `100 m` segments satisfy class ceilings (**Green** `≤15%`, **Blue** `≤25%`, **Red** `≤40%`) over at least `85%` of each piste's length (`p85_grade_pct`), allowing short open-terrain steeper pitches (`steeper_pitch_share_pct`). `pipeline_pistes.py --from-geojson` re-evaluates manual QGIS edits in place.

---

## 5. Wet-Bulb Thermodynamics, Snowmaker Sizing & Economics (`weather.py`, `snowmaking.py`)

* **Psychrometric wet-bulb temperature:** Hourly ERA5-Land temperature and relative humidity (`2022–2026`, `30,648` hours, `2,235 m` cell) and ERA5 surface pressure are shifted to elevation $z$ using standard lapse rate $\Gamma = 6.5\,^\circ\text{C/km}$ (swept across $\pm 2\,^\circ\text{C}$) and the hypsometric equation, solving the exact psychrometric equation via 40-step bisection (`weather.wet_bulb_c`) rather than sea-level approximations.
* **Two-constraint hybrid fleet count (calibrated to Shymbulak & KTD):** Each piste is discretized into `~100 m` 3D segments so snowmaking pipes can terminate at the exact `2,400 m` EO snowline (`EO_PROBLEM_SNOWLINE_M`):
  1. *Commercial snowcat-spread spacing:* Fixed **snow lances** (`78 m` spacing, `4 kW`, active $T_w \le -2.5\,^\circ\text{C}$, `1.2–6.0 m³ water/h`) and **tower fan guns** (`135 m` spacing, `22 kW`, active $T_w \le -2.0\,^\circ\text{C}$, `3.2–20.0 m³ water/h`), yielding `~11.4 units/km` with PistenBully snowcat push-spreading — calibrated against Shymbulak's `~40–45` guns on its main spine and Kazakh Tourism Development's announced `~500` snowmakers (`~65` fan guns) for a `70%` build (`557` units on `48.3 km` in `Scenario C`). Fan-gun share is set to `38%` below `2,000 m` (marginal temperatures), `24%` on wide `40 m` / green runs at `2,000–2,400 m`, and `18–20%` elsewhere.
  2. *Pre-opening thermal capacity check (`1 Nov – 15 Dec`):* Input water required for compacted base depth $d = 0.35\text{ m}$ (`0.30–0.40 m` swept) at $\rho_s = 420\text{ kg/m}^3$ and loss fraction $\lambda = 0.10$ (Hanzer et al., 2014) is $V_w = A \cdot d \cdot (\rho_s / \rho_w) / (1 - \lambda) = 1,633\text{ m}^3/\text{ha}$ (`+40%` seasonal resurfacing $\rightarrow 2,287\text{ m}^3/\text{ha/season}$). If worst-season `1 Nov – 15 Dec` cumulative output (at `75%` operational duty factor) falls short of $V_w$, booster fan guns are added automatically (`0` needed across all `±2 °C` and `30–40 cm` sweeps).
* **Pumping energy & turnkey economics:** Pumping energy lifts water from a `1,980 m` plateau buffer pond (`45%` of base-campaign water = `69,600 m³` for the `287`-gun `<2,400 m` EO plan vs `136,600 m³` for the `557`-gun `70%` blanket plan) plus `350 m` (`~35 bar`) nozzle head at `78%` pump efficiency. Turnkey CAPEX and seasonal OPEX carry explicit low / baseline / high parameter ranges (`src/snowmaking.py`) using international snowmaking benchmarks and Almaty industrial power tariffs (`$0.065–$0.095/kWh`).

---

## 6. What This Baseline Cannot Tell You

1. **Snow depth from orbit:** Optical NDSI measures snow *presence*, not depth or snow water equivalent (SWE); paired snow-stake/GPR transects are required on site.
2. **Valley inversions & wind transport:** Extrapolating one `9 km` ERA5-Land cell at `6.5 °C/km` misses shallow Almaty winter temperature inversions and ridge wind scour; two automated weather stations (`1,900 m` plateau and `3,100 m` Kumbel ridge) should precede final pump sizing.
3. **Civil alignments, water rights & avalanche hazard:** `30 m` DEMs smooth local gullies and cliffs, and raw water abstraction permits, dam geotechnics, Ile-Alatau National Park boundaries, and avalanche runout zones are outside open satellite scope.
