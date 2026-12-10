"""Open the Kok Zhailau operating area, potential pistes, and snowmaker layout in QGIS.

QGIS -> Plugins -> Python Console -> paste this whole file -> Enter.
Nothing here writes to disk; it only adds layers to the current project.
"""
import os
from qgis.core import (QgsProject, QgsVectorLayer, QgsRasterLayer,
                       QgsCoordinateReferenceSystem, QgsFillSymbol,
                       QgsLineSymbol, QgsMarkerSymbol)
from qgis.utils import iface

D = os.path.dirname(os.path.abspath(__file__)) if "__file__" in dir() else \
    "/Users/diasirishev/Desktop/CodeBase/kok-zhailay/kok-zhailau-ski-terrain-analytics/qgis"

proj = QgsProject.instance()
proj.setCrs(QgsCoordinateReferenceSystem("EPSG:32643"))

def add_raster(path, name, visible=True):
    lyr = QgsRasterLayer(os.path.join(D, path), name)
    if not lyr.isValid():
        print("  ! could not load", path); return None
    proj.addMapLayer(lyr)
    proj.layerTreeRoot().findLayer(lyr.id()).setItemVisibilityChecked(visible)
    return lyr

def add_vector(path, name, symbol=None, visible=True):
    lyr = QgsVectorLayer(os.path.join(D, path), name, "ogr")
    if not lyr.isValid():
        print("  ! could not load", path); return None
    if symbol is not None:
        lyr.renderer().setSymbol(symbol); lyr.triggerRepaint()
    proj.addMapLayer(lyr)
    proj.layerTreeRoot().findLayer(lyr.id()).setItemVisibilityChecked(visible)
    return lyr

esri = ("type=xyz&zmin=0&zmax=19&url=https://server.arcgisonline.com/ArcGIS/rest/"
        "services/World_Imagery/MapServer/tile/%7Bz%7D/%7By%7D/%7Bx%7D")
sat = QgsRasterLayer(esri, "Esri satellite imagery", "wms")
if sat.isValid():
    proj.addMapLayer(sat)

add_raster("slope_deg.tif", "slope (deg)", visible=False)
add_raster("hillshade.tif", "hillshade (Copernicus DEM GLO-30)")

add_vector("04_osm_lifts_and_pistes.geojson", "existing lifts and pistes (OSM)",
           QgsLineSymbol.createSimple({"color": "40,40,40,255", "width": "0.5"}))
add_vector("03_reference_extents.geojson", "compute window extent",
           QgsFillSymbol.createSimple({"color": "0,0,0,0", "outline_color": "120,120,120,255",
                                       "outline_width": "0.3", "outline_style": "dash"}))
add_vector("05_potential_pistes.geojson", "potential 61.7 km piste corridors",
           QgsLineSymbol.createSimple({"color": "29,112,184,255", "width": "0.9"}))
add_vector("06_snowmaker_placements.geojson", "snowmaker placements (1,145 positions)",
           QgsMarkerSymbol.createSimple({"name": "circle", "color": "217,4,41,220",
                                         "outline_color": "255,255,255,255", "size": "1.6"}))
add_vector("02_masterplan_control_points.geojson", "general-plan control points",
           QgsMarkerSymbol.createSimple({"name": "circle", "color": "255,212,0,255",
                                         "outline_color": "0,0,0,255", "size": "3.4"}))
edit = add_vector("operating_area.geojson", "operating area boundary (1,776 ha)",
                  QgsFillSymbol.createSimple({"color": "255,106,0,25", "outline_color": "255,106,0,255",
                                              "outline_width": "0.9"}))

if edit is not None:
    iface.setActiveLayer(edit)
    iface.mapCanvas().setExtent(edit.extent()); iface.mapCanvas().refresh()
    iface.zoomToActiveLayer()

print("Loaded Kok Zhailau terrain, operating boundary, 18 potential pistes, and 1,145 snowmaker positions.")
