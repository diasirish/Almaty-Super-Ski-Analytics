# Data Provenance, Parameters & Licences

All raw and intermediate downloads are cached outside Git (`data/` and `../kok-zhailau-scene-cache/`) and regenerated automatically by `./run_all.sh`.

---

## 1. Geospatial & Meteorological Datasets Used

| Dataset | Source / Endpoint | Native Resolution | Coverage Used | Role in Analysis | Licence |
|---|---|---|---|---|---|
| **Copernicus DEM GLO-30** | AWS Open Data (`copernicus-dem-30m.s3.amazonaws.com`, tiles `N43_E076`, `N43_E077`) | `1 arc-sec` (`~30 m`), EGM2008 | `70.2 km²` window + `6 km` horizon buffer | Primary elevation, slope, aspect, 72-azimuth horizon, sky-view factor & piste routing | Copernicus DEM Licence (free, attribution) |
| **Sentinel-2 L2A** | Element84 Earth Search STAC (`sentinel-2-l2a`, MGRS tile `43TFH`, cloud `<15%`) | `10 m` (`B03, B08`), `20 m` (`B11, SCL`) | **115 scenes** (`112` dates), 4 winters `2022/23–2025/26` + Nov 2026 | 20 m snow persistence, observed snow-season duration, break count & December shadow audit | Copernicus Sentinel Data Terms (ESA) |
| **Landsat 8/9 C2 L2** | Microsoft Planetary Computer STAC (`landsat-c2-l2`, paths `149/030`, `150/030`) | `30 m` resampled to `20 m` UTM grid | **77 scenes** (`25` same-day Sentinel-2 pairs, `8.4M` pixels) | Independent cross-sensor validation of Sentinel-2 NDSI snow masks (`r = 0.969`) | USGS Public Domain |
| **NASADEM & ALOS AW3D30** | Microsoft Planetary Computer STAC (`nasadem`, `alos-dem`) | `~30 m`, EGM96 | Full `70.2 km²` window + `6 km` buffer | Multi-DEM stress test of slope, horizon & insolation ranking stability | NASA Public Domain / JAXA Free Usage |
| **ERA5-Land & ERA5** | Open-Meteo Historical Archive API (`archive-api.open-meteo.com`, `77.004°E, 43.142°N`) | `~9 km` (ERA5-Land T/RH), `~31 km` (ERA5 P/precip), `2,235 m` cell | **30,648 hourly steps** (`2022-11-01` to `2026-04-30`) | Hourly psychrometric wet-bulb snowmaking hours, thaw days & rain-on-snow days | Copernicus C3S Licence |
| **OpenStreetMap** | Overpass API (`76.85–77.30°E, 43.00–43.25°N`) | Vector lines & nodes | `21` existing lifts (`21.1 km`), `32` pistes, named peaks/saddles | Landmark verification & Shymbulak / Oi-Qaragai benchmark envelopes | ODbL © OpenStreetMap contributors |

---

## 2. Published Project & Engineering Reference Parameters

* **Almaty SuperSki / Kok Zhailau Masterplan Parameters (`src/config.py`):**
  * Kazakh Tourism Development Board Release (18 Nov 2026) & General Plan Sheet 3 (`docs/general_plan_sheet3_reference.jpg`): **`60 km` of pistes**, **`16` lifts** (`11` cableways; press April 2026 cited `17` lifts), **`10.6%` green / `50.3%` blue / `22.7%` red / `16.4%` black** (`60.9%` green+blue; press cited `~70%`), **`70%` snowmaking coverage**, up to **`10,000` skiers/day**, **`1,022 ha`** project territory (`~20 ha` built-up), target opening **December 2028**.
* **Snowmaking Hardware, Thermodynamics & Cost Benchmarks (`src/snowmaking.py`):**
  * **Snowpack physics:** Compacted machine-snow base `0.35 m` (`0.30–0.40 m` swept), density `420 kg/m³`, sublimation/evaporation/drift loss `10%` (Hanzer et al., 2014, *The Cryosphere*; Olefs et al., 2010), seasonal resurfacing `+40%` of base water.
  * **Hardware curves & commercial snowcat-spread spacing:** Fixed snow lances (`78 m` spacing, `4 kW`, active $\le -2.5\,^\circ\text{C}$ wet bulb, `1.2–6.0 m³/h` water) and tower fan guns (`135 m` spacing, `22 kW`, active $\le -2.0\,^\circ\text{C}$ wet bulb, `3.2–20.0 m³/h` water), representative of TechnoAlpin `TL4/TL8` & `TF10/TR10` systems with PistenBully snowcat spreading (`~11.4 units/km` — calibrated to Shymbulak's `~40–45` guns and KTD's announced `~500` snowmakers / `~65` fan guns for a `70%` build) at `75%` operational duty factor.
  * **Cost ranges (USD):** Automated fan gun + hydrant `$38k–$48k`; snow lance + hydrant `$12k–$17k`; high-pressure ductile-iron water/air/power line & trenching `$165k–$245k/km`; pumping/cooling/SCADA station `$3,200–$4,600 per m³/h`; lined mountain buffer pond `$24–$40/m³`; Almaty commercial/industrial power tariff `$0.065–$0.095/kWh` (`~32–45 KZT/kWh`).
