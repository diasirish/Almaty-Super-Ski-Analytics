# Kok Zhailau: sun, snow and ski runs from open data

Satellite images, elevation data and hourly weather records for the planned ski area above Almaty, turned into maps and figures for every run.

**Dias Irishev**, data scientist and snowboarder, Almaty

<img src="outputs/superski/png/01_operating_area_overview.png" alt="Steepness, December sun and March snow inside the outline">

*Steepness, hours of direct sun in December, and how often snow lay in March over four winters.*

## What this can calculate

| For | Figures |
|---|---|
| Any run, lift station or building | solar radiation and hours of direct sun, month by month, with the shade of every ridge included |
| Each run | how often snow lay on it over four winters |
| Each altitude | how many hours are cold enough for snowmaking, and how often it thaws |
| A layout | steepness against the limits of each class, spacing between runs, places where it gets tight |

A sample from the 22 test runs (all of them are in [`potential_pistes.csv`](outputs/superski/tables/potential_pistes.csv)):

| Run | Class | Length | Direct sun in December, per day | Clear March dates with snow |
|---|---|---:|---:|---:|
| B7 Three Brothers–Kumbel Bowl Entry | blue | 1.5 km | 7.2 h | 100% |
| G1 Village Meadow Promenade | green | 1.3 km | 6.3 h | 100% |
| B3 Plateau Bench Blue | blue | 2.7 km | 6.0 h | 100% |
| R1 West Shoulder Direct Red | red | 1.2 km | 5.9 h | 74% |
| B6 South Kumbel 3,418 m Grand Cirque | blue | 5.4 km | 4.0 h | 100% |
| B2 West Shoulder Panorama | blue | 4.2 km | 3.0 h | 96% |
| R3 Three Brothers Central Bowl Red | red | 3.6 km | 0.0 h | 100% |

## The layout here is a guess, on purpose

The project's boundary is not published. I outlined where the resort could be from public renders, open data and my own knowledge of these mountains, then laid out test runs and lifts inside it. The layout shows the method. With real run lines, the same code returns the same figures for them.

