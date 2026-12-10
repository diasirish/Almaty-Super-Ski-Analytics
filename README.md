# Almaty SuperSki (Kok Zhailau) — EO Snow Analytics, Piste Routing & Snowmaking Economics

**An independent Earth Observation, terrain-routing, and snowmaking CAPEX/OPEX baseline for the Kok Zhailau resort site above Almaty.**

**Dias Irishev** — Geo & Weather Data Scientist, Almaty · Econometrics & Operations Research (Erasmus University Rotterdam) · Snowboarder

**→ [5-Slide Executive & Engineering Brief (PDF)](almaty-superski-eo-snowmaking-brief.pdf)**

---

<table>
<tr>
<td width="50%"><img src="outputs/superski/png/05_potential_piste_network.png" alt="Potential 61.7 km terrain-routed ski piste network"></td>
<td width="50%"><img src="outputs/superski/png/06_snowmaker_layout_and_economics.png" alt="1,145 snowmaker positions and CAPEX/OPEX trade-off"></td>
</tr>
<tr>
<td><b>61.7 km of potential pistes (18 corridors, 227 ha)</b> routed across the 30 m Copernicus DEM from Kumbel (3,291 m) and Three Brothers (2,867 m) to West Base (1,775 m), matching the published 60 km masterplan difficulty split within ±2.1 percentage points.</td>
<td><b>1,145 snowmaker positions (339 fan guns + 806 fixed lances)</b> equipping the lower and mid-mountain 72% (44.5 km), leaving snow-sure high-alpine runs (&gt;2,360 m) natural to save <b>$17.9M CAPEX</b> — with a further <b>$9.6M</b> Day-1 deferral via mobile-fan staging.</td>
</tr>
</table>

---

## Six Core Findings Across Three Pillars

### Pillar 1 — Earth Observation & Sensor Rigor

**1. Solar exposure, not altitude, separates the snow.**
Holding elevation fixed in the `2,200–2,300 m` band on `15–35°` skiable slopes, 72-azimuth ray-marched clear-sky insolation (`pvlib`) doubles from **261 kWh/m²** on north-facing slopes to **531 kWh/m²** on south-facing slopes over March–April. Across four complete Sentinel-2 L2A winters (`115` scenes, `2022/23–2025/26`), spring snow persistence drops from **87.5% (North) to 32.5% (South)**.

**2. Every EO layer is cross-checked, and optical blind spots are audited.**
* **Cross-sensor snow check:** Sentinel-2 L2A matches `77` Landsat 8/9 scenes at **`r = 0.969`** (`86.2%` per-pixel agreement across `8.4M` same-day pixels).
* **Multi-DEM derivative trap:** Rebuilding slope, horizon, sky-view factor, and insolation across Copernicus GLO-30, NASADEM, and ALOS AW3D30 shows raw elevation agrees at **`r = 0.9999`**, but derived slope drops to **`r = 0.827`** (`±38–59%` p95 December insolation swing). However, top-decile terrain rankings survive (**`84–94%` overlap**, Spearman `0.977–0.988`): open DEMs reliably screen corridors, whereas civil grading requires local drone LiDAR.
* **December shadow bias:** Requiring `≥4` cloud- and shadow-free observations admits only **`51.9%`** of the boundary in December, biasing the sample **`+42.5 kWh/m²` sunnier** than the full site. March reaches **`97.9%`** completeness.

---

### Pillar 2 — Regional Knowledge & Local Microclimate

**3. 1,776 ha with 1,516 m of vertical — sunnier than Shymbulak at equal altitude.**
Kazakh Tourism Development plans `60 km` of pistes, `16` lifts (`11` POMA cableways), `10,000` skiers/day, and `70%` snowmaking for December 2028, with no published GIS coordinates. Anchoring a 24-vertex operating polygon (`qgis/operating_area.geojson`, `1,775–3,291 m`) to real landmarks (Kok Zhailau plateau, Three Brothers, Mt. Kumbel) while avoiding the city-edge dacha belt reveals **`364 ha`** of green/blue terrain — **`182 ha` in one unbroken field**. Compared on matched `15–35°` slopes across 8 shared 200 m bands, Shymbulak's north-gorge corridors take **`−62 kWh/m²`** less winter energy and **`−224 h`** less direct sun than Kok Zhailau.

