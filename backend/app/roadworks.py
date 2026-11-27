"""Works on the track (Yo'l xo'jaligi): where the stretch of a track worker's protocol lies.

A stretch runs from one km post / picket to another. The worker clicks the map twice; each click takes the mark
nearest to it, of the marks the map shows this user (the AISUP ones in the Toshkent MTU, the counted ones elsewhere).
The track between the two marks is then drawn:
  * through the AISUP marks standing between them, when both are marks of one track (app.aisup_km);
  * else along the map's lines (app.chainage), by the shortest way from one mark to the other. The lines are joined
    where one ends on another, so a stretch may pass a junction from line to line.
Two marks no track joins (or only by a long way round) are refused: "no_track".
"""
import heapq
import re
import math
import threading

from . import aisup_km, chainage

PICK_M = 700       # a click takes the km post / picket nearest to it within this distance
MAX_KM = 300       # a longer stretch is a slip of the hand, not one work
LINE_KM = 0.3      # a mark this close to a map line stands on it
JOIN_KM = 0.05     # a line ending this close to another line is joined to it there
ROUND_WAY = (3.0, 3.0)  # a way along the lines longer than straight distance * [0] + [1] km is a way round, not the stretch


def _m(a, b) -> float:
    return math.hypot(a[0] - b[0], (a[1] - b[1]) * math.cos(math.radians(a[0]))) * 111200


def length_m(path) -> int:
    return int(round(sum(_m(a, b) for a, b in zip(path, path[1:]))))


def nearest_mark(u, lat: float, lng: float) -> dict | None:
    """The km post / picket nearest to the point, as the map shows it to this user: {km, lat, lng, id?, line?}."""
    from .routers.map_routes import km_marks
    dy = PICK_M / 111200
    dx = dy / max(0.2, math.cos(math.radians(lat)))
    best = None
    for k in km_marks(line=None, pickets=True, bbox=f"{lng - dx},{lat - dy},{lng + dx},{lat + dy}", every=None, u=u):
        if k.get("hidden"):
            continue  # switched off: admins see it grey, nobody works by it
        d = _m((lat, lng), (k["lat"], k["lng"]))
        if d <= PICK_M and (best is None or d < best[0]):
            best = (d, k)
    if not best:
        return None
    k = best[1]
    return {"km": round(float(k["km"]), 3), "lat": round(k["lat"], 6), "lng": round(k["lng"], 6),
            "id": k.get("id") if k.get("source") == "aisup" else None, "line": k.get("line")}


# ---------- an end of a stretch typed in ----------
def parse_km(q: str) -> float | None:
    """The chainage of a typed end: "3430" (km post), "3430 ПК3" / "3430 km pk 3" (picket 3 = km 3430.3),
    "3430+250" (rounded to the picket: the marks stand every 100 m), "3430.3". None when it is not a km."""
    s = re.sub(r"\s+", " ", (q or "").strip().lower().replace("км", " ").replace("km", " ")).strip()
    mm = re.fullmatch(r"(\d{1,5}) ?(?:пк|pk|пикет|piket) ?(\d)", s)
    if mm:
        return int(mm[1]) + int(mm[2]) / 10
    mm = re.fullmatch(r"(\d{1,5}) ?\+ ?(\d{1,4})", s)
    if mm:
        return round(int(mm[1]) + min(int(mm[2]), 999) / 1000, 1)
    mm = re.fullmatch(r"(\d{1,5})(?:[.,](\d))?", s)
    if mm:
        return int(mm[1]) + int(mm[2] or 0) / 10
    return None


def find_km(u, km: float) -> list[dict]:
    """Every place where the km post / picket `km` stands, as the map shows it to this user (the numbers repeat on
    different lines: each of them is one place)."""
    from .routers.map_routes import km_marks
    post = math.floor(km + 1e-6)
    posts = [k for k in km_marks(line=None, pickets=False, bbox="55,37,74,46", every=1, u=u)
             if not k.get("hidden") and abs(k["km"] - post) < 1e-6]
    if abs(km - post) < 1e-6:
        found = posts
    else:  # a picket: it stands within about a km of its post
        found, d = [], 0.015
        for p in posts:
            near = [k for k in km_marks(line=None, pickets=True, bbox=f"{p['lng'] - d * 1.4},{p['lat'] - d},{p['lng'] + d * 1.4},{p['lat'] + d}", every=None, u=u)
                    if not k.get("hidden") and abs(k["km"] - km) < 1e-6]
            if near:
                found.append(min(near, key=lambda k: _m((p["lat"], p["lng"]), (k["lat"], k["lng"]))))
    out, seen = [], set()
    for k in found:
        key = (round(k["lat"], 4), round(k["lng"], 4))
        if key not in seen:
            seen.add(key)
            out.append({"km": round(float(k["km"]), 3), "lat": round(k["lat"], 6), "lng": round(k["lng"], 6),
                        "id": k.get("id") if k.get("source") == "aisup" else None, "line": k.get("line")})
    return out


