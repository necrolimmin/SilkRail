"""Which MTUs a user may see, and where each MTU lies.

An admin can attach MTUs to a user (users.allowed_mtus). Such a user gets the data of those MTUs only: stations and
everything that hangs on a station, the objects and tracks on the map, the numbers of the dashboard. Admin roles and
users nobody restricted see everything. The check is made here, on the server, for every answer.

The division is strict: an MTU is a set of regions of the country, and its territory is the union of their official
boundaries (mtu_territories.json, built once from the public region boundaries). A point belongs to the MTU whose
territory it lies in; a track is cut exactly where it crosses the border.
"""
import json
import math
import os
import threading

from sqlalchemy.orm import Session

from . import models as m
from .auth import ADMIN_ROLES


def user_mtus(u: m.User) -> set[int] | None:
    """Ids of the MTUs the user is limited to; None = no limit (admins, and users nobody limited).
    An empty set is a limit too: such a user sees no MTU at all (the same rule as for pages)."""
    if u.role in ADMIN_ROLES or u.allowed_mtus is None:
        return None
    if not isinstance(u.allowed_mtus, list):
        return set()  # unreadable value: closed, not open
    return {int(x) for x in u.allowed_mtus if isinstance(x, int) or (isinstance(x, str) and x.isdigit())}


def limited(u: m.User) -> bool:
    return user_mtus(u) is not None


def clean_mtus(db: Session, ids) -> list[int] | None:
    """What is stored on the user: None (= all MTUs) only when no list was given; otherwise the existing MTU ids
    of the list, and an empty list means "no MTU", never "all"."""
    if ids is None:
        return None
    known = {x for (x,) in db.query(m.Mtu.id).all()}
    return sorted({int(x) for x in ids if isinstance(x, int) and not isinstance(x, bool) and x in known})


def stations(q, u: m.User):
    """Narrows a query that has Station in it to the user's MTUs."""
    allowed = user_mtus(u)
    return q if allowed is None else q.filter(m.Station.mtu_id.in_(allowed))


def station_ok(u: m.User, s: m.Station | None) -> bool:
    allowed = user_mtus(u)
    return allowed is None or (s is not None and s.mtu_id in allowed)


def station_ids(db: Session, u: m.User) -> set[int] | None:
    """Ids of the stations the user may see; None = all of them."""
    allowed = user_mtus(u)
    if allowed is None:
        return None
    return {x for (x,) in db.query(m.Station.id).filter(m.Station.mtu_id.in_(allowed)).all()}


def seen_station_ids(db: Session, u: m.User) -> set[int] | None:
    """Stations whose things (cameras, companies...) the user is shown: inside the user's MTUs and, for non-admins,
    not switched off. None = every station (admins)."""
    if u.role in ADMIN_ROLES:
        return None
    q = stations(db.query(m.Station.id).filter(m.Station.is_active), u)
    return {x for (x,) in q.all()}


# ---------- territories: the regions of each MTU ----------
TERRITORIES_FILE = os.path.join(os.path.dirname(__file__), "mtu_territories.json")
BAND = 0.05  # degrees of latitude: the edges of a ring are sorted into bands, a point looks only at its own band
_lock = threading.Lock()
_cache: dict = {}


class _Area:
    """The territory of one MTU: polygons [[outer, hole, ...], ...] of [lat, lng] and a fast "is the point inside"."""

    def __init__(self, code: str, polygons):
        self.code = code
        self.polygons = polygons
        pts = [p for poly in polygons for ring in poly for p in ring]
        self.bbox = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
        self.bands: dict[int, list] = {}
        for poly in polygons:
            for ring in poly:  # even-odd over all rings: a hole takes its inside away again
                for (y1, x1), (y2, x2) in zip(ring, ring[1:] + ring[:1]):
                    if y1 == y2:
                        continue
                    lo, hi = (y1, y2) if y1 < y2 else (y2, y1)
                    for b in range(int(math.floor(lo / BAND)), int(math.floor(hi / BAND)) + 1):
                        self.bands.setdefault(b, []).append((y1, x1, y2, x2))

    def has(self, lat: float, lng: float) -> bool:
        if not (self.bbox[0] <= lat <= self.bbox[2] and self.bbox[1] <= lng <= self.bbox[3]):
            return False
        inside = False
        for y1, x1, y2, x2 in self.bands.get(int(math.floor(lat / BAND)), ()):
            if (y1 > lat) != (y2 > lat) and lng < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
                inside = not inside
        return inside