**4. The lower-mountain paradox: descent routes, not beginner benches, drive snowmaking.**
At `1,800–2,000 m`, Kok Zhailau's shaded gentle benches (`35.5 ha`, median `10.5°`) keep March snow on **`95%`** of usable dates (`130` observed days), whereas adjacent `15–35°` descent slopes (`67.4 ha`) drop to **`42%`** (`99` days) under **`57%` thaw days** and **`10.8` rain-on-snow days/season**. Yet hourly ERA5-Land psychrometric wet-bulb temperatures at `1,900 m` average **`270 h` below `−4 °C` in November** and **`539 h` in December** — retaining **`172 h`** in November even under a `+2 °C` Almaty valley-inversion stress test.

---

### Pillar 3 — Potential Ski Pistes & Snowmaking Economics

**5. A terrain-routed 61.7 km piste network closes the published masterplan budget.**
An anisotropic 16-neighbour downhill shortest-path solver routes **18 non-overlapping piste corridors** (`226.8 ha`, `30–40 m` width by class) across three connected sectors (Kok Zhailau Plateau, Three Brothers, Kumbel Alpine), matching Sheet 3 of the operator's General Plan:

| Class | Routed Runs | Routed Length | Routed Share | Published Plan Share | Mean Grade | Groomed Area |
|---|---:|---:|---:|---:|---:|---:|
| **Green** | 3 (`G1–G3`) | `6.30 km` | **10.2%** | 10.6% | `12.1%` | `22.1 ha` |
| **Blue** | 7 (`B1–B7`) | `30.95 km` | **50.2%** | 50.3% | `16.5%` | `123.8 ha` |
| **Red** | 5 (`R1–R5`) | `15.30 km` | **24.8%** | 22.7% | `27.1%` | `53.6 ha` |
| **Black** | 3 (`K1–K3`) | `9.14 km` | **14.8%** | 16.4% | `33.4%` | `27.4 ha` |
| **Total** | **18 runs** | **`61.69 km`** | **100.0%** | **60.0 km (100%)** | — | **`226.8 ha`** |

**6. Counting snowmakers (`1,145` positions) exposes three concrete CAPEX/OPEX levers.**
Sizing a hybrid fleet of **fixed snow lances** (`32 m` spacing, `4 kW`) and **tower/mobile fan guns** (`55 m` spacing, `22 kW`) for a `35 cm` compacted base (`420 kg/m³`, `10%` loss) by **15 December** under worst-season wet-bulb conditions yields four investment envelopes:

| Envelope | Equipped Pistes | Fan Guns | Snow Lances | Total Snowmakers | Base / Season Water | Buffer Pond | Turnkey CAPEX (Base) | Seasonal OPEX (Base) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **A. Tier 1 Minimum Opening** | `24.5 km` (`40%`) | `184` | `447` | **`631`** | `151k / 211k m³` | `67,900 m³` | **`$25.8M`** (`$21.5–30.1M`) | `$525k/yr` |
| **B1. 70% Target — Staged Mobile Fans** | `44.5 km` (`72%`) | `170` *(339 hydrants)* | `806` | **`976`** | `276k / 386k m³` | `124,000 m³` | **`$37.4M`** (`$31.0–43.9M`) | `$990k/yr` |
| **B2. 70% Target — Full Fixed Fleet** | `44.5 km` (`72%`) | `339` | `806` | **`1,145`** | `276k / 386k m³` | `124,000 m³` | **`$47.0M`** (`$39.2–54.9M`) | `$973k/yr` |
| **C. 100% Full-Mountain Build** | `61.7 km` (`100%`) | `479` | `1,104` | **`1,583`** | `370k / 519k m³` | `166,700 m³` | **`$64.9M`** (`$54.1–75.7M`) | `$1,351k/yr` |

