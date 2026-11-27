import re
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, case
from sqlalchemy.orm import Session

from ..auth import current_user, require_page
from ..db import get_db
from .. import models as m
from .. import scope
from .common import bucket_expr

router = APIRouter(prefix="/api", tags=["analytics"], dependencies=[Depends(current_user)])


def _ww_filter(q, start, end, station, scale, customs, only_extra):
    today = date.today()
    s = date.fromisoformat(start) if start else today - timedelta(days=30)
    e = date.fromisoformat(end) if end else today
    q = q.filter(m.WagonWeighing.weighed_at >= datetime.combine(s, datetime.min.time()),
                 m.WagonWeighing.weighed_at < datetime.combine(e + timedelta(days=1), datetime.min.time()))
    if station:
        q = q.filter(m.WagonWeighing.station_id == station)
    if scale:
        q = q.filter(m.WagonWeighing.scale_id == scale)
    if customs in ("import", "export"):
        q = q.filter(m.WagonWeighing.customs == customs)
    if only_extra:
        q = q.filter(m.WagonWeighing.extra_ton > 0)
    return q, s, e


# ---------------- Cameras ----------------
@router.get("/cameras", dependencies=[Depends(require_page("cameras"))])
def cameras(group: int | None = None, station: int | None = None, q: str | None = None, lang: str | None = None,
            u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    seen = scope.seen_station_ids(db, u)
    base = db.query(m.Camera, m.Station.name).join(m.Station, m.Station.id == m.Camera.station_id)
    if seen is not None:
        base = base.filter(m.Camera.station_id.in_(seen))
    if group:
        base = base.filter(m.Camera.group_id == group)
    if station:
        base = base.filter(m.Camera.station_id == station)
    if q:
        base = base.filter(m.Camera.name.ilike(f"%{q}%"))
    rows = base.all()
    own = [{"id": c.id, "name": c.name, "station": n, "stationId": c.station_id, "groupId": c.group_id,
            "online": c.online, "vendor": c.vendor, "streamUrl": c.stream_url, "lat": c.lat, "lng": c.lng} for c, n in rows]
    return _argus_cameras(db, group, station, q, lang, seen) + own


def _argus_cameras(db: Session, group: int | None = None, station: int | None = None, q: str | None = None,
                   lang: str | None = None, seen: set[int] | None = None) -> list[dict]:
    """Cameras attached from Argus; they belong to no group, so a group filter leaves them out.
    seen: ids of the stations the user may see (None = all)."""
    if group:
        return []
    from .. import argus
    aq = db.query(m.ArgusCamera)
    if seen is not None:
        aq = aq.filter(m.ArgusCamera.station_id.in_(seen))
    if station:
        aq = aq.filter(m.ArgusCamera.station_id == station)
    names = dict(db.query(m.Station.id, m.Station.name).all())
    out = [{**c, "station": names.get(c["stationId"], ""), "groupId": None, "lat": None, "lng": None}
           for c in argus.station_cameras(db, aq.order_by(m.ArgusCamera.id).all(), lang)]
    return [c for c in out if q.lower() in c["name"].lower()] if q else out


@router.get("/cameras/groups", dependencies=[Depends(require_page("cameras"))])
def camera_groups(u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    seen = scope.seen_station_ids(db, u)
    own = lambda: db.query(func.count(m.Camera.id)) if seen is None else db.query(func.count(m.Camera.id)).filter(m.Camera.station_id.in_(seen))  # noqa: E731
    return [{"id": g.id, "name": g.name, "count": own().filter(m.Camera.group_id == g.id).scalar()}
            for g in db.query(m.CameraGroup).all()]


@router.get("/cameras/status", dependencies=[Depends(require_page("cameras"))])
def camera_status(u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    seen = scope.seen_station_ids(db, u)
    own = db.query(func.count(m.Camera.id))
    if seen is not None:
        own = own.filter(m.Camera.station_id.in_(seen))
    total = own.scalar()
    online = own.filter(m.Camera.online).scalar()
    from_argus = _argus_cameras(db, seen=seen)
    total += len(from_argus)
    online += sum(c["online"] for c in from_argus)
    return {"total": total, "online": online, "offline": total - online}


# ---------------- Assistant (rule-based, answers from DB) ----------------
class Ask(BaseModel):
    question: str
    lang: str = "uz"


@router.post("/assistant/ask")
def ask(body: Ask, u: m.User = Depends(current_user), db: Session = Depends(get_db)):
    t = body.question.lower()
    L = body.lang
    tr = lambda uz, ru, en: {"uz": uz, "ru": ru, "en": en}.get(L, uz)
    seen = scope.seen_station_ids(db, u)  # the assistant answers about what the user may see, not about the whole network
    of = lambda q, col: q if seen is None else q.filter(col.in_(seen))  # noqa: E731
    # station lookup
    for s in of(db.query(m.Station).filter(m.Station.is_hub), m.Station.id).all():
        if s.name.lower() in t:
            w = db.query(func.count(m.Worker.id)).filter(m.Worker.station_id == s.id).scalar()
            c = db.query(func.count(m.Camera.id)).filter(m.Camera.station_id == s.id).scalar()
            return {"answer": tr(f"{s.name} stansiyasi (ESR {s.esr_code}), {s.mtu.short} MTU. Xodimlar: {w}, kameralar: {c}.",
                                 f"Станция {s.name} (ЕСР {s.esr_code}), МТУ {s.mtu.short}. Сотрудников: {w}, камер: {c}.",
                                 f"{s.name} station (ESR {s.esr_code}), {s.mtu.short} RRN. Staff: {w}, cameras: {c}."),
                    "action": {"type": "openStation", "id": s.id}}
    if any(k in t for k in ["stansiya", "станц", "station"]):
        n = scope.stations(db.query(func.count(m.Station.id)), u).scalar()
        a = scope.stations(db.query(func.count(m.Station.id)).filter(m.Station.is_active), u).scalar()
        return {"answer": tr(f"Tizimda {n} ta stansiya bor, shundan {a} tasi faol.", f"В системе {n} станций, из них активных {a}.",
                             f"There are {n} stations, {a} active.")}
    if any(k in t for k in ["kamera", "камер", "camera"]):
        n = of(db.query(func.count(m.Camera.id)), m.Camera.station_id).scalar()
        on = of(db.query(func.count(m.Camera.id)).filter(m.Camera.online), m.Camera.station_id).scalar()
        return {"answer": tr(f"Kameralar: {n}, onlayn: {on}.", f"Камер: {n}, онлайн: {on}.", f"Cameras: {n}, online: {on}.")}
    if any(k in t for k in ["xodim", "сотрудн", "staff", "employee"]):
        n = of(db.query(func.count(m.Worker.id)), m.Worker.station_id).scalar()
        return {"answer": tr(f"Jami xodimlar: {n}.", f"Всего сотрудников: {n}.", f"Total staff: {n}.")}
    if any(k in t for k in ["mtu", "uzel", "узел"]):
        allowed = scope.user_mtus(u)
        names = ", ".join(x.short for x in db.query(m.Mtu).all() if allowed is None or x.id in allowed)
        return {"answer": tr(f"MTUlar: {names}.", f"МТУ: {names}.", f"Regional nodes: {names}.")}
    if any(k in t for k in ["tarozi", "вес", "scale", "vagon", "вагон", "wagon"]):
        d = date.today() - timedelta(days=1)
        q, _, _ = _ww_filter(of(db.query(m.WagonWeighing), m.WagonWeighing.station_id), d.isoformat(), d.isoformat(), None, None, None, False)
        n = q.count()
        ex = q.filter(m.WagonWeighing.extra_ton > 0).count()
        return {"answer": tr(f"Kecha {n} ta vagon tortildi, {ex} tasida ortiqcha yuk.",
                             f"Вчера взвешено {n} вагонов, с перегрузом — {ex}.",
                             f"Yesterday {n} wagons were weighed, {ex} overloaded.")}
    return {"answer": tr("Men stansiyalar, kameralar, xodimlar, MTU va tarozilar bo'yicha savollarga javob bera olaman. Masalan: \"Samarqand\" yoki \"nechta kamera bor?\"",
                         "Я отвечаю на вопросы о станциях, камерах, сотрудниках, МТУ и весах. Например: «Самарканд» или «сколько камер?»",
                         "I can answer about stations, cameras, staff, regional nodes and scales. E.g. \"Samarqand\" or \"how many cameras?\"")}