def _areas() -> dict[str, _Area]:
    """{MTU code: territory}, read once."""
    with _lock:
        if "areas" not in _cache:
            try:
                with open(TERRITORIES_FILE, encoding="utf-8") as f:
                    raw = json.load(f)["mtus"]
            except (OSError, ValueError, KeyError):
                raw = {}  # without the file nothing belongs to any MTU: limited users see nothing, not everything
            _cache["areas"] = {code: _Area(code, x["polygons"]) for code, x in raw.items() if x.get("polygons")}
        return _cache["areas"]


def _mtu_rows() -> dict[str, tuple[int, str]]:
    """{MTU code: (id, colour)} from the database (the codes are the stable key, the ids belong to this database)."""
    with _lock:
        hit = _cache.get("rows")
    if hit is None:
        from .db import SessionLocal
        with SessionLocal() as db:
            hit = {x.code: (x.id, x.color) for x in db.query(m.Mtu).all()}
        if hit:
            with _lock:
                _cache["rows"] = hit
    return hit


def area_code(lat: float, lng: float) -> str | None:
    """Code of the MTU whose territory the point lies in."""
    for code, a in _areas().items():
        if a.has(lat, lng):
            return code
    return None


def polygons(mtu_ids) -> list[dict]:
    """[{mtuId, color, polygons}] of the given MTUs: the exact borders, to draw."""
    rows = {mid: (code, color) for code, (mid, color) in _mtu_rows().items()}
    areas = _areas()
    return [{"mtuId": mid, "color": rows[mid][1], "polygons": areas[rows[mid][0]].polygons}
            for mid in sorted(mtu_ids) if mid in rows and rows[mid][0] in areas]


# ---------- tracks cut at the borders ----------
CUT_STEP = 0.02  # degrees: a long straight stretch is probed this often for a border crossing (about 2 km)


def _cut(coords, code_at):
    """Cuts a line [[lng, lat], ...] into runs lying in one MTU: [(code | None, [[lng, lat], ...]), ...].
    The cut point is found on the border itself (to a few metres) and belongs to both runs."""
    def cross(a, b, ca):  # the last point of a..b that is still in `ca`, found by halving
        lo, hi = 0.0, 1.0
        for _ in range(18):
            mid = (lo + hi) / 2
            if code_at(a[1] + (b[1] - a[1]) * mid, a[0] + (b[0] - a[0]) * mid) == ca:
                lo = mid
            else:
                hi = mid
        t = (lo + hi) / 2
        return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]

    runs, cur_code, cur = [], code_at(coords[0][1], coords[0][0]), [coords[0]]
    for a, b in zip(coords, coords[1:]):
        n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / CUT_STEP))
        prev = a
        for i in range(1, n + 1):
            p = b if i == n else [a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n]
            c = code_at(p[1], p[0])
            if c != cur_code:
                x = cross(prev, p, cur_code)
                cur.append(x)
                runs.append((cur_code, cur))
                cur_code, cur = c, [x]
            if i == n:
                cur.append(b)
            prev = p
    runs.append((cur_code, cur))
    return [(c, r) for c, r in runs if len(r) > 1]