# ---------- the map's lines as a network ----------
_lock = threading.Lock()
_net: dict = {"lines": None}


def _network() -> dict:
    """{"stops": {line id: [km along, ...]}, "joins": {(line id, along): [(line id, along), ...]}}: the places where a
    line may be left - its ends and the points where another line ends on it. Built once for a set of lines."""
    lines = chainage.state()["lines"]
    with _lock:
        if _net["lines"] is lines:
            return _net
    stops = {ln.id: {0.0, round(ln.total, 4)} for ln in lines.values()}
    joins: dict = {}
    for ln in lines.values():
        for along, end in ((0.0, ln.c[0]), (round(ln.total, 4), ln.c[-1])):
            for o in lines.values():
                if o is ln or not o.near(end[1], end[0], 0.01):
                    continue
                d, at = o.project(end[1], end[0])
                if d <= JOIN_KM:
                    at = round(at, 4)
                    stops[o.id].add(at)
                    joins.setdefault((ln.id, along), []).append((o.id, at))
                    joins.setdefault((o.id, at), []).append((ln.id, along))
    with _lock:
        _net.update(lines=lines, stops={k: sorted(v) for k, v in stops.items()}, joins=joins)
        return _net


def _route(a: dict, b: dict) -> tuple[list, str] | None:
    """The shortest way along the lines from point a to point b: ([[lat, lng], ...], id of the line it starts on)."""
    net = _network()
    lines, stops, joins = net["lines"], net["stops"], net["joins"]

    def on(p):  # the lines the point stands on: [(line, km off it, km along it)]
        out = []
        for ln in lines.values():
            if ln.near(p["lat"], p["lng"], 0.01):
                d, along = ln.project(p["lat"], p["lng"])
                if d <= LINE_KM:
                    out.append((ln, d, round(along, 4)))
        return out

    starts, ends = on(a), on(b)
    if not starts or not ends:
        return None
    # the ends of the stretch are stops of their own on the lines they stand on, for this search only
    mine: dict = {}
    for ln, _d, along in starts + ends:
        mine.setdefault(ln.id, set()).add(along)
    goal = {(ln.id, along): d for ln, d, along in ends}

    def around(node):
        lid, along = node
        s = stops[lid] if lid not in mine else sorted(set(stops[lid]) | mine[lid])
        i = s.index(along) if along in s else -1
        if i > 0:
            yield (lid, s[i - 1]), along - s[i - 1]
        if 0 <= i < len(s) - 1:
            yield (lid, s[i + 1]), s[i + 1] - along
        for other in joins.get(node, ()):
            yield other, 0.0

    # a mark standing between two lines takes the nearer one: the way to a line counts double
    heap = [(d * 2, n, (ln.id, along), None) for n, (ln, d, along) in enumerate(starts)]
    heapq.heapify(heap)
    came, n, found = {}, len(heap), None
    while heap:
        cost, _n, node, prev = heapq.heappop(heap)
        if node in came:
            continue
        came[node] = prev
        if node == "end":
            found = prev
            break
        if node in goal:
            n += 1
            heapq.heappush(heap, (cost + goal[node] * 2, n, "end", node))
        for nxt, w in around(node):
            if nxt not in came:
                n += 1
                heapq.heappush(heap, (cost + w, n, nxt, node))
    if found is None:
        return None
    nodes = [found]
    while came[nodes[-1]] is not None:
        nodes.append(came[nodes[-1]])
    nodes.reverse()
    path = []
    for (l0, a0), (l1, a1) in zip(nodes, nodes[1:]):
        if l0 == l1:  # (a step from line to line at a join has no length)
            path += [p for p in lines[l0].sub(a0, a1) if not path or p != path[-1]]
    return (path, nodes[0][0]) if len(path) > 1 else None


def stretch(a: dict, b: dict) -> tuple[list, str | None] | str:
    """([[lat, lng], ...] from mark a to mark b, the map line it starts on or None), or an error code."""
    direct = _m((a["lat"], a["lng"]), (b["lat"], b["lng"]))
    if direct < 1:
        return "same"
    path, line = None, None
    if a.get("id") and b.get("id"):
        path = aisup_km.between(a["id"], b["id"])
    if not path:
        got = _route(a, b)
        if got and length_m(got[0]) <= direct * ROUND_WAY[0] + ROUND_WAY[1] * 1000:
            path, line = got
    if not path or len(path) < 2:
        return "no_track"
    path = [[round(p[0], 6), round(p[1], 6)] for p in path]
    if length_m(path) > MAX_KM * 1000:
        return "too_long"
    return path, line


