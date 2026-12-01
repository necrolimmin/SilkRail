"""Yo'l xo'jaligi: the protocols of works on the track.

A track worker (role `trackman`) writes a protocol: when the works start and end, why, and the stretch of track
between two km posts / pickets picked on the map. Everybody who has the map sees the works that go on and the ones
that are ahead, on the map and in a list; the finished ones stay in the archive.
Admins may write and change any protocol, a track worker - the ones of his own.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import models as m
from .. import roadworks, scope
from ..auth import ADMIN_ROLES, ROADWORKS_PAGE, TRACKMAN, current_user, user_pages
from ..db import get_db


def _viewer(u: m.User = Depends(current_user)) -> m.User:
    pages = user_pages(u)
    if "map" not in pages and ROADWORKS_PAGE not in pages:
        raise HTTPException(403, "page_forbidden")
    return u


router = APIRouter(prefix="/api/roadworks", tags=["roadworks"], dependencies=[Depends(_viewer)])
ARCHIVE_LIMIT = 300


def can_write(u: m.User) -> bool:
    return u.role in ADMIN_ROLES or u.role == TRACKMAN


def _writer(u: m.User = Depends(current_user)) -> m.User:
    if not can_write(u):
        raise HTTPException(403, "forbidden")
    return u


def _can_change(u: m.User, w: m.RoadWork) -> bool:
    return u.role in ADMIN_ROLES or (u.role == TRACKMAN and w.created_by == u.id)


def _seen(u: m.User, w: m.RoadWork) -> bool:
    """A work belongs to the MTU its stretch lies in (by the middle of the stretch)."""
    allowed = scope.user_mtus(u)
    return allowed is None or w.mtu_id in allowed


def _utc(d: datetime) -> datetime:
    """What is stored: UTC without the zone (a time that came without a zone is taken as UTC)."""
    return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d


def _iso(d: datetime | None) -> str | None:
    return d.replace(tzinfo=timezone.utc).isoformat() if d else None


def status(w: m.RoadWork, now: datetime) -> str:
    if w.closed_at or w.ends_at <= now:
        return "done"
    return "planned" if w.starts_at > now else "active"


def _out(w: m.RoadWork, u: m.User, now: datetime) -> dict:
    return {"id": w.id, "status": status(w, now), "startsAt": _iso(w.starts_at), "endsAt": _iso(w.ends_at),
            "closedAt": _iso(w.closed_at), "reason": w.reason, "note": w.note or "", "kmFrom": w.km_from, "kmTo": w.km_to,
            "from": [w.from_lat, w.from_lng], "to": [w.to_lat, w.to_lng], "path": w.path, "mid": roadworks.middle(w.path),
            "lengthM": w.length_m, "mtuId": w.mtu_id, "author": w.author_name, "createdAt": _iso(w.created_at),
            "updatedAt": _iso(w.updated_at), "mine": w.created_by == u.id, "canEdit": _can_change(u, w)}


@router.get("")
def list_works(archive: bool = False, u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    """The works that go on and the ones ahead (those going on first); archive=true: the finished ones, newest first."""
    now = datetime.utcnow()
    done = (m.RoadWork.closed_at.isnot(None)) | (m.RoadWork.ends_at <= now)
    q = db.query(m.RoadWork)
    if archive:
        rows = q.filter(done).order_by(m.RoadWork.ends_at.desc()).limit(ARCHIVE_LIMIT).all()
    else:
        rows = q.filter(~done).order_by(m.RoadWork.starts_at).all()
    return [_out(w, u, now) for w in rows if _seen(u, w)]


class PointIn(BaseModel):
    lat: float
    lng: float


def _mark(u: m.User, p: PointIn) -> dict:
    if not (-90 <= p.lat <= 90 and -180 <= p.lng <= 180):
        raise HTTPException(400, "no_mark")
    k = roadworks.nearest_mark(u, p.lat, p.lng)
    if not k:
        raise HTTPException(400, "no_mark")  # no km post or picket near the click
    return k


@router.post("/pick")
def pick(body: PointIn, u: m.User = Depends(_writer)):
    """The km post / picket a click on the map takes: an end of a stretch."""
    return _mark(u, body)


FIND_LIMIT = 12
NEAR_STATION_KM = 25  # a place is told by the station nearest to it within this distance


@router.get("/find")
def find(q: str, lat: float | None = None, lng: float | None = None, u: m.User = Depends(_writer), db: Session = Depends(get_db)):
    """An end of a stretch typed in instead of clicked: a km post ("3430"), a picket ("3430 ПК3", "3430+250") or a
    station by its name. The same km stands on several lines: every place is offered, told by the station near it
    and its MTU; with lat/lng (the other end) the nearest places come first."""
    sq = db.query(m.Station).filter(m.Station.is_active)
    sts = scope.stations(sq, u).all()
    mtus = {x.id: x.short for x in db.query(m.Mtu).all()}
    km = roadworks.parse_km(q)
    if km is not None:
        places = roadworks.find_km(u, km)
    else:
        text = q.strip().lower()
        if len(text) < 2:
            return []
        hits = [s for s in sts if text in s.name.lower() or (s.esr_code and s.esr_code.startswith(text))]
        hits.sort(key=lambda s: (not s.name.lower().startswith(text), s.name))
        places = []
        for s in hits[:FIND_LIMIT]:
            k = roadworks.nearest_mark(u, s.lat, s.lng)
            if k:
                places.append({**k, "station": s.name})

    def near_station(p):
        best = min(sts, key=lambda s: roadworks._m((p["lat"], p["lng"]), (s.lat, s.lng)), default=None)
        if best and roadworks._m((p["lat"], p["lng"]), (best.lat, best.lng)) <= NEAR_STATION_KM * 1000:
            return best.name
        return None

    for p in places:
        p.setdefault("station", None)
        p["near"] = p["station"] or near_station(p)
        p["mtu"] = mtus.get(scope.point_mtu(p["lat"], p["lng"], p.get("line")))
    if lat is not None and lng is not None:
        places.sort(key=lambda p: roadworks._m((lat, lng), (p["lat"], p["lng"])))
    return places[:FIND_LIMIT]


class StretchIn(BaseModel):
    start: PointIn
    end: PointIn


def _stretch(u: m.User, body: StretchIn) -> dict:
    a, b = _mark(u, body.start), _mark(u, body.end)
    got = roadworks.stretch(a, b)
    if isinstance(got, str):
        raise HTTPException(400, got)
    path, line = got
    mid = roadworks.middle(path)
    if scope.limited(u) and not all(scope.point_ok(u, p["lat"], p["lng"], line) for p in (a, b)):
        raise HTTPException(403, "mtu_forbidden")  # the whole stretch lies in the MTUs attached to the user
    return {"start": a, "end": b, "path": path, "line": line, "mid": mid, "lengthM": roadworks.length_m(path),
            "mtuId": scope.point_mtu(mid[0], mid[1], line)}


@router.post("/stretch")
def stretch(body: StretchIn, u: m.User = Depends(_writer)):
    """The track between the marks two clicks take: what the protocol will be saved with."""
    return _stretch(u, body)


class WorkIn(BaseModel):
    startsAt: datetime
    endsAt: datetime
    reason: str
    note: str | None = None
    start: PointIn
    end: PointIn


class WorkPatch(BaseModel):
    startsAt: datetime | None = None
    endsAt: datetime | None = None
    reason: str | None = None
    note: str | None = None
    start: PointIn | None = None  # a new stretch: both ends, or neither
    end: PointIn | None = None


def _texts(reason: str | None, note: str | None) -> tuple[str, str | None]:
    reason = (reason or "").strip()
    if not reason:
        raise HTTPException(400, "reason")
    return reason[:500], ((note or "").strip()[:2000] or None)


def _times(starts: datetime, ends: datetime) -> tuple[datetime, datetime]:
    starts, ends = _utc(starts), _utc(ends)
    if ends <= starts:
        raise HTTPException(400, "time")
    return starts, ends


def _put_stretch(w: m.RoadWork, s: dict):
    a, b = s["start"], s["end"]
    w.km_from, w.km_to = a["km"], b["km"]
    w.from_lat, w.from_lng, w.to_lat, w.to_lng = a["lat"], a["lng"], b["lat"], b["lng"]
    w.path, w.length_m, w.line, w.mtu_id = s["path"], s["lengthM"], s["line"], s["mtuId"]


@router.post("")
def add_work(body: WorkIn, u: m.User = Depends(_writer), db: Session = Depends(get_db)):
    reason, note = _texts(body.reason, body.note)
    starts, ends = _times(body.startsAt, body.endsAt)
    w = m.RoadWork(starts_at=starts, ends_at=ends, reason=reason, note=note, created_by=u.id, author_name=u.full_name)
    _put_stretch(w, _stretch(u, StretchIn(start=body.start, end=body.end)))
    db.add(w)
    db.commit()
    return _out(w, u, datetime.utcnow())


def _mine(wid: int, u: m.User, db: Session) -> m.RoadWork:
    w = db.get(m.RoadWork, wid)
    # a work of another MTU is answered like a work that is not there, so ids cannot be probed
    if not w or not _seen(u, w):
        raise HTTPException(404, "work")
    if not _can_change(u, w):
        raise HTTPException(403, "forbidden")
    return w


@router.patch("/{wid}")
def change_work(wid: int, body: WorkPatch, u: m.User = Depends(_writer), db: Session = Depends(get_db)):
    w = _mine(wid, u, db)
    if body.reason is not None or body.note is not None:
        w.reason, w.note = _texts(body.reason if body.reason is not None else w.reason, body.note if body.note is not None else w.note)
    if body.startsAt or body.endsAt:
        w.starts_at, w.ends_at = _times(body.startsAt or w.starts_at, body.endsAt or w.ends_at)
        if w.closed_at and w.ends_at > datetime.utcnow():
            w.closed_at = None  # the end was moved ahead: the work goes on again
    if body.start and body.end:
        _put_stretch(w, _stretch(u, StretchIn(start=body.start, end=body.end)))
    w.updated_at = datetime.utcnow()
    db.commit()
    return _out(w, u, datetime.utcnow())


@router.post("/{wid}/finish")
def finish_work(wid: int, u: m.User = Depends(_writer), db: Session = Depends(get_db)):
    """The works are over ahead of time: the stretch leaves the map now, the planned end stays written."""
    w = _mine(wid, u, db)
    now = datetime.utcnow()
    if status(w, now) != "active":
        raise HTTPException(400, "not_active")
    w.closed_at = w.updated_at = now
    db.commit()
    return _out(w, u, now)


@router.delete("/{wid}")
def delete_work(wid: int, u: m.User = Depends(_writer), db: Session = Depends(get_db)):
    db.delete(_mine(wid, u, db))
    db.commit()
    return {"ok": True}


# ---------- the classification of the tracks ----------
def _class_out(c: m.TrackClass, u: m.User) -> dict:
    return {"id": c.id, "batch": c.batch or -c.id, "param": c.param, "value": c.value, "kmFrom": c.km_from, "kmTo": c.km_to, "path": c.path,
            "lengthM": c.length_m, "mtuId": c.mtu_id, "author": c.author_name, "createdAt": _iso(c.created_at),
            "canEdit": u.role in ADMIN_ROLES or (u.role == TRACKMAN and c.created_by == u.id)}


@router.get("/classes")
def list_classes(u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    """Every classified stretch the user may see, newest first."""
    allowed = scope.user_mtus(u)
    rows = db.query(m.TrackClass).order_by(m.TrackClass.created_at.desc(), m.TrackClass.id.desc()).all()
    return [_class_out(c, u) for c in rows if allowed is None or c.mtu_id in allowed]


class ClassIn(BaseModel):
    start: PointIn
    end: PointIn
    type: str | None = None  # each parameter may be left out: the stretch is classified by the others only
    electric: str | None = None
    fence: str | None = None


def _given(body) -> dict:
    """The parameters the form gives: at least one, each with a value it may take."""
    given = {p: getattr(body, p) for p in roadworks.CLASSES if getattr(body, p)}
    if not given:
        raise HTTPException(400, "no_param")
    if any(v not in roadworks.CLASSES[p] for p, v in given.items()):
        raise HTTPException(400, "bad_value")
    return given


@router.post("/classes")
def add_classes(body: ClassIn, u: m.User = Depends(_writer), db: Session = Depends(get_db)):
    """Classifies a stretch by the parameters given. What was classified earlier by the same parameter where the new
    stretch runs is cut out of the earlier stretches: on every metre a parameter has one value."""
    given = _given(body)
    s = _stretch(u, StretchIn(start=body.start, end=body.end))
    out = _classify(db, u, given, s["path"], s["start"]["km"], s["end"]["km"], s["lengthM"], s["mtuId"])
    db.commit()
    return [_class_out(c, u) for c in out]


class ClassEdit(BaseModel):
    ids: list[int]  # the stretches saved together (one card of the list): they are replaced by what the form gives
    start: PointIn | None = None  # the stretch picked anew; left out, the stretch stays as it is
    end: PointIn | None = None
    type: str | None = None  # a parameter left out is no longer classified on the stretch
    electric: str | None = None
    fence: str | None = None


@router.put("/classes")
def edit_classes(body: ClassEdit, u: m.User = Depends(_writer), db: Session = Depends(get_db)):
    """Changes a classification saved together: its values, and its stretch if it is given anew. All in one go: the
    old stretches are taken away and the new ones laid as a new classification is (cutting what overlaps)."""
    given = _given(body)
    allowed = scope.user_mtus(u)
    olds = [db.get(m.TrackClass, i) for i in dict.fromkeys(body.ids)]
    if not olds or any(c is None or (allowed is not None and c.mtu_id not in allowed) for c in olds):
        raise HTTPException(404, "work")
    if not all(u.role in ADMIN_ROLES or (u.role == TRACKMAN and c.created_by == u.id) for c in olds):
        raise HTTPException(403, "forbidden")
    if body.start and body.end:
        s = _stretch(u, StretchIn(start=body.start, end=body.end))
        stretch_ = (s["path"], s["start"]["km"], s["end"]["km"], s["lengthM"], s["mtuId"])
    else:
        o = olds[0]
        stretch_ = (o.path, o.km_from, o.km_to, o.length_m, o.mtu_id)
    for c in olds:
        db.delete(c)
    db.flush()
    out = _classify(db, u, given, *stretch_)
    db.commit()
    return [_class_out(c, u) for c in out]


def _classify(db: Session, u: m.User, given: dict, path: list, km_a: float, km_b: float, length_m: int,
              mtu_id: int | None) -> list:
    """Lays the stretch `path` (km_a .. km_b) with the values `given`; what was classified by the same parameter
    where it runs is cut out of the earlier stretches. Not committed."""
    ends = ((path[0], km_a), (path[-1], km_b))

    def end_km(p, cut_here: bool, own: float) -> float:
        # a piece left of an earlier stretch ends where the new one begins or ends: it takes that end's km
        if not cut_here:
            return own
        return min(ends, key=lambda x: roadworks._m(p, x[0]))[1]

    out, batch = [], int(datetime.utcnow().timestamp() * 1000)
    for param, value in given.items():
        for old in db.query(m.TrackClass).filter(m.TrackClass.param == param).all():
            pieces = roadworks.cut(old.path, path)
            if pieces is None:
                continue
            if not pieces:
                db.delete(old)
                continue
            own_from, own_to = old.km_from, old.km_to  # (the first piece is written into `old` itself)
            for n, (pp, cut_start, cut_end) in enumerate(pieces):
                c = old if n == 0 else m.TrackClass(param=old.param, value=old.value, created_by=old.created_by,
                                                    author_name=old.author_name, created_at=old.created_at, batch=old.batch)
                c.km_from, c.km_to = end_km(pp[0], cut_start, own_from), end_km(pp[-1], cut_end, own_to)
                mid = roadworks.middle(pp)
                c.path, c.length_m, c.mtu_id = pp, roadworks.length_m(pp), scope.point_mtu(mid[0], mid[1])
                if n:
                    db.add(c)
        c = m.TrackClass(param=param, value=value, km_from=km_a, km_to=km_b, path=path, length_m=length_m,
                         mtu_id=mtu_id, created_by=u.id, author_name=u.full_name, batch=batch)
        db.add(c)
        out.append(c)
    db.flush()  # the ids, for the answer
    return out


@router.delete("/classes/{cid}")
def delete_class(cid: int, u: m.User = Depends(_writer), db: Session = Depends(get_db)):
    c = db.get(m.TrackClass, cid)
    allowed = scope.user_mtus(u)
    if not c or (allowed is not None and c.mtu_id not in allowed):
        raise HTTPException(404, "work")
    if not (u.role in ADMIN_ROLES or (u.role == TRACKMAN and c.created_by == u.id)):
        raise HTTPException(403, "forbidden")
    db.delete(c)
    db.commit()
    return {"ok": True}