def lines_by_mtu(features) -> list[dict]:
    """The map's lines cut at the MTU borders: features with properties.mtuId and .color.
    A stretch outside every territory (a line that runs through a neighbouring country for a while) stays with the
    MTU it came from, so the line is not torn."""
    rows = _mtu_rows()
    out = []
    for f in features:
        coords = f["geometry"]["coordinates"]
        if len(coords) < 2:
            continue
        runs = _cut(coords, area_code)
        if not any(c in rows for c, _ in runs):
            continue  # the whole line lies outside the country: it belongs to no MTU
        merged, last = [], None
        for i, (c, r) in enumerate(runs):
            if c not in rows:  # abroad: with the MTU before it, or (at the very start) the one after it
                c = last or next(k for k, _ in runs[i:] if k in rows)
            if merged and merged[-1][0] == c:
                merged[-1][1].extend(r[1:])
            else:
                merged.append((c, list(r)))
            last = c
        for c, r in merged:
            mid, color = rows[c]
            props = {k: v for k, v in f["properties"].items() if k not in ("usage", "lengthKm")}
            out.append({"type": "Feature", "properties": {**props, "mtuId": mid, "color": color},
                        "geometry": {"type": "LineString", "coordinates": r}})
    return out


def _pieces():
    """[(line id, mtu id, coords, bbox)] of the per-MTU pieces of the map's lines (built once)."""
    with _lock:
        hit = _cache.get("pieces")
    if hit is None:
        from .routers.map_routes import lines_mtu_geojson
        hit = []
        for f in lines_mtu_geojson()["features"]:
            c, mid = f["geometry"]["coordinates"], f["properties"].get("mtuId")
            if mid is None or len(c) < 2:
                continue
            xs, ys = [p[0] for p in c], [p[1] for p in c]
            hit.append((f["properties"]["id"], mid, c, (min(xs), min(ys), max(xs), max(ys))))
        with _lock:
            _cache["pieces"] = hit
    return hit


def _dist2(c, lat, lng, k):
    """Squared distance (degrees of latitude) from a point to a polyline."""
    best = 1e18
    px, py = lng * k, lat
    for a, b in zip(c, c[1:]):
        ax, ay, bx, by = a[0] * k, a[1], b[0] * k, b[1]
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
        d = (ax + dx * t - px) ** 2 + (ay + dy * t - py) ** 2
        if d < best:
            best = d
    return best


ON_LINE_DEG = 0.02  # a point this close to a line (about 2 km) is "on" it


def point_mtu(lat: float, lng: float, line: str | None = None) -> int | None:
    """Id of the MTU the point belongs to: the territory it lies in. A point outside every territory that stands on
    a known line (a track running abroad for a while) belongs to the MTU that stretch of the line was given."""
    code = area_code(lat, lng)
    if code is not None:
        row = _mtu_rows().get(code)
        return row[0] if row else None
    if not line:
        return None
    k = math.cos(math.radians(lat))
    best, mid = ON_LINE_DEG ** 2, None
    for lid, mtu_id, c, bb in _pieces():
        if lid != line or not (bb[0] - 0.05 <= lng <= bb[2] + 0.05 and bb[1] - 0.05 <= lat <= bb[3] + 0.05):
            continue
        d = _dist2(c, lat, lng, k)
        if d < best:
            best, mid = d, mtu_id
    return mid


def point_ok(u: m.User, lat: float, lng: float, line: str | None = None) -> bool:
    allowed = user_mtus(u)
    return allowed is None or point_mtu(lat, lng, line) in allowed


def line_ids(u: m.User) -> set[str] | None:
    """Ids of the lines that have a piece in the user's MTUs; None = all."""
    allowed = user_mtus(u)
    if allowed is None:
        return None
    return {lid for lid, mtu_id, _c, _bb in _pieces() if mtu_id in allowed}


# ---------- stations follow the territories ----------
def station_mtu(lat: float, lng: float) -> int | None:
    """Id of the MTU a station standing here belongs to (None outside every territory)."""
    row = _mtu_rows().get(area_code(lat, lng) or "")
    return row[0] if row else None


def sync_stations(db: Session) -> int:
    """Puts every station into the MTU whose territory it stands in. Stations of an official MTU list
    (Station.mtu_listed) are left alone: the list is the authority for them, wherever they are drawn."""
    n = 0
    for s in db.query(m.Station).filter(m.Station.mtu_listed.isnot(True)).all():
        mid = station_mtu(s.lat, s.lng)
        if mid is not None and mid != s.mtu_id:
            s.mtu_id = mid
            n += 1
    if n:
        db.commit()
    return n
