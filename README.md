# Bengaluru AI Road Safety Platform — Integrated

Flask-based road safety analytics platform with Detection 9 road network integration.

## What changed from the original webapp

### Road Network (Detection 9 Integration)
- `static/geojson/road_network.geojson` — **Replaced** with real OSMnx-derived geometry from Detection 9 (2,842 segments vs 1,112 synthetic)
- `datasets/unified_platform_data.csv` — **Replaced** with 2,842-row dataset using real road names, coordinates, and classes from Detection 9
- `road_network/` — **New folder** containing Detection 9 source files: `bengaluru_road_segments.geojson`, `bengaluru_roads_classified.geojson`, `bengaluru_road_segments.csv`
- `static/road_network_visualization.html` — **New** embedded Detection 9 Leaflet HTML map

### Backend changes
- `backend/app.py` — Added `/road_network/<filename>` route to serve Detection 9 GeoJSON/CSV downloads
- `backend/routes.py` — Added `/api/road-network/stats` endpoint; increased default render cap to 2,000 segments

### Frontend changes
- `templates/index.html` — Added **🛣️ Road Network** tab (Tab 9) with iframe embed + KPI strip + download buttons; updated footer
- `static/js/charts.js` — Added `Urban` road type to `ROAD_TYPE_PALETTE`
- `static/js/map.js` — Added `Urban` type to legend order and detail panel type colors
- `static/js/sidebar.js` — Added `Urban` to road type filter legend
- `static/js/tabs/roadnetTab.js` — **New** JS module powering the Road Network tab
- `static/js/main.js` — Wired in `RoadNetTab.init()`

## Running the app

```bash
pip install -r requirements.txt
python run.py
```

Open http://localhost:5000

## Road network segment ID mapping

| Detection 9 class | `road_type` in dataset | Color |
|---|---|---|
| National Highway | Highway | 🟡 yellow |
| State Highway | Arterial | 🟠 orange |
| Urban Road | Urban | 🔵 blue |

Segment IDs 1–2,842 (numeric) map 1:1 to the GeoJSON features in `static/geojson/road_network.geojson`.
