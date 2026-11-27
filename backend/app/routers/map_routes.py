import json
import math
import os
import shutil
import time
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..auth import ADMIN_ROLES, ROADWORKS_PAGE, current_user, require_roles, user_pages
from ..db import get_db
from .. import models as m
from .. import aisup_km, chainage, km_fixes, scope



# the track worker's page (Yo'l xo'jaligi) is the map itself: he may look at everything on it (narrowed to his MTUs
# as for anybody), but change nothing - what he writes are the protocols (app.routers.roadworks_routes)


def _map_page(request: Request, u: m.User = Depends(current_user)):
    path = request.url.path.rstrip("/")
    if path == "/api/map/mtus":  # MTU list is shared with the dashboard / analytics filters
        return
    pages = user_pages(u)
    if "map" not in pages and not (ROADWORKS_PAGE in pages and request.method == "GET"):
        raise HTTPException(403, "page_forbidden")


router = APIRouter(prefix="/api/map", tags=["map"], dependencies=[Depends(_map_page)])
admin_only = [Depends(require_roles(*ADMIN_ROLES))]
DATA_DIR = os.getenv("DATA_DIR", "data")


@lru_cache
def lines_geojson() -> dict:
    with open(os.path.join(DATA_DIR, "lines.geojson"), encoding="utf-8") as f:
        g = json.load(f)
    have = {f["properties"]["id"] for f in g["features"]}
    g["features"] += [f for f in km_fixes.EXTRA_LINES if f["properties"]["id"] not in have]  # tracks OSM does not have
    return g


