"""Builds backend/app/aisup_km_toshkent.json: the real km posts and pickets of the Toshkent MTU, from the AISUP map
(aisup.das-uty.uz -> Xarita, layer "km-pickets").

The AISUP dump ({"fields": [...], "points": [[type, id, kmName, label, lat, lng, isBoundary, owned], ...]}) covers all
MTUs, but only the Toshkent one has been checked against the scheme, so only the points inside its territory
(app/mtu_territories.json) are kept. Switches, dead ends, signals and service-area ends are dropped.

Each track of a double line has its own post in AISUP: the posts of one km / picket within MERGE_M of each other
become one mark, standing between the tracks. Nothing else is changed: the marks are AISUP's, as they are.

The marks are written as chains: the marks of one track in the order they stand along it (post 3357, PK1 .. PK9,
post 3358, ...). The km editor needs the order: a km post moved by hand takes its pickets along (app.aisup_km).

Run it from backend/ when there is a new dump; the result is committed to the repository:

    python tools/make_aisup_toshkent.py path/to/aisup_km_pickets.json app/aisup_km_toshkent.json
"""
import collections
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.stdout.reconfigure(encoding="utf-8")
from app import scope  # noqa: E402
from app.mtu_toshkent import MTU_CODE  # noqa: E402

KINDS = {"FULL_KM": "km", "PARTIAL_KM": "km", "100M": "pk"}
M = 111200.0       # metres in a degree of latitude
MERGE_M = 300      # the posts of the same km / picket closer than this (parallel tracks) are one mark
LINK_M = 260       # the next mark of a track is looked for this far (a 2 km long "km" has its pickets 200 m apart)
CELL = 0.004       # degrees: grid of the search index


def dist(a, b):
    return math.hypot((a["lat"] - b["lat"]) * M, (a["lng"] - b["lng"]) * M * math.cos(math.radians(a["lat"])))


def merge(points):
    """One mark for the posts of the same km / picket that stand within MERGE_M: their middle."""
    groups = {}
    for k, pk, lat, lng in points:
        same = groups.setdefault((k, pk), [])
        for g in same:
            if dist({"lat": g["lat"] / g["n"], "lng": g["lng"] / g["n"]}, {"lat": lat, "lng": lng}) <= MERGE_M:
                g.update(lat=g["lat"] + lat, lng=g["lng"] + lng, n=g["n"] + 1)
                break
        else:
            same.append({"lat": lat, "lng": lng, "n": 1})
    # seq: the marks of a track follow one another by 1 (post 3357 = 33570, "3358 PK1" = 33571, ...)
    return [{"k": k, "pk": pk, "lat": round(g["lat"] / g["n"], 6), "lng": round(g["lng"] / g["n"], 6),
             "seq": k * 10 if not pk else (k - 1) * 10 + pk} for (k, pk), same in groups.items() for g in same]


class Index:
    def __init__(self, pts):
        self.g = collections.defaultdict(list)
        for p in pts:
            self.g[(p["seq"], math.floor(p["lat"] / CELL), math.floor(p["lng"] / CELL))].append(p)

    def near(self, p, seq, radius):
        """[(metres, point)] of the points with this seq within radius of p, nearest first."""
        cy, cx, n = math.floor(p["lat"] / CELL), math.floor(p["lng"] / CELL), int(radius / (CELL * M * 0.74)) + 1
        out = []
        for dy in range(-n, n + 1):
            for dx in range(-n, n + 1):
                for q in self.g.get((seq, cy + dy, cx + dx), ()):
                    if q is not p:
                        d = dist(p, q)
                        if d <= radius:
                            out.append((d, q["n"], q))
        return [(d, q) for d, _n, q in sorted(out)]


def link(pts):
    """Chains: lists of points in the order they stand along a track. A point's next is the mark seq + 1 nearest to
    100 m away, when that mark sees this point as its previous one the same way."""
    idx = Index(pts)

    def best(p, seq):
        c = idx.near(p, seq, LINK_M)
        return min(c, key=lambda x: (abs(x[0] - 100), x[1]["n"]))[1] if c else None

    for p in pts:
        p["next"] = p["prev"] = None
    for p in pts:
        q = best(p, p["seq"] + 1)
        if q is not None and best(q, q["seq"] - 1) is p:
            p["next"], q["prev"] = q, p
    chains = []
    for p in pts:
        if p["prev"] is None:
            chain = [p]
            while chain[-1]["next"] is not None:
                chain.append(chain[-1]["next"])
            chains.append(chain)
    return chains


def main(src, dst):
    with open(src, encoding="utf-8") as f:
        data = json.load(f)
    i = {name: n for n, name in enumerate(data["fields"])}
    points = set()
    for p in data["points"]:
        kind = KINDS.get(p[i["type"]])
        if not kind:
            continue
        try:
            km = int(p[i["kmName"]])
        except (TypeError, ValueError):
            continue
        lat, lng = round(p[i["lat"]], 6), round(p[i["lng"]], 6)
        if scope.area_code(lat, lng) != MTU_CODE:
            continue
        pk = 0
        if kind == "pk":
            mm = re.search(r"(\d+)", p[i["label"]] or "")
            pk = int(mm[1]) if mm else 0
            if not 1 <= pk <= 9:
                continue
        points.add((km, pk, lat, lng))
    marks = merge(sorted(points))
    for n, p in enumerate(marks):
        p["n"] = n
    chains = link(marks)
    chains.sort(key=lambda c: (-len(c), c[0]["k"], c[0]["pk"], c[0]["lat"]))

    out = {"source": "AISUP map (aisup.das-uty.uz), layer km-pickets", "collected": data.get("collected"), "mtu": MTU_CODE,
           "fields": ["km", "pk", "lat", "lng"], "chains": [[[p["k"], p["pk"], p["lat"], p["lng"]] for p in c] for c in chains]}
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{len(points)} points in the {MTU_CODE} territory -> {sum(1 for p in marks if not p['pk'])} km posts,"
          f" {sum(1 for p in marks if p['pk'])} pickets in {len(chains)} chains"
          f" ({sum(1 for c in chains if len(c) == 1)} single marks, the longest {len(chains[0])} marks) -> {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