Satellites see snow cover, not depth. Depth, wind and avalanche terrain need work on the ground. More limits are in [METHODS.md](METHODS.md#6-what-this-baseline-cannot-tell-you), and every data source is in [DATA.md](DATA.md).

---

## Results in detail

### Sun and snow from satellites

**1. Solar exposure, not altitude, separates the snow.**
Holding elevation fixed in the `2,200–2,300 m` band on `15–35°` skiable slopes, 72-azimuth ray-marched clear-sky insolation (`pvlib`) doubles from **261 kWh/m²** on north-facing slopes to **531 kWh/m²** on south-facing slopes over March–April. Across four complete Sentinel-2 L2A winters (`115` scenes, `2022/23–2025/26`), spring snow persistence drops from **87.5% (North) to 32.5% (South)**.

**2. Every EO layer is cross-checked, and optical blind spots are audited.**
* **Cross-sensor snow check:** Sentinel-2 L2A matches `77` Landsat 8/9 scenes at **`r = 0.969`** (`86.2%` per-pixel agreement across `8.4M` same-day pixels).
* **Multi-DEM derivative trap:** Rebuilding slope, horizon, sky-view factor, and insolation across Copernicus GLO-30, NASADEM, and ALOS AW3D30 shows raw elevation agrees at **`r = 0.9999`**, but derived slope drops to **`r = 0.827`** (`±38–59%` p95 December insolation swing). However, top-decile terrain rankings survive (**`84–94%` overlap**, Spearman `0.977–0.988`): open DEMs reliably screen corridors, whereas civil grading requires local drone LiDAR.
* **December shadow bias:** Requiring `≥4` cloud- and shadow-free observations admits only **`53.3%`** of the boundary in December, biasing the sample **`+32.6 kWh/m²` sunnier** (`−4.1°` flatter) than the full site. March reaches **`99.6%`** completeness (`+0.3 kWh/m²`).

---

### The site and its climate

**3. 1,634 ha (`1,785–3,418 m`, 1,633 m vertical) — shaded mid-mountain flanks, sunnier upper alpine bowls.**
Kazakh Tourism Development plans `60 km` of pistes, `16` lifts (`11` cableways), `10,000` skiers/day, and `70%` snowmaking for December 2028, with no published GIS coordinates. Reconstructing an approximate 28-vertex operating envelope (`qgis/operating_area.geojson`) from satellite terrain and published online General Plan renders (bounded on the north by the Kazachka valley talweg and extending south across the **`3,319–3,418 m` South Kumbel peaks**) captures **`364 ha`** of green/blue terrain — **`158 ha` in one unbroken plateau field** and **`171.5 ha` across the high Kumbel cirques**. Compared on matched `15–35°` slopes across 8 shared 200 m bands, Kok Zhailau's north-facing `2,000–2,400 m` flanks (`443–483 kWh/m²`) are more shaded than Shymbulak (`582–658 kWh/m²`), while its wide upper Kumbel cirques (`>2,600 m`) enjoy **`+133 h`** more direct winter sun overall while holding `100%` March snow. Shade is local: the village position (`2,113 m`) gets `6.3 h` of direct December sun a day, while the Kumbel bowl hub (`2,728 m`, `7` of `14` lift lines) gets none (`station_sun_exposure.csv`).

**4. Why lower slopes (`<2,400 m`) drive snowmaking — and why Almaty's dry cold solves it.**
At `1,800–2,000 m`, Kok Zhailau's gentle benches (`30.9 ha`) hold March snow on **`96.4%`** of usable dates (`131.5` observed days), whereas steeper `15–35°` descent slopes (`21.5 ha`) drop to **`72.9%`** (`119` days) — and in the shortest of the four winters (`2025/26`) cover there lasted only **`90–93` observed days**, with **`56–57%` thaw days** in an average season. Yet hourly ERA5-Land psychrometric wet-bulb temperatures at `1,900 m` average **`270 h` below `−4 °C` in November** and **`539 h` in December** — retaining **`172 h`** in November even under a `+2 °C` Almaty valley-inversion stress test.

---

### Test runs, tight spots and a snowmaking estimate

**5. A 66.1 km test network on 14 lifts fits the terrain inside DIN 32912 grade limits.**
Enforcing strict closed-graph circulation (every piste connects an interior Lift Top to a Collector Lift Bottom) and **DIN 32912** longitudinal grade limits (allowing short open-terrain steeper pitches on `≤15%` of a run's length), an anisotropic 16-neighbour solver routes **22 pistes (`242.7 ha`) across 14 lifts (`29.6 km`)**, routed to the class mix on Sheet 3 of the operator's General Plan. The mix is a routing target, so the finding is that a network with that mix fits this terrain inside the grade limits:

| Class | Routed Runs | Routed Length | Routed Share | Published Plan Share | Mean / p85 Grade | DIN 32912 Pass | Groomed Area |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Green** | 4 (`G1–G4`) | `6.56 km` | **9.9%** | 10.6% | `12.5% / 14.3%` | `4/4` | `22.9 ha` |
| **Blue** | 9 (`B1–B9`) | `33.71 km` | **51.0%** | 50.3% | `17.4% / 23.3%` | `9/9` | `134.8 ha` |
| **Red** | 5 (`R1–R5`) | `14.60 km` | **22.1%** | 22.7% | `27.1% / 34.3%` | `5/5` | `51.1 ha` |
| **Black** | 4 (`K1–K4`) | `11.27 km` | **17.0%** | 16.4% | `33.6% / 44.4%` | `4/4` | `33.8 ha` |
| **Total** | **22 runs** | **`66.14 km`** | **100.0%** | **60.0 km (100%)** | — | **`22/22`** | **`242.7 ha`** |

**6. Inside this outline, runs get tight in the valley below the village (`corridor_congestion_audit.csv`).**
While the upper Kumbel amphitheatre (`3,450 m` wide, `171.5 ha` gentle/intermediate ground) easily absorbs `28.0 km` of runs (`8.8%` multi-run proximity), the northern valley bench narrows from `1,140 m` at Kok Zhailau Village (`2,113 m`) to **`480 m` at Mid-Bench (`1,935 m`)** and just **`270 m` above West Base (`1,813 m`)** inside the approximate render-derived polygon:
* Without lateral corridor repulsion and the `3,313–3,418 m` South Kumbel expansion, **`59.2%`** of northern pistes bunch 3–4 abreast (`Red + 2× Blue + Green` within `<75 m`).
* Rebalancing mileage into South Kumbel, enforcing a `195 m` repulsion halo, and terminating all Red runs at or above Kok Zhailau Village (`0.0 km` Red below `2,113 m`) cuts northern multi-run bunching **from `59.2%` to `20.2%`**. Even so, `8` northern pistes plus `25 m` lateral safety margins occupy `138.7 ha` against `174.2 ha` of northern gentle ground (`~80%` footprint ratio), so either the lower valley needs careful grading, or the real boundary is wider than this outline.

**7. Snowmaking: a first estimate of water and cost for four coverage options.**
This is a model with my own unit costs, not a quote. Shymbulak (`2,260–3,163 m`) operates `~40–45` fan guns along its main lower/mid spine, while Kazakh Tourism Development publicly announced `~500` snowmakers (`~65` fan guns + lances) for a blanket `70%` build at Almaty SuperSki. Sizing a commercial snowcat-spread fleet (**fixed snow lances** at `78 m` spacing, `4 kW`; **tower fan guns** at `135 m` spacing, `22 kW`, `~11.4 units/km`) for a `35 cm` compacted base (`420 kg/m³`, `10%` loss) by **15 December** under worst-season wet-bulb conditions yields four envelopes:

| Envelope | Equipped Segments | Fan Guns | Snow Lances | Total Snowmakers | Base / Season Water | Buffer Pond | Turnkey CAPEX (Base) | Seasonal OPEX (Base) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **A. Acute Thaw Core (`<2,200 m`)** | `14.0 km` (`21%`) | `28` | `130` | **`158`** | `86k / 121k m³` | `38,800 m³` | **`$9.6M`** (`$7.8–11.4M`) | `$163k/yr` |
| **B. EO Problem-Zone Target (`<2,400 m`)** | **`25.2 km` (`38%`)** | **`45`** | **`242`** | **`287`** | **`155k / 217k m³`** | **`69,600 m³`** | **`$17.1M`** (`$14.0–20.3M`) | **`$301k/yr`** |
| **C. Published 70% Plan (`~500-gun KTD`)** | `48.3 km` (`73%`) | `80` | `477` | **`557`** | `304k / 425k m³` | `136,600 m³` | **`$33.1M`** (`$27.0–39.2M`) | `$625k/yr` |
| **D. 100% Full-Mountain Build** | `66.1 km` (`100%`) | `107` | `660` | **`767`** | `396k / 555k m³` | `178,400 m³` | **`$44.5M`** (`$36.2–52.7M`) | `$853k/yr` |

* **How to read it:** spacing is set so that a `70%` build lands near the operator's announced `~500` guns (`~65` fan guns). On this network, equipping `73%` of pistes (`48.3 km`) takes **`557` snowmakers** (`80` fan guns + `477` lances). The model therefore compares coverage choices against that baseline; it does not test the announced figure itself.
* **Starting below `2,400 m` (option B against C):** the first stage comes out `$13–19M` lower in the model. Over four winters, piste segments `≥ 2,400 m` (`40.9 km`) had a median March snow frequency of `100%` and `161–175` observed snow days. Satellites see cover, not depth, so snow-stake transects above `2,400 m` are needed before any decision about pipes there. Equipping **strictly the `< 2,400 m` problem segments** (`25.2 km`, `94.7 ha` across 13 runs — including only the lower `< 2,400 m` halves of `B4, B5, R2, R3, K1`) cuts the fleet by **`48%` to `287` snowmakers** (`$17.15M` vs `$33.08M`), while retaining a `+321–491%` worst-season cold-hour margin (`0` booster guns needed even at `+2 °C`).
* **Water and power:** option B halves winter water abstraction from the Kazachka creek (`154,700` vs `303,500 m³` base water; **`69,600 m³` buffer pond** vs `136,600 m³`), while `623 MWh` at Almaty industrial tariffs (`~$0.08/kWh`) costs just **`$49.8k/season`**.

---

## Repository Structure

```text
README.md                                    What the study can calculate, and the results
METHODS.md                                   Formulas, routing cost surface, congestion audit & snowmaker sizing
DATA.md                                      Open datasets, resolutions, projections & parameter sources
almaty-superski-eo-snowmaking-brief.pdf      Five-slide summary
notebooks/
  01_eo_snow_and_exposure.ipynb              Snow, sun and sensor checks
  02_regional_terrain_and_pistes.ipynb       Comparison with Shymbulak, test runs, tight spots
  03_snowmaking_fleet_and_economics.ipynb    Snowmaking estimate for four coverage options
qgis/
  operating_area.geojson                     Approximate 1,634 ha render-derived operating boundary (28 vertices)
  07_potential_lifts.geojson                 14 closed-loop ski lift corridors (29.6 km)
  05_potential_pistes.geojson                22 closed-loop ski pistes (66.1 km, DIN 32912 verified)
  06_snowmaker_placements.geojson            Snowmaker positions for the below-2,400 m option
  load_in_qgis.py                            One-paste QGIS loader for rasters, vectors & interactive editing
src/                                         Modular Python pipeline (one implementation per number)
outputs/superski/
  png/                                       6 core figures (01..06)
  tables/                                    19 traceable CSV tables backing every quoted number
  geotiff/                                   12 GIS handover rasters (30 m / 20 m, EPSG:32643)
run_all.sh                                   End-to-end reproduction script
```

---

## Reproducing the Analysis

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
./run_all.sh
```

To redraw the resort boundary or pistes in QGIS and regenerate all tables, figures, notebooks, and the 5-slide PDF in ~35 seconds:

```bash
./run_all.sh --fast
```

---

## Scope & Disclaimers

* **Independent baseline:** Not commissioned by, affiliated with, or endorsed by the resort operator, any design office, supplier, or public body. Contains zero NDA or proprietary data.
* **Approximate render-derived boundary & corridors:** Because no official GIS coordinates have been published, the `1,634 ha` polygon (`1,785–3,418 m`), `22` piste corridors, and `287` EO-targeted snowmaker positions represent an informed open-data feasibility reconstruction from satellite imagery and public masterplan renders. Civil grading, tower siting, avalanche zoning, and water permitting require local LiDAR, geotechnical survey, and official masterplan CAD.

*Contains modified Copernicus Sentinel-2 data 2022–2026 (ESA) · Landsat 8/9 (USGS) · Copernicus DEM GLO-30 (DLR/Airbus) · ERA5 / ERA5-Land (ECMWF/C3S) · OpenStreetMap (ODbL) · clear-sky irradiance: `pvlib`.*