def _hav(a, b):
    R = 6371.0
    la1, lo1, la2, lo2 = map(math.radians, (a[1], a[0], b[1], b[0]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


@router.get("/mtus")
def mtus(u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    out = []
    allowed = scope.user_mtus(u)
    for x in db.query(m.Mtu).all():
        if allowed is not None and x.id not in allowed:
            continue  # a user limited to some MTUs is not told about the others
        # an MTU with an official station list (app.sync_mtu) counts only those; halts and yards around them do not
        listed = db.query(func.count(m.Station.id)).filter(m.Station.mtu_id == x.id, m.Station.mtu_listed).scalar()
        counted = [m.Station.mtu_id == x.id] + ([m.Station.mtu_listed] if listed else [])
        total = db.query(func.count(m.Station.id)).filter(*counted).scalar()
        active = db.query(func.count(m.Station.id)).filter(*counted, m.Station.is_active).scalar()
        corps = db.query(func.count(m.Company.id)).join(m.Station, m.Station.id == m.Company.station_id)\
            .filter(m.Station.mtu_id == x.id).scalar()
        bbox = db.query(func.min(m.Station.lat), func.min(m.Station.lng), func.max(m.Station.lat), func.max(m.Station.lng))\
            .filter(m.Station.mtu_id == x.id).one()
        out.append({"id": x.id, "code": x.code, "name": x.name, "short": x.short, "color": x.color, "lat": x.lat, "lng": x.lng,
                    "totalStations": total, "activeStations": active, "hasRegistry": bool(listed), "corporations": corps,
                    "railwayLength": x.railway_length_km, "utilization": x.utilization, "bbox": list(bbox)})
    return out


@router.get("/territory")
def territory(u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    """The exact borders of the MTUs the user may see: areas = [{mtuId, color, polygons}], a polygon being
    [outer ring, hole, ...] of [lat, lng]. `limited` tells whether the user is confined to them, `bounds` is their box."""
    allowed = scope.user_mtus(u)
    ids = allowed if allowed is not None else {x for (x,) in db.query(m.Mtu.id).all()}
    areas = scope.polygons(ids)
    pts = [p for a in areas for poly in a["polygons"] for p in poly[0]]
    bounds = [[min(p[0] for p in pts), min(p[1] for p in pts)], [max(p[0] for p in pts), max(p[1] for p in pts)]] if pts else None
    return {"limited": allowed is not None, "areas": areas, "bounds": bounds}


def _admin(u) -> bool:
    return u.role in ADMIN_ROLES


@router.get("/stations")
def stations(mtu: int | None = None, u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    q = db.query(m.Station)
    if not _admin(u):  # switched-off stations are seen (grey) by admins only
        q = q.filter(m.Station.is_active)
    q = scope.stations(q, u)
    if mtu:
        q = q.filter(m.Station.mtu_id == mtu)
    return [{"id": s.id, "name": s.name, "code": s.esr_code, "lat": s.lat, "lng": s.lng, "mtuId": s.mtu_id,
             "isHub": s.is_hub, "isActive": s.is_active, "line": s.line, "kind": s.kind, "listed": bool(s.mtu_listed)}
            for s in q.all()]


@router.get("/companies")
def companies(kind: str | None = None, u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    q = db.query(m.Company)
    if scope.limited(u):
        q = scope.stations(q.join(m.Station, m.Station.id == m.Company.station_id), u)
    if kind:
        q = q.filter(m.Company.kind == kind)
    return [{"id": c.id, "name": c.name, "kind": c.kind, "fuelMode": c.fuel_mode, "stationId": c.station_id,
             "lat": c.lat, "lng": c.lng, "leader": c.leader, "phone": c.phone, "inn": c.inn} for c in q.all()]


@router.get("/cameras")
def cameras(u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    own = [{"id": c.id, "name": c.name, "lat": c.lat, "lng": c.lng, "online": c.online, "stationId": c.station_id,
            "streamUrl": c.stream_url} for c in db.query(m.Camera).all()]
    out = own + _argus_markers(db)
    seen = scope.seen_station_ids(db, u)  # not the cameras of a station switched off or of another MTU
    if seen is not None:
        out = [c for c in out if c["stationId"] in seen]
    return out


def _argus_markers(db: Session) -> list[dict]:
    """Argus cameras have no coordinates of their own: they are put in a small ring around their station."""
    from .. import argus
    rows = db.query(m.ArgusCamera, m.Station).join(m.Station, m.Station.id == m.ArgusCamera.station_id)\
        .order_by(m.ArgusCamera.station_id, m.ArgusCamera.id).all()
    if not rows:
        return []
    try:
        live = {c["id"]: c for c in argus.cameras(db)} if argus.connection(db) else {}
    except argus.ArgusError:
        live = {}
    per_station: dict[int, int] = {}
    for cam, _ in rows:
        per_station[cam.station_id] = per_station.get(cam.station_id, 0) + 1
    out, seen = [], {}
    for cam, s in rows:
        i = seen.get(s.id, 0)
        seen[s.id] = i + 1
        a = 2 * math.pi * i / per_station[s.id] + math.pi / 4
        info = live.get(cam.argus_id)
        out.append({"id": f"argus-{cam.id}", "argusId": cam.id, "name": cam.title or (info or {}).get("name") or cam.name,
                    "lat": s.lat + .0012 * math.sin(a), "lng": s.lng + .0016 * math.cos(a),
                    "online": bool(info and info["online"]), "stationId": s.id, "streamUrl": ""})
    return out


@router.get("/crossings")
def crossings(u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    q = db.query(m.Crossing)
    if scope.limited(u):
        q = scope.stations(q.join(m.Station, m.Station.id == m.Crossing.station_id), u)
    return [{"id": c.id, "name": c.name, "lat": c.lat, "lng": c.lng, "km": c.km, "isProtected": c.is_protected}
            for c in q.all()]


@router.get("/warnings")
def warnings(u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    return [{"id": w.id, "title": w.title, "level": w.level, "lat": w.lat, "lng": w.lng, "createdAt": w.created_at.isoformat()}
            for w in db.query(m.MapWarning).all() if scope.point_ok(u, w.lat, w.lng)]


@lru_cache
def lines_mtu_geojson() -> dict:
    """The lines cut exactly at the borders of the MTU territories (app.scope), each piece with its mtuId and colour."""
    return {"type": "FeatureCollection", "features": scope.lines_by_mtu(lines_geojson()["features"])}


@router.get("/lines")
def lines(divideByMtu: bool = False, u: m.User = Depends(current_user)):
    allowed = scope.user_mtus(u)
    if allowed is not None:  # only the tracks of the user's MTUs (the per-MTU pieces: a line is cut at the border)
        g = lines_mtu_geojson()
        return {**g, "features": [f for f in g["features"] if f["properties"].get("mtuId") in allowed]}
    return lines_mtu_geojson() if divideByMtu else lines_geojson()


@router.get("/line-list")
def line_list(minKm: float = 15, u: m.User = Depends(current_user)):
    """Lines long enough to be picked in the UI (e.g. for track works)."""
    out = []
    mine = scope.line_ids(u)
    for f in lines_geojson()["features"]:
        if (f["properties"].get("lengthKm") or 999) < minKm or (mine is not None and f["properties"]["id"] not in mine):
            continue
        item = {"id": f["properties"]["id"], "title": f["properties"]["title"], "lengthKm": f["properties"].get("lengthKm")}
        rng = chainage.km_range(item["id"])  # lines tied to the MTU scheme count real km posts
        if rng:
            item.update(kmFrom=int(rng[0]), kmTo=int(rng[1]))
        out.append(item)
    return sorted(out, key=lambda x: x["title"])


def _walk(coords, step_km):
    """Yield (lng, lat, km) points every step_km along polyline."""
    acc, next_mark = 0.0, 0.0
    for a, b in zip(coords, coords[1:]):
        d = _hav(a, b)
        while next_mark <= acc + d and d > 0:
            t = (next_mark - acc) / d
            yield a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, next_mark
            next_mark += step_km
        acc += d


@router.get("/km-marks")
def km_marks(line: str | None = None, pickets: bool = False, bbox: str | None = None, every: int | None = None,
             u: m.User = Depends(current_user)):
    """Kilometre marks (every 10 km overview, 1 km per line) or pickets (100 m). bbox=minLng,minLat,maxLng,maxLat
    Lines tied to the MTU scheme (app.chainage) show real km posts; elsewhere the km is counted from the line's start,
    except inside the scheme's area, where such made-up numbers would contradict the real ones."""
    bb = [float(x) for x in bbox.split(",")] if bbox else None
    # every = km between the marks: the map asks for every 2nd km one zoom step out, so the labels do not pile up
    step = 0.1 if pickets else every if every in (1, 2, 5, 10) else (1 if (line or bbox) else 10)
    admin = _admin(u)
    out = [k for k in chainage.marks(step, bb) if (not line or k["line"] == line) and (admin or not k["hidden"])]
    limited = scope.limited(u)  # km posts of the user's MTUs only (a line is cut where it leaves the MTU)
    mine = scope.line_ids(u)  # None = all lines
    if limited:
        out = [k for k in out if scope.point_ok(u, k["lat"], k["lng"], k["line"])]
    for f in lines_geojson()["features"]:
        lid = f["properties"]["id"]
        if line and lid != line:
            continue
        if not line and (f["properties"].get("lengthKm") or 999) < 5:
            continue
        if mine is not None and lid not in mine:
            continue  # no piece of this line is in the user's MTUs: nothing of it could pass, do not walk it
        c = f["geometry"]["coordinates"]
        if chainage.calibrated(lid) or chainage.in_area(*c[len(c) // 2]):
            continue
        for lng, lat, km in _walk(f["geometry"]["coordinates"], step):
            if bb and not (bb[0] <= lng <= bb[2] and bb[1] <= lat <= bb[3]):
                continue
            if limited and not scope.point_ok(u, lat, lng, lid):
                continue
            out.append({"line": lid, "km": round(km, 1), "label": f"{round(km, 1):g}" if not pickets else f"{km:.1f}", "lat": lat, "lng": lng})
            if len(out) > 6000:
                break
    if not line and aisup_km.available():
        # Toshkent MTU: the real km posts / pickets from AISUP (app.aisup_km) replace the counted ones; a counted mark
        # stays only where AISUP has none (tracks it does not have, such as the Parkent branch)
        real = aisup_km.marks(step, bb, admin=admin)
        if limited:
            real = [k for k in real if scope.point_ok(u, k["lat"], k["lng"])]
        out = [k for k in out if not aisup_km.covered(k["lat"], k["lng"])] + real
    return out


@router.get("/trains")
def live_trains(u: m.User = Depends(current_user)):
    """Simulated live train positions moving along the lines."""
    if scope.limited(u):
        return [x for x in _trains() if scope.point_ok(u, x["lat"], x["lng"], x["id"].rsplit("-", 1)[0])]
    return _trains()


def _trains():
    t = time.time()
    out = []
    for i, f in enumerate(lines_geojson()["features"]):
        coords = f["geometry"]["coordinates"]
        total = sum(_hav(a, b) for a, b in zip(coords, coords[1:]))
        if total < 40:
            continue
        for j in range(max(1, min(4, int(total // 150)))):
            speed = 60 + 15 * j  # km/h
            pos = ((t / 3600 * speed) + j * total / 3 + i * 37) % (2 * total)
            forward = pos <= total
            dist = pos if forward else 2 * total - pos
            acc = 0
            for a, b in zip(coords, coords[1:]):
                d = _hav(a, b)
                if acc + d >= dist:
                    k = (dist - acc) / d if d else 0
                    out.append({"id": f"{f['properties']['id']}-{j}", "number": f"{1000 + i * 10 + j}",
                                "line": f["properties"]["title"], "lat": a[1] + (b[1] - a[1]) * k,
                                "lng": a[0] + (b[0] - a[0]) * k, "speed": speed, "heading": "→" if forward else "←",
                                "wagons": 30 + (i * 7 + j * 11) % 40})
                    break
                acc += d
    return out


@router.get("/search")
def search(q: str, u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    like = f"%{q}%"
    qs = db.query(m.Station).filter((m.Station.name.ilike(like)) | (m.Station.esr_code.ilike(like)))
    if not _admin(u):
        qs = qs.filter(m.Station.is_active)
    sts = scope.stations(qs, u).limit(10).all()
    cq = db.query(m.Company).filter(m.Company.name.ilike(like))
    if scope.limited(u):
        cq = scope.stations(cq.join(m.Station, m.Station.id == m.Company.station_id), u)
    cs = cq.limit(5).all()
    return [{"type": "station", "id": s.id, "name": s.name, "code": s.esr_code, "lat": s.lat, "lng": s.lng} for s in sts] + \
           [{"type": "company", "id": c.id, "name": c.name, "lat": c.lat, "lng": c.lng} for c in cs]


# -------- track works --------
REPAIR_TYPES = ["Kapital ta'mir", "O'rta ta'mir", "Joriy ta'mir", "Rels almashtirish", "Shpal almashtirish", "Ballast tozalash"]


# -------- km posts / pickets corrected by admins (see app.chainage) --------
class KmPostIn(BaseModel):
    km: float
    lat: float
    lng: float
    hidden: bool | None = None
    id: str | None = None  # an AISUP mark (app.aisup_km): the change concerns that mark only, nothing is re-counted


def _aisup(mark_id: str | None) -> bool:
    if not mark_id:
        return False
    if not aisup_km.is_mark(mark_id):
        raise HTTPException(404, "nothing")
    return True


def _km_value(km: float) -> float:
    if not 0 <= km <= 10000:
        raise HTTPException(400, "km")
    return round(km, 3)


class KmSetIn(BaseModel):
    text: str
    lat: float
    lng: float
    id: str | None = None


@router.post("/km-posts/set", dependencies=admin_only)
def set_km_post(body: KmSetIn):
    """This point of the track is km `text` ("3508", "3508+350", "12 km PK7")."""
    km = chainage.parse_km(body.text)
    if km is None:
        raise HTTPException(400, "km")
    km = _km_value(km)
    if _aisup(body.id):  # an AISUP mark gets another number
        aisup_km.renumber(body.id, km)
        return {"km": km, "counted": True, "text": chainage.fmt(km)["text"]}
    if aisup_km.available() and aisup_km.covered(body.lat, body.lng):
        # where AISUP has the km, a counted anchor would not be seen: the km is added as a mark of its own, right here
        aisup_km.add(km, body.lat, body.lng)
        return {"km": km, "counted": True, "text": chainage.fmt(km)["text"]}
    r = chainage.set_anchor(km, body.lat, body.lng)
    if not r:
        raise HTTPException(400, "too_far_from_track")
    return {**r, "text": chainage.fmt(r["km"])["text"]}


class KmDeleteIn(BaseModel):
    line: str | None = None
    id: str | None = None
    km: float
    kmTo: float | None = None
    lat: float
    lng: float


@router.post("/km-posts/delete", dependencies=admin_only)
def delete_km_posts(body: KmDeleteIn):
    """Deletes a km post with its pickets, a stretch of them (kmTo), or one picket."""
    if _aisup(body.id):
        n = aisup_km.delete(body.id, None if body.kmTo is None else _km_value(body.kmTo))
    elif not body.line:
        raise HTTPException(400, "nothing")
    else:
        n = chainage.delete_marks(body.line, _km_value(body.km), _km_value(body.km if body.kmTo is None else body.kmTo), body.lat, body.lng)
    if not n:
        raise HTTPException(400, "nothing")
    return {"deleted": n}


class KmRestoreIn(BaseModel):
    g: int | None = None
    aisup: bool = False


@router.post("/km-posts/restore", dependencies=admin_only)
def restore_km_posts(body: KmRestoreIn):
    if body.aisup:
        return {"restored": aisup_km.restore(body.g)}
    return {"restored": chainage.restore_marks(body.g)}


@router.get("/km-posts/edits", dependencies=admin_only)
def km_edits():
    """The journal of hand-made changes for the km editor."""
    return chainage.journal() + aisup_km.journal()


@router.post("/km-posts/reset-all", dependencies=admin_only)
def reset_km_edits():
    chainage.reset_edits()
    aisup_km.reset_all()
    return {"ok": True}


@router.post("/km-posts", dependencies=admin_only)
def move_km_post(body: KmPostIn):
    """The km post / picket `km` really stands here (snapped to the nearest track; an AISUP mark is put where dropped)."""
    if _aisup(body.id):  # a km post takes its pickets along; it cannot be carried past the posts next to it
        r = aisup_km.move(body.id, body.lat, body.lng)
        if not isinstance(r, dict):
            raise HTTPException(400, r or "nothing")
        return {"ok": True, **r}
    r = chainage.set_anchor(_km_value(body.km), body.lat, body.lng)
    if not r:
        raise HTTPException(400, "too_far_from_track")
    return r


class KmPullIn(BaseModel):
    km: float
    lat: float
    lng: float
    toLat: float
    toLng: float
    step: int = 1


@router.post("/km-posts/pull", dependencies=admin_only)
def pull_km_post(body: KmPullIn):
    """The next (step 1) or previous (step -1) km post pulled out of post `km` and dropped at its real place."""
    km = _km_value(body.km)
    if km != int(km) or body.step not in (1, -1) or km + body.step < 0:
        raise HTTPException(400, "km")
    r = chainage.pull(km, body.lat, body.lng, body.toLat, body.toLng, body.step)
    if isinstance(r, str):
        raise HTTPException(400, r)
    return r


@router.post("/km-posts/reset", dependencies=admin_only)
def reset_km_post(body: KmPostIn):
    """Back to the calculated place (an AISUP mark: to its AISUP place and number; one added by hand is removed)."""
    if _aisup(body.id):
        return {"ok": aisup_km.reset(body.id)}
    return {"ok": chainage.remove_anchor(_km_value(body.km), body.lat, body.lng)}


@router.put("/km-posts/visibility", dependencies=admin_only)
def km_post_visibility(body: KmPostIn):
    if _aisup(body.id):
        return {"ok": aisup_km.set_hidden(body.id, bool(body.hidden))}
    chainage.set_hidden(_km_value(body.km), body.lat, body.lng, bool(body.hidden))
    return {"ok": True}


@router.get("/repair-types")
def repair_types():
    return REPAIR_TYPES


class WorkIn(BaseModel):
    line: str
    kmStart: int
    kmEnd: int
    picketStart: int = 1
    picketEnd: int = 10
    repairType: str


@router.get("/works")
def works(u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    out = []
    limited = scope.limited(u)
    feats = {f["properties"]["id"]: f for f in lines_geojson()["features"]}
    for w in db.query(m.TrackWork).order_by(m.TrackWork.created_at.desc()).all():
        geom = []
        f = feats.get(w.line)
        if f:  # real km posts on lines tied to the scheme; works entered before that keep the old counting
            geom = chainage.path(w.line, w.km_start + (w.picket_start - 1) / 10, w.km_end + w.picket_end / 10)
        if f and len(geom) < 2:
            pts = [(lng, lat) for lng, lat, km in _walk(f["geometry"]["coordinates"], 1) if w.km_start <= km <= w.km_end]
            geom = [[p[1], p[0]] for p in pts]
        if limited:  # a work is shown where it touches the user's MTUs, and only that part of it
            geom = _work_mine(u, w.line, geom)
            if not geom:
                continue
        out.append({"id": w.id, "line": w.line, "kmStart": w.km_start, "kmEnd": w.km_end, "picketStart": w.picket_start,
                    "picketEnd": w.picket_end, "repairType": w.repair_type, "createdAt": w.created_at.isoformat(), "path": geom})
    return out


def _work_ok(u, line: str, geom) -> bool:
    """A track work belongs to the MTU its stretch lies in (taken by the middle of the stretch).
    A work with no place on the map (unknown line, km past its end) belongs to no MTU."""
    if not scope.limited(u):
        return True
    if not geom:
        return False
    lat, lng = geom[len(geom) // 2]
    return scope.point_ok(u, lat, lng, line)


def _work_mine(u, line: str, geom) -> list:
    """The part of a work's stretch that lies in the user's MTUs."""
    return [p for p in geom if scope.point_ok(u, p[0], p[1], line)]


def _work_geom(w) -> list:
    geom = chainage.path(w.line, w.km_start + (w.picket_start - 1) / 10, w.km_end + w.picket_end / 10)
    f = next((f for f in lines_geojson()["features"] if f["properties"]["id"] == w.line), None)
    if f and len(geom) < 2:
        geom = [[lat, lng] for lng, lat, km in _walk(f["geometry"]["coordinates"], 1) if w.km_start <= km <= w.km_end]
    return geom


@router.post("/works")
def add_work(body: WorkIn, u=Depends(current_user), db: Session = Depends(get_db)):
    if body.kmEnd < body.kmStart:
        raise HTTPException(400, "km range")
    w = m.TrackWork(line=body.line, km_start=body.kmStart, km_end=body.kmEnd, picket_start=body.picketStart,
                    picket_end=body.picketEnd, repair_type=body.repairType, created_by=u.id)
    if scope.limited(u):  # the whole stretch must lie in the MTUs attached to the user
        geom = _work_geom(w)
        if not geom or len(_work_mine(u, w.line, geom)) != len(geom):
            raise HTTPException(403, "mtu_forbidden")
    db.add(w)
    db.commit()
    return {"id": w.id}


@router.delete("/works/{wid}")
def del_work(wid: int, u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    w = db.get(m.TrackWork, wid)
    # a work of another MTU is answered like a work that is not there, so ids cannot be probed
    if w and _work_ok(u, w.line, _work_geom(w)):
        db.delete(w)
        db.commit()
    return {"ok": True}


# -------- manual stations (fill gaps in OSM data) --------
CUSTOM_FILE = os.path.join(DATA_DIR, "custom_stations.json")


def _snap_to_lines(lat: float, lng: float):
    """Nearest point on any railway line: (lat, lng, line_id, distance_km)."""
    best = (lat, lng, None, 1e9)
    k = math.cos(math.radians(lat))
    for f in lines_geojson()["features"]:
        c = f["geometry"]["coordinates"]
        for a, b in zip(c, c[1:]):
            if abs(a[1] - lat) > .3 and abs(b[1] - lat) > .3:
                continue
            ax, ay, bx, by, px, py = a[0] * k, a[1], b[0] * k, b[1], lng * k, lat
            dx, dy = bx - ax, by - ay
            L2 = dx * dx + dy * dy
            t = 0 if L2 == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L2))
            q = (a[1] + (b[1] - a[1]) * t, a[0] + (b[0] - a[0]) * t)
            d = _hav((lng, lat), (q[1], q[0]))
            if d < best[3]:
                best = (q[0], q[1], f["properties"]["id"], d)
    return best


def _save_custom(entry: dict | None = None, remove_name: str | None = None):
    items = []
    if os.path.exists(CUSTOM_FILE):
        with open(CUSTOM_FILE, encoding="utf-8") as f:
            items = json.load(f)
    if remove_name:
        items = [x for x in items if x["name"] != remove_name]
    if entry:
        items = [x for x in items if x["name"] != entry["name"]] + [entry]
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(CUSTOM_FILE, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)


class StationIn(BaseModel):
    name: str
    esr: str | None = None
    kind: str = "station"
    lat: float
    lng: float
    snap: bool = True


@router.post("/stations", dependencies=[Depends(require_roles("superadmin", "admin"))])
def add_station(body: StationIn, db: Session = Depends(get_db)):
    lat, lng, line_id, dkm = _snap_to_lines(body.lat, body.lng) if body.snap else (body.lat, body.lng, None, 0)
    if body.snap and dkm > 3:
        raise HTTPException(400, "too_far_from_track")
    from ..network import mtu_for
    mtu = db.get(m.Mtu, scope.station_mtu(lat, lng) or 0)  # by territory; outside every territory, by the nearest MTU
    if not mtu:
        mtu = db.query(m.Mtu).filter(m.Mtu.code == mtu_for(lat, lng)).first()
    esr = (body.esr or "").strip() or str(790000 + db.query(func.count(m.Station.id)).scalar())
    s = m.Station(name=body.name.strip(), esr_code=esr, mtu_id=mtu.id, lat=lat, lng=lng, line=line_id or "-",
                  point_type="To'xtash punkti" if body.kind == "halt" else "Ajratilgan",
                  station_role="Yo'lovchi" if body.kind == "halt" else "Oraliq",
                  station_class="Bekat" if body.kind == "halt" else "Stansiya", category="To'rtinchi",
                  cargo_operations=body.kind != "halt", is_active=True, is_hub=False, kind=body.kind, op_codes=[],
                  inn="—", leader_name="—", leader_phone="—", leader_email="—", corp_leader_name="—", staff_rates=0)
    db.add(s)
    db.commit()
    _save_custom({"name": s.name, "esr": esr, "kind": body.kind, "lat": lat, "lng": lng})
    return {"id": s.id, "lat": lat, "lng": lng, "line": line_id, "snappedKm": round(dkm, 3)}


@router.delete("/stations/{sid}", dependencies=[Depends(require_roles("superadmin", "admin"))])
def delete_station(sid: int, db: Session = Depends(get_db)):
    s = db.get(m.Station, sid)
    if not s:
        raise HTTPException(404, "station")
    _save_custom(remove_name=s.name)
    esr = s.esr_code
    for model in (m.Worker, m.KpiRecord, m.IndicatorValue, m.TrafficDaily, m.TrainPass, m.EmmRoute, m.KmoItem, m.FinanceDaily,
                  m.YearMetric, m.FuelOperation, m.AccessRoad, m.Computer, m.Camera, m.ArgusCamera, m.Crossing, m.ParkTrack, m.Cadastre,
                  m.WagonWeighing, m.Scale, m.Company, m.StationMedia):
        db.query(model).filter(model.station_id == sid).delete(synchronize_session=False)
    db.delete(s)
    db.commit()
    # uploaded files (photos, 360°, tours, PDFs) live in one folder per station — remove it with the station
    shutil.rmtree(os.path.join("static", "uploads", "stations", str(sid)), ignore_errors=True)
    from .. import argus, records
    records.remove_station(esr)
    argus.save_mirror(db)

    def forget(e):
        for key in ("media", "stationInfo"):
            e.get(key, {}).pop(esr, None)
    _store_edits(forget)
    return {"ok": True}


# -------- admin editing: rename / move any map object, custom markers --------
EDITS_FILE = os.path.join(DATA_DIR, "map_edits.json")


def load_edits() -> dict:
    if os.path.exists(EDITS_FILE):
        with open(EDITS_FILE, encoding="utf-8") as f:
            return {"stations": {}, "markers": [], "deletedStations": [], **json.load(f)}
    return {"stations": {}, "markers": [], "deletedStations": []}


def _store_edits(fn):
    """Mirror edits into data/map_edits.json so they survive `python -m app.seed`."""
    e = load_edits()
    fn(e)
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(EDITS_FILE, "w", encoding="utf-8") as f:
        json.dump(e, f, ensure_ascii=False, indent=1)


def _marker_out(x: m.MapMarker) -> dict:
    return {"id": x.id, "name": x.name, "kind": x.kind, "color": x.color, "note": x.note, "lat": x.lat, "lng": x.lng}


def _sync_markers(db: Session):
    items = [{k: v for k, v in _marker_out(x).items() if k != "id"} for x in db.query(m.MapMarker).order_by(m.MapMarker.id)]
    _store_edits(lambda e: e.update(markers=items))


# kind -> (model, name attribute)
EDITABLE = {"station": (m.Station, "name"), "company": (m.Company, "name"), "camera": (m.Camera, "name"),
            "crossing": (m.Crossing, "name"), "warning": (m.MapWarning, "title"), "marker": (m.MapMarker, "name")}
MARKER_KINDS = {"station", "hub", "halt", "yard", "fuel", "company", "depot", "other", "camera", "crossingOk", "crossingNo",
                "warning", "point", "flag", "building", "alert", "info"}


class ObjectPatch(BaseModel):
    name: str | None = None
    lat: float | None = None
    lng: float | None = None
    esr: str | None = None
    kind: str | None = None
    color: str | None = None
    note: str | None = None
    active: bool | None = None  # stations: switched off = grey for admins, hidden from users


@router.patch("/objects/{kind}/{oid}", dependencies=admin_only)
def patch_object(kind: str, oid: int, body: ObjectPatch, db: Session = Depends(get_db)):
    if kind not in EDITABLE:
        raise HTTPException(400, "kind")
    model, name_attr = EDITABLE[kind]
    obj = db.get(model, oid)
    if not obj:
        raise HTTPException(404, kind)
    orig_esr = obj.esr_code if kind == "station" else None
    if body.name is not None:
        if not body.name.strip():
            raise HTTPException(400, "name")
        setattr(obj, name_attr, body.name.strip()[:160])
    if (body.lat is None) != (body.lng is None):
        raise HTTPException(400, "coords")
    if body.lat is not None:
        if not (-90 <= body.lat <= 90 and -180 <= body.lng <= 180):
            raise HTTPException(400, "coords")
        obj.lat, obj.lng = body.lat, body.lng
        if kind == "station" and not obj.mtu_listed:
            obj.mtu_id = scope.station_mtu(obj.lat, obj.lng) or obj.mtu_id
    if kind == "station" and body.esr is not None and body.esr.strip():
        obj.esr_code = body.esr.strip()[:16]
    if kind == "station" and body.active is not None:
        obj.is_active = body.active
    if kind == "marker":
        if body.kind in MARKER_KINDS:
            obj.kind = body.kind
        if body.color:
            obj.color = body.color[:16]
        if body.note is not None:
            obj.note = body.note.strip() or None
    db.commit()
    if kind == "station":
        def upd(e):
            # key = ESR code the station gets from the seed, even if the code was edited later
            key = next((k for k, v in e["stations"].items() if v.get("esr") == orig_esr), orig_esr)
            e["stations"][key] = {"name": obj.name, "esr": obj.esr_code, "lat": obj.lat, "lng": obj.lng}
            if body.active is not None:  # same record as the station card's general info (station_routes.update_station)
                info = e.setdefault("stationInfo", {})
                ikey = next((k for k, v in info.items() if v.get("esr_code") == orig_esr), orig_esr)
                info.setdefault(ikey, {}).update(is_active=obj.is_active, esr_code=obj.esr_code)
        _store_edits(upd)
    elif kind == "marker":
        _sync_markers(db)
    return {"ok": True, "id": obj.id, "name": getattr(obj, name_attr), "lat": obj.lat, "lng": obj.lng}


@router.delete("/objects/{kind}/{oid}", dependencies=admin_only)
def delete_object(kind: str, oid: int, db: Session = Depends(get_db)):
    if kind not in EDITABLE:
        raise HTTPException(400, "kind")
    if kind == "station":
        s = db.get(m.Station, oid)
        if s:
            esr = s.esr_code
            delete_station(oid, db)

            def upd(e):
                # keep a removed OSM station from coming back on re-seed
                key = next((k for k, v in e["stations"].items() if v.get("esr") == esr), esr)
                e["stations"].pop(key, None)
                e.setdefault("deletedStations", [])
                if key not in e["deletedStations"]:
                    e["deletedStations"].append(key)
            _store_edits(upd)
        return {"ok": True}
    model, _ = EDITABLE[kind]
    obj = db.get(model, oid)
    if obj:
        if kind == "company":
            db.query(m.FuelOperation).filter(m.FuelOperation.company_id == oid).delete(synchronize_session=False)
        db.delete(obj)
        db.commit()
        if kind == "marker":
            _sync_markers(db)
    return {"ok": True}


@router.get("/markers")
def markers(u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    return [_marker_out(x) for x in db.query(m.MapMarker).order_by(m.MapMarker.id) if scope.point_ok(u, x.lat, x.lng)]


class MarkerIn(BaseModel):
    name: str
    kind: str = "point"
    color: str = "#2563eb"
    note: str | None = None
    lat: float
    lng: float


@router.post("/markers", dependencies=admin_only)
def add_marker(body: MarkerIn, u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    if not body.name.strip():
        raise HTTPException(400, "name")
    x = m.MapMarker(name=body.name.strip()[:160], kind=body.kind if body.kind in MARKER_KINDS else "point",
                    color=body.color[:16], note=(body.note or "").strip() or None, lat=body.lat, lng=body.lng, created_by=u.id)
    db.add(x)
    db.commit()
    _sync_markers(db)
    return _marker_out(x)


@router.delete("/markers/{mid}", dependencies=admin_only)
def delete_marker(mid: int, db: Session = Depends(get_db)):
    x = db.get(m.MapMarker, mid)
    if x:
        db.delete(x)
        db.commit()
        _sync_markers(db)
    return {"ok": True}
