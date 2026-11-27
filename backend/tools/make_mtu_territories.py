"""Builds backend/app/mtu_territories.json: the territory of every MTU as the union of its regions.

Run it only when the list of regions of an MTU changes (REGIONS below); the result is committed to the repository
and the application needs neither this script nor shapely.

    pip install shapely
    curl -L -o adm1.geojson https://github.com/wmgeolab/geoBoundaries/raw/main/releaseData/gbOpen/UZB/ADM1/geoBoundaries-UZB-ADM1.geojson
    python backend/tools/make_mtu_territories.py adm1.geojson backend/app/mtu_territories.json

Source of the boundaries: geoBoundaries UZB ADM1 (www.geoboundaries.org), derived from OpenStreetMap, ODbL.
"""
import json, sys, sqlite3
sys.stdout.reconfigure(encoding="utf-8")
from shapely.geometry import shape, Point, mapping
from shapely.ops import unary_union

REGIONS = {  # which regions make up each MTU
    "MTU-1": ["UZ-TK", "UZ-TO", "UZ-SI", "UZ-JI"],   # Toshkent city and region, Sirdaryo, Jizzax
    "MTU-2": ["UZ-AN", "UZ-NG", "UZ-FA"],            # Andijon, Namangan, Farg'ona
    "MTU-3": ["UZ-BU", "UZ-NW", "UZ-SA"],            # Buxoro, Navoiy, Samarqand
    "MTU-4": ["UZ-QR", "UZ-XO"],                     # Qoraqalpog'iston, Xorazm
    "MTU-5": ["UZ-QA"],                              # Qashqadaryo
    "MTU-6": ["UZ-SU"],                              # Surxondaryo
}
TOL = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0008
g = json.load(open(sys.argv[1], encoding="utf-8"))
regs = {f["properties"]["shapeISO"]: (f["properties"]["shapeName"], shape(f["geometry"]).buffer(0)) for f in g["features"]}
out, total = {}, 0
EPS = 0.0004  # closes the hair-thin gaps between neighbouring regions before they are merged
for code, isos in REGIONS.items():
    u = unary_union([regs[i][1].buffer(EPS) for i in isos]).buffer(-EPS).simplify(TOL, preserve_topology=True)
    polys = list(u.geoms) if u.geom_type == "MultiPolygon" else [u]
    polys = [p for p in polys if p.area > 2e-5]  # specks left by the merge
    polys.sort(key=lambda p: -p.area)
    rings = []
    for p in polys:
        holes = [h for h in p.interiors if abs(shape({"type": "Polygon", "coordinates": [list(h.coords)]}).area) > 2e-5]
        rings.append([[[round(y, 5), round(x, 5)] for x, y in r.coords] for r in [p.exterior, *holes]])
    n = sum(len(r) for p in rings for r in p)
    total += n
    out[code] = {"regions": [regs[i][0] for i in isos], "polygons": rings}
    print(code, [regs[i][0] for i in isos], "polygons", len(rings), "holes", sum(len(p) - 1 for p in rings), "points", n)
json.dump({"source": "geoBoundaries UZB ADM1 (www.geoboundaries.org, from OpenStreetMap, ODbL)", "mtus": out},
          open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
import os
print("total points", total, "file", os.path.getsize(sys.argv[2]) // 1024, "KB")