# ---------- the classification of the tracks ----------
# parameter -> its values (the keys the frontend names and colours); the parameters are independent of each other
CLASSES = {
    "type": ["double_el", "double", "single_el", "single", "station", "border"],
    "electric": ["yes", "no"],
    "fence": ["none", "wire", "metal"],
}
CUT_TOL_M = 25    # a point of an earlier stretch this close to the new one lies under it (parallel tracks are further)
CUT_STEP_M = 10   # an earlier stretch is probed this often for where it runs under the new one
MIN_PIECE_M = 20  # what is left of an earlier stretch shorter than this is dropped


def bbox(path) -> tuple[float, float, float, float]:
    lats, lngs = [p[0] for p in path], [p[1] for p in path]
    return min(lats), min(lngs), max(lats), max(lngs)


def _boxes_meet(a, b, pad: float) -> bool:
    return a[0] - pad <= b[2] and b[0] - pad <= a[2] and a[1] - pad <= b[3] and b[1] - pad <= a[3]


class _Near:
    """Is a point within CUT_TOL_M of a polyline: its segments filed in a grid."""
    CELL = 0.002  # degrees, about 200 m

    def __init__(self, path):
        self.g: dict = {}
        pad = CUT_TOL_M / 111200 * 2
        for a, b in zip(path, path[1:]):
            for y in range(math.floor((min(a[0], b[0]) - pad) / self.CELL), math.floor((max(a[0], b[0]) + pad) / self.CELL) + 1):
                for x in range(math.floor((min(a[1], b[1]) - pad) / self.CELL), math.floor((max(a[1], b[1]) + pad) / self.CELL) + 1):
                    self.g.setdefault((y, x), []).append((a, b))

    def __call__(self, p) -> bool:
        k = math.cos(math.radians(p[0]))
        for a, b in self.g.get((math.floor(p[0] / self.CELL), math.floor(p[1] / self.CELL)), ()):
            ax, ay = (a[1] - p[1]) * k, a[0] - p[0]
            dx, dy = (b[1] - a[1]) * k, b[0] - a[0]
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L2))
            if math.hypot(ax + dx * t, ay + dy * t) * 111200 <= CUT_TOL_M:
                return True
        return False


def cut(old, new) -> list[tuple[list, bool, bool]] | None:
    """The parts of the stretch `old` that do not run under the stretch `new`: [(path, starts at a cut, ends at a cut)].
    None when the two do not meet at all (the old stretch stays as it is)."""
    if not _boxes_meet(bbox(old), bbox(new), CUT_TOL_M / 111200 * 2):
        return None
    near = _Near(new)
    probes = []  # (point, is a vertex of the old stretch, lies under the new one)
    for i, (a, b) in enumerate(zip(old, old[1:])):
        n = max(1, int(_m(a, b) / CUT_STEP_M))
        for j in range(0 if i == 0 else 1, n + 1):
            p = a if j == 0 else b if j == n else [a[0] + (b[0] - a[0]) * j / n, a[1] + (b[1] - a[1]) * j / n]
            probes.append(([round(p[0], 6), round(p[1], 6)], j in (0, n), near(p)))
    if not any(x[2] for x in probes):
        return None
    pieces, i = [], 0
    while i < len(probes):
        if probes[i][2]:
            i += 1
            continue
        j = i
        while j + 1 < len(probes) and not probes[j + 1][2]:
            j += 1
        # the piece reaches the edge of the new stretch: it takes the probe under it on either side
        lo, hi = max(i - 1, 0), min(j + 1, len(probes) - 1)
        pts = [probes[k][0] for k in range(lo, hi + 1) if k in (lo, hi) or probes[k][1]]
        pieces.append((pts, lo < i, hi > j))
        i = j + 1
    return [(p, s, e) for p, s, e in pieces if len(p) > 1 and length_m(p) >= MIN_PIECE_M]


def middle(path) -> list[float]:
    """The point half-way along the stretch: the place of its warning sign, and what tells its MTU."""
    half, acc = length_m(path) / 2, 0.0
    for p, q in zip(path, path[1:]):
        d = _m(p, q)
        if acc + d >= half and d > 0:
            t = (half - acc) / d
            return [round(p[0] + (q[0] - p[0]) * t, 6), round(p[1] + (q[1] - p[1]) * t, 6)]
        acc += d
    return list(path[len(path) // 2])