* **Lever 1 — `$17.9M` CAPEX saved via EO targeting (`B2` vs `C`):** Above `2,360 m` (`B6, R5, K1–K3`, `17.2 km`), Sentinel-2 proves `168–175+` days of continuous natural snow (`97–100%` March persistence), validating the `~70%` snowmaking plan and avoiding `438` unnecessary high-alpine guns.
* **Lever 2 — `$9.6M` Day-1 CAPEX deferred via cold-window staging (`B1` vs `B2`):** Because Nov–Dec offers `450+` cold hours while the full fixed fleet builds the `35 cm` base in `~38 h` at `−6 °C` wet bulb, installing all `1,145` hydrants with `806` lances + `170` rotated mobile fan guns (`~54 h` build time) cuts initial CAPEX to **`$37.4M`**.
* **Lever 3 — Water storage beats power bills in Almaty:** At Almaty industrial tariffs (`~$0.08/kWh` vs `~$0.25/kWh` in the European Alps), `1,408 MWh` to produce `826,500 m³` of machine snow costs only **`$113k/season`** (`12%` of OPEX). The **`124,000 m³` storage pond** (`~1,980 m`) and water abstraction rights are the decisive engineering constraints.

---

## Repository Structure

```text
README.md                                    Executive results across the 3 pillars
METHODS.md                                   Formulas, routing cost surface, snowmaker sizing & limits
DATA.md                                      Open datasets, resolutions, projections & parameter sources
almaty-superski-eo-snowmaking-brief.pdf      Unified 5-slide executive & engineering pitch deck
notebooks/
  01_eo_snow_and_exposure.ipynb              Pillar 1: Sentinel-2 snow, ray-marched sun & sensor checks
  02_regional_terrain_and_pistes.ipynb       Pillar 2 & 3A: Shymbulak benchmark & 61.7 km piste routing
  03_snowmaking_fleet_and_economics.ipynb    Pillar 3B: 1,145-unit fleet count, wet-bulb & CAPEX/OPEX
qgis/
  operating_area.geojson                     1,776 ha hand-digitised operating boundary (24 vertices)
  05_potential_pistes.geojson                18 terrain-routed ski pistes (61.7 km) with EO attributes
  06_snowmaker_placements.geojson            1,145 individual fan-gun & snow-lance positions
  load_in_qgis.py                            One-paste QGIS loader for rasters, vectors & satellite basemap
src/                                         Modular Python pipeline (one implementation per number)
outputs/superski/
  png/                                       6 core figures (01..06)
  tables/                                    19 traceable CSV tables backing every quoted number
  geotiff/                                   10 GIS handover rasters (30 m / 20 m, EPSG:32643)
run_all.sh                                   End-to-end reproduction script
```

---

## Reproducing the Analysis

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
./run_all.sh
```

To redraw the resort boundary in QGIS (`qgis/operating_area.geojson`) and regenerate all pistes, snowmaker counts, tables, figures, and the 5-slide PDF in under 30 seconds:

```bash
./run_all.sh --fast
```

---

## Scope & Disclaimers

* **Independent baseline:** Not commissioned by, affiliated with, or endorsed by Kazakh Tourism Development, POMA, Ecosign, BIG, Foster + Partners, or any public body. Contains zero NDA or proprietary data.
* **Corridors, not surveyed alignments:** The `1,776 ha` boundary, `18` piste corridors, and `1,145` snowmaker positions demonstrate topographic and thermodynamic feasibility on a `30 m` DEM. Civil grading, tower siting, avalanche zoning, and water permitting require local LiDAR, geotechnical survey, and official masterplan CAD.

*Contains modified Copernicus Sentinel-2 data 2022–2026 (ESA) · Landsat 8/9 (USGS) · Copernicus DEM GLO-30 (DLR/Airbus) · ERA5 / ERA5-Land (ECMWF/C3S) · OpenStreetMap (ODbL) · clear-sky irradiance: `pvlib`.*
