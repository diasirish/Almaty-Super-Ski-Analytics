"""Open the Kok Zhailau operating area, lifts, pistes, and snowmakers in QGIS.

QGIS -> Plugins -> Python Console -> paste this whole file -> Enter.
Styles pistes by difficulty (Green / Blue / Red / Black) and slope_deg by
ski-gradient bands so you can delete, reshape, or draw new pistes directly on
`05_potential_pistes.geojson`, save, and run:
    python src/pipeline_pistes.py --from-geojson && python src/pipeline_snowmaking.py
"""
import os
from qgis.core import (
    QgsCategorizedSymbolRenderer,
    QgsColorRampShader,
    QgsCoordinateReferenceSystem,
    QgsFillSymbol,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsProject,
    QgsRasterLayer,
    QgsRasterShader,
    QgsRendererCategory,
    QgsSingleBandPseudoColorRenderer,
    QgsVectorLayer,
)
from PyQt5.QtGui import QColor
from qgis.utils import iface

D = os.path.dirname(os.path.abspath(__file__)) if "__file__" in dir() else \
    "/Users/diasirishev/Desktop/CodeBase/kok-zhailay/kok-zhailau-ski-terrain-analytics/qgis"

proj = QgsProject.instance()
proj.setCrs(QgsCoordinateReferenceSystem("EPSG:32643"))


def add_raster(path, name, visible=True):
    lyr = QgsRasterLayer(os.path.join(D, path), name)
    if not lyr.isValid():
        print("  ! could not load", path)
        return None
    proj.addMapLayer(lyr)
    proj.layerTreeRoot().findLayer(lyr.id()).setItemVisibilityChecked(visible)
    return lyr


def add_vector(path, name, symbol=None, visible=True):
    lyr = QgsVectorLayer(os.path.join(D, path), name, "ogr")
    if not lyr.isValid():
        print("  ! could not load", path)
        return None
    if symbol is not None:
        lyr.renderer().setSymbol(symbol)
        lyr.triggerRepaint()
    proj.addMapLayer(lyr)
    proj.layerTreeRoot().findLayer(lyr.id()).setItemVisibilityChecked(visible)
    return lyr


esri = ("type=xyz&zmin=0&zmax=19&url=https://server.arcgisonline.com/ArcGIS/rest/"
        "services/World_Imagery/MapServer/tile/%7Bz%7D/%7By%7D/%7Bx%7D")
sat = QgsRasterLayer(esri, "Esri satellite imagery", "wms")
if sat.isValid():
    proj.addMapLayer(sat)

add_raster("hillshade.tif", "hillshade (Copernicus DEM GLO-30)", visible=True)

# Style slope_deg.tif by ski difficulty gradient thresholds (toggle on while drawing pistes!)
slp = add_raster("slope_deg.tif", "slope classes (<=8.5 green, <=19.3 blue, <=31 red, >31 black)", visible=False)
if slp is not None:
    shader = QgsRasterShader()
    ramp = QgsColorRampShader()
    ramp.setColorRampType(QgsColorRampShader.Discrete)
    ramp.setColorRampItemList([
        QgsColorRampShader.ColorRampItem(8.5, QColor(46, 204, 113, 150), "Green terrain (<=8.5 deg / 15%)"),
        QgsColorRampShader.ColorRampItem(19.3, QColor(52, 152, 219, 150), "Blue terrain (8.5-19.3 deg / 35%)"),
        QgsColorRampShader.ColorRampItem(31.0, QColor(231, 76, 60, 150), "Red terrain (19.3-31 deg / 60%)"),
        QgsColorRampShader.ColorRampItem(90.0, QColor(44, 62, 80, 165), "Black / steep (>31 deg)"),
    ])
    shader.setRasterShaderFunction(ramp)
    slp.setRenderer(QgsSingleBandPseudoColorRenderer(slp.dataProvider(), 1, shader))
    slp.triggerRepaint()

add_vector("04_osm_lifts_and_pistes.geojson", "existing lifts and pistes (OSM)",
           QgsLineSymbol.createSimple({"color": "80,80,80,180", "width": "0.4"}), visible=False)

add_vector("operating_area.geojson", "operating area boundary (1,634 ha approx.)",
           QgsFillSymbol.createSimple({"color": "255,106,0,18", "outline_color": "255,106,0,255",
                                       "outline_width": "0.9"}))

add_vector("07_potential_lifts.geojson", "potential ski lifts (14 closed-loop lines)",
           QgsLineSymbol.createSimple({"color": "17,17,17,255", "width": "0.8", "line_style": "dash"}))

pistes_lyr = add_vector("05_potential_pistes.geojson", ">>> EDIT PISTES: 05_potential_pistes <<<")
if pistes_lyr is not None:
    cats = []
    for diff, rgb, w in [
        ("green", "30,168,74,255", "1.1"),
        ("blue",  "29,112,184,255", "1.1"),
        ("red",   "217,56,41,255", "1.0"),
        ("black", "26,26,26,255", "1.0"),
    ]:
        sym = QgsLineSymbol.createSimple({"color": rgb, "width": w})
        cats.append(QgsRendererCategory(diff, sym, diff.capitalize()))
    pistes_lyr.setRenderer(QgsCategorizedSymbolRenderer("difficulty", cats))
    pistes_lyr.triggerRepaint()

add_vector("06_snowmaker_placements.geojson", "snowmaker placements",
           QgsMarkerSymbol.createSimple({"name": "circle", "color": "217,4,41,220",
                                         "outline_color": "255,255,255,255", "size": "1.5"}), visible=False)

add_vector("02_masterplan_control_points.geojson", "general-plan landmarks",
           QgsMarkerSymbol.createSimple({"name": "circle", "color": "255,212,0,255",
                                         "outline_color": "0,0,0,255", "size": "3.2"}))

if pistes_lyr is not None:
    iface.setActiveLayer(pistes_lyr)
    iface.mapCanvas().setExtent(pistes_lyr.extent())
    iface.mapCanvas().refresh()

print("""
Loaded closed-loop Kok Zhailau network in QGIS!
To edit or add pistes manually:
  1. Layer '>>> EDIT PISTES: 05_potential_pistes <<<' is active (turn on 'slope classes' raster if helpful).
  2. Click Toggle Editing (pencil icon) -> delete, reshape, or Add Line Feature (set 'difficulty' to green/blue/red/black).
  3. Save Layer Edits, then run:
       python src/pipeline_pistes.py --from-geojson && python src/pipeline_snowmaking.py
""")
