"""Real km posts and pickets of the Toshkent MTU, copied from the AISUP map (built by tools/make_aisup_toshkent.py).

They are more exact than the km counted along our lines (app.chainage), so inside the Toshkent MTU they take its place.
A track AISUP does not have (the Parkent branch, for one) keeps the counted km: `covered` tells whether AISUP has
marks next to a point.

The file holds chains: the marks of one track in the order they stand along it (post 3357, PK1 .. PK9, post 3358, ...).
The line through the marks of a chain, as they stand in the file, is the track; `s` is a place on it, in metres from
the chain's first mark.

Admins correct the marks in the km editor. The changes are kept in data/aisup_km_edits.json (not in git, like
data/km_edits.json):
  {"marks": {id: {"lat", "lng" (moved), "s" (a moved km post: its place along the track), "km" (renumbered),
                  "hidden": true, "deleted": g}},
   "added": [{id, km, lat, lng}]}
A moved km post takes the pickets up to the neighbouring posts with it: they are not stored, each time they are
spread between the posts' places along the track in the proportions they have in the file. So moving a post back,
or undoing the moves in any order, gives exactly the marks of the file again.
A mark's id is its km, picket and place in the file, so it stays the same while the file does.
"""
import bisect
import json
import math
import os
import threading
import time

FILE = os.path.join(os.path.dirname(__file__), "aisup_km_toshkent.json")
EDITS_FILE = os.path.join(os.getenv("DATA_DIR", "data"), "aisup_km_edits.json")
COVER_KM = 0.6   # a counted mark this close to an AISUP km post / picket is replaced by them
CELL = 0.01      # degrees: grid cell of the "is anything near" index (about 1 km), bigger than COVER_KM
MIN_GAP_M = 20   # a moved km post stays at least this far (along the track) from the posts next to it
SNAP_M = 150     # a mark dropped this close to its track is put on the track; further away it stays where dropped
STRETCH_KM = 1.6  # deleting km A..B takes the marks with those numbers within (B - A) * this + 2 km of the clicked one

_lock = threading.Lock()
_edits_lock = threading.Lock()
_cache: dict = {}


def _m(lat1, lng1, lat2, lng2) -> float:
    return math.hypot(lat1 - lat2, (lng1 - lng2) * math.cos(math.radians(lat1))) * 111200


def _near(lat1, lng1, lat2, lng2, km) -> bool:
    return _m(lat1, lng1, lat2, lng2) <= km * 1000


def label(km: float) -> str:
    """'3358' for a km post, 'PK4' for a picket (km 3357.4 = 400 m past post 3357), '3358+350' for anything else."""
    if abs(km - round(km)) < 1e-6:
        return str(int(round(km)))
    m = int(round(km * 1000))
    if m % 100 == 0:
        return f"PK{(m % 1000) // 100}"
    return f"{m // 1000}+{m % 1000:03d}"


def _data() -> dict:
    with _lock:
        if "marks" not in _cache:
            try:
                with open(FILE, encoding="utf-8") as f:
                    raw = json.load(f)["chains"]
            except (OSError, ValueError, KeyError):
                raw = []
            marks_, chains, grid, where = [], [], {}, {}
            for ci, points in enumerate(raw):
                chain, s0 = [], []
                for pi, (k, pk, lat, lng) in enumerate(points):
                    # AISUP gives a picket the km it lies in: "3358 PK1" is 100 m past post 3357, so its chainage is 3357.1
                    x = {"id": f"{k}.{pk}@{lat:.5f},{lng:.5f}", "line": None,
                         "km": round(k - 1 + pk / 10, 1) if pk else float(k), "label": f"PK{pk}" if pk else str(k),
                         "lat": lat, "lng": lng, "source": "aisup"}
                    s0.append(s0[-1] + _m(chain[-1]["lat"], chain[-1]["lng"], lat, lng) if chain else 0.0)
                    chain.append(x)
                    where[x["id"]] = (ci, pi)
                    grid.setdefault((math.floor(lat / CELL), math.floor(lng / CELL)), []).append((lat, lng))
                marks_ += chain
                chains.append({"marks": chain, "s0": s0,
                               "posts": [i for i, x in enumerate(chain) if not x["label"].startswith("PK")]})
            _cache.update(marks=marks_, chains=chains, grid=grid, where=where, by_id={x["id"]: x for x in marks_})
        return _cache


def available() -> bool:
    return bool(_data()["marks"])


def covered(lat: float, lng: float) -> bool:
    """AISUP has a km post or picket within COVER_KM of the point (where it stands in the file: edits do not change it)."""
    grid = _data()["grid"]
    if not grid:
        return False
    cy, cx, k = math.floor(lat / CELL), math.floor(lng / CELL), math.cos(math.radians(lat))
    lim = (COVER_KM / 111.2) ** 2
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            for la, ln in grid.get((cy + dy, cx + dx), ()):
                if (la - lat) ** 2 + ((ln - lng) * k) ** 2 <= lim:
                    return True
    return False


# ---------- the track of a chain ----------
def _at(chain: dict, s: float) -> tuple[float, float]:
    """(lat, lng) of the place s metres along the chain's track."""
    s0, pts = chain["s0"], chain["marks"]
    i = min(max(bisect.bisect_right(s0, s) - 1, 0), len(pts) - 2)
    a, b, d = pts[i], pts[i + 1], s0[i + 1] - s0[i]
    t = min(max((s - s0[i]) / d, 0.0), 1.0) if d else 0.0
    return round(a["lat"] + (b["lat"] - a["lat"]) * t, 6), round(a["lng"] + (b["lng"] - a["lng"]) * t, 6)


def _project(chain: dict, lat: float, lng: float, lo: float, hi: float) -> float:
    """The place on the chain's track, between lo and hi metres, nearest to the point."""
    s0, pts = chain["s0"], chain["marks"]
    k = math.cos(math.radians(lat))
    best, best_s = None, lo
    for i in range(max(bisect.bisect_right(s0, lo) - 1, 0), len(pts) - 1):
        if s0[i] > hi:
            break
        d = s0[i + 1] - s0[i]
        if not d:
            continue
        ax, ay = (pts[i]["lng"] - lng) * k, pts[i]["lat"] - lat
        dx, dy = (pts[i + 1]["lng"] - lng) * k - ax, pts[i + 1]["lat"] - lat - ay
        t = -(ax * dx + ay * dy) / (dx * dx + dy * dy)
        t = min(max(t, (lo - s0[i]) / d, 0.0), (hi - s0[i]) / d, 1.0)
        dist = (ax + dx * t) ** 2 + (ay + dy * t) ** 2
        if best is None or dist < best:
            best, best_s = dist, s0[i] + d * t
    return best_s


def _post_s(e: dict, chain: dict, i: int) -> float:
    """Where the km post i of the chain stands along the track now."""
    return (e["marks"].get(chain["marks"][i]["id"]) or {}).get("s", chain["s0"][i])


def _spread(e: dict) -> dict:
    """{id: (lat, lng)} of the pickets that moved with their km posts: between two posts (or a post and the end of
    the chain) the pickets keep the proportions they have in the file."""
    d = _data()
    out = {}
    for ci in {d["where"][i][0] for i, x in e["marks"].items() if "s" in x and i in d["where"]}:
        chain = d["chains"][ci]
        s0, pts, posts = chain["s0"], chain["marks"], set(chain["posts"])
        stops = sorted(posts | {0, len(pts) - 1})  # an end of the chain that is a picket keeps its place
        for a, b in zip(stops, stops[1:]):
            sa = _post_s(e, chain, a) if a in posts else s0[a]
            sb = _post_s(e, chain, b) if b in posts else s0[b]
            if b - a < 2 or (sa == s0[a] and sb == s0[b]) or s0[b] == s0[a]:
                continue
            for i in range(a + 1, b):
                out[pts[i]["id"]] = _at(chain, sa + (s0[i] - s0[a]) / (s0[b] - s0[a]) * (sb - sa))
    return out


# ---------- edits ----------
def load_edits(strict: bool = False) -> dict:
    """strict (before a write): a file that cannot be read is an error, not "no edits" - else the write would wipe it."""
    try:
        with open(EDITS_FILE, encoding="utf-8") as f:
            e = json.load(f)
    except FileNotFoundError:
        e = {}
    except (OSError, ValueError):
        if strict:
            raise
        e = {}
    marks_ = e.get("marks") if isinstance(e.get("marks"), dict) else {}
    added = [x for x in e.get("added", []) if isinstance(x, dict) and "id" in x]
    return {"marks": {k: v for k, v in marks_.items() if isinstance(v, dict) and v}, "added": added}


def _save(e: dict):
    e["marks"] = {k: v for k, v in e["marks"].items() if v}
    os.makedirs(os.path.dirname(EDITS_FILE) or ".", exist_ok=True)
    tmp = EDITS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(e, f, ensure_ascii=False, indent=1)
    os.replace(tmp, EDITS_FILE)


def _edit(fn):
    """Runs fn(edits) under the lock and saves; fn returns the result (a str = an error code, falsy = nothing
    changed: neither is saved)."""
    with _edits_lock:
        e = load_edits(strict=True)
        r = fn(e)
        if r and not isinstance(r, str):
            _save(e)
        return r


def is_mark(mark_id: str | None) -> bool:
    return bool(mark_id) and (mark_id in _data()["by_id"] or mark_id.startswith("a"))


def _added(e: dict, mark_id: str) -> dict | None:
    return next((x for x in e["added"] if x["id"] == mark_id), None)


def move(mark_id: str, lat: float, lng: float) -> dict | str | None:
    """Puts the mark where it was dropped: on its track when dropped within SNAP_M of it, else right there.
    A km post takes its pickets along: the ones up to the posts next to it are spread anew along the track (see
    _spread); it cannot pass those posts ("wrong_side"). A picket moves alone.
    Returns {"pickets": how many moved with it, "lat", "lng": where it stands}, an error code, or None (unknown mark)."""
    d = _data()

    def go(e):
        a = _added(e, mark_id)
        if a:
            a.update(lat=lat, lng=lng)
            return {"pickets": 0, "lat": lat, "lng": lng}
        if mark_id not in d["by_id"]:
            return None
        ci, pi = d["where"][mark_id]
        chain = d["chains"][ci]
        posts, last = chain["posts"], len(chain["marks"]) - 1
        if not last:
            e["marks"].setdefault(mark_id, {}).update(lat=lat, lng=lng)
            return {"pickets": 0, "lat": lat, "lng": lng}
        # the posts next to the mark along the track (for a picket: the posts of its km)
        n = bisect.bisect_left(posts, pi)
        before = posts[n - 1] if n else None
        after = next((i for i in posts[n:] if i != pi), None)
        lo = _post_s(e, chain, before) if before is not None else 0.0
        hi = _post_s(e, chain, after) if after is not None else chain["s0"][-1]
        s = _project(chain, lat, lng, lo, hi)
        on_track = _at(chain, s)
        put = on_track if _m(lat, lng, *on_track) <= SNAP_M else (lat, lng)
        if pi not in posts:
            e["marks"].setdefault(mark_id, {}).update(lat=put[0], lng=put[1])
            return {"pickets": 0, "lat": put[0], "lng": put[1]}
        if (before is not None and s < lo + MIN_GAP_M) or (after is not None and s > hi - MIN_GAP_M):
            return "wrong_side"
        e["marks"].setdefault(mark_id, {}).update(lat=put[0], lng=put[1], s=round(s, 1))
        # the pickets between this post and the posts next to it (or the ends of the chain)
        return {"pickets": (pi - (before + 1 if before is not None else 0)) + ((after - 1 if after is not None else last) - pi),
                "lat": put[0], "lng": put[1]}

    return _edit(go)


def set_hidden(mark_id: str, hidden: bool) -> bool:
    def go(e):
        a = _added(e, mark_id)
        if a:
            a["hidden"] = hidden
        elif mark_id in _data()["by_id"]:
            x = e["marks"].setdefault(mark_id, {})
            if hidden:
                x["hidden"] = True
            else:
                x.pop("hidden", None)
        else:
            return False
        return True
    return _edit(go)


def renumber(mark_id: str, km: float) -> bool:
    def go(e):
        a = _added(e, mark_id)
        if a:
            a["km"] = km
        elif mark_id in _data()["by_id"]:
            x = e["marks"].setdefault(mark_id, {})
            if abs(_data()["by_id"][mark_id]["km"] - km) < 1e-6:
                x.pop("km", None)
            else:
                x["km"] = km
        else:
            return False
        return True
    return _edit(go)


def add(km: float, lat: float, lng: float) -> dict:
    item = {"id": f"a{int(time.time() * 1000)}", "km": km, "lat": lat, "lng": lng}
    _edit(lambda e: e["added"].append(item) or True)
    return item


def reset(mark_id: str) -> bool:
    """Back to AISUP: its place (the pickets a km post took along return too) and number. An added mark is removed."""
    def go(e):
        if _added(e, mark_id):
            e["added"] = [x for x in e["added"] if x["id"] != mark_id]
            return True
        x = e["marks"].get(mark_id)
        if not x or not ({"lat", "lng", "km"} & x.keys()):
            return False
        for k in ("lat", "lng", "s", "km"):
            x.pop(k, None)
        return True
    return _edit(go)


def delete(mark_id: str, km_to: float | None = None) -> int:
    """Deletes the mark; a km post goes with its pickets, km_to deletes the posts (and pickets) up to that km too."""
    def go(e):
        cur = {x["id"]: x for x in _all(e, admin=True)}
        start = cur.get(mark_id)
        if not start:
            return 0
        lo = start["km"]
        whole = abs(lo - round(lo)) < 1e-6
        hi = lo if km_to is None else km_to
        lo, hi = min(lo, hi), max(lo, hi)
        if whole:  # the pickets of a km post are the ones before it: post 3358 goes with 3357.1 .. 3357.9
            lo -= 0.95
        reach = (hi - lo) * STRETCH_KM + 2 if whole else 0
        ids = [mark_id] if not whole else [
            x["id"] for x in cur.values()
            if lo - 1e-6 <= x["km"] <= hi + 1e-6 and (x["id"] == mark_id or _near(start["lat"], start["lng"], x["lat"], x["lng"], reach))]
        g = int(time.time() * 1000)
        for i in ids:
            a = _added(e, i)
            if a:
                a["deleted"] = g
            else:
                e["marks"].setdefault(i, {})["deleted"] = g
        return len(ids)
    return _edit(go) or 0


def restore(g: int | None) -> int:
    def go(e):
        n = 0
        for x in list(e["marks"].values()) + e["added"]:
            if x.get("deleted") is not None and (g is None or x["deleted"] == g):
                x.pop("deleted")
                n += 1
        return n
    return _edit(go) or 0


def reset_all():
    with _edits_lock:
        _save({"marks": {}, "added": []})


def _text(km: float) -> str:
    return label(km) if abs(km - round(km)) < 1e-6 else f"{int(km + 1e-6)}+{int(round((km % 1) * 1000)):03d}"


def journal() -> list[dict]:
    """The changes for the km editor's journal (the entries carry `aisup`, so undoing them comes back here)."""
    e = load_edits()
    by_id = _data()["by_id"]
    out, groups = [], {}

    def entry(typ, mark_id, km, lat, lng, **kw):
        out.append({"type": typ, "aisup": True, "id": mark_id, "km": km, "text": _text(km), "lat": lat, "lng": lng, **kw})

    for mark_id, x in e["marks"].items():
        base = by_id.get(mark_id)
        if not base:
            continue
        km, lat, lng = x.get("km", base["km"]), x.get("lat", base["lat"]), x.get("lng", base["lng"])
        if {"lat", "lng", "km"} & x.keys():
            entry("anchor", mark_id, km, lat, lng)
        if x.get("hidden"):
            entry("hidden", mark_id, km, lat, lng)
        if x.get("deleted") is not None:
            groups.setdefault(x["deleted"], []).append((km, lat, lng))
    for a in e["added"]:
        entry("anchor", a["id"], a["km"], a["lat"], a["lng"], added=True)
        if a.get("hidden"):
            entry("hidden", a["id"], a["km"], a["lat"], a["lng"])
        if a.get("deleted") is not None:
            groups.setdefault(a["deleted"], []).append((a["km"], a["lat"], a["lng"]))
    for g, xs in groups.items():
        xs.sort()
        posts = [x for x in xs if abs(x[0] - round(x[0])) < 1e-6]
        first, last = (posts[0], posts[-1]) if posts else (xs[0], xs[-1])
        mid = xs[len(xs) // 2]
        text = _text(first[0]) + (f"–{label(last[0])}" if posts and last[0] != first[0] else "")
        out.append({"type": "deleted", "aisup": True, "g": g, "count": len(xs), "km": first[0], "lat": mid[1], "lng": mid[2], "text": text})
    return out


# ---------- the marks shown ----------
def _all(e: dict, admin: bool) -> list[dict]:
    """Every mark with the edits applied (deleted ones left out; hidden ones only for admins)."""
    spread = _spread(e) if e["marks"] else {}
    out = []
    for x in _data()["marks"]:
        ed = e["marks"].get(x["id"])
        lat, lng = spread.get(x["id"], (x["lat"], x["lng"]))
        if ed:
            if ed.get("deleted") is not None or (ed.get("hidden") and not admin):
                continue
            km = ed.get("km", x["km"])
            x = {**x, "km": km, "label": label(km) if "km" in ed else x["label"], "lat": ed.get("lat", lat),
                 "lng": ed.get("lng", lng), "hidden": bool(ed.get("hidden")), "manual": bool({"lat", "km"} & ed.keys())}
        else:
            x = {**x, "lat": lat, "lng": lng, "hidden": False, "manual": False}
        out.append(x)
    for a in e["added"]:
        if a.get("deleted") is not None or (a.get("hidden") and not admin):
            continue
        out.append({"id": a["id"], "line": None, "km": a["km"], "label": label(a["km"]), "lat": a["lat"], "lng": a["lng"],
                    "source": "aisup", "hidden": bool(a.get("hidden")), "manual": True, "added": True})
    return out


def between(id_a: str, id_b: str) -> list[list[float]] | None:
    """[[lat, lng], ...] of the track from one mark to another, through the marks that stand between them (where they
    stand now, with the edits). None when the two are not marks of one track (one chain)."""
    d = _data()
    wa, wb = d["where"].get(id_a), d["where"].get(id_b)
    if not wa or not wb or wa[0] != wb[0] or wa[1] == wb[1]:
        return None
    e = load_edits()
    chain = d["chains"][wa[0]]["marks"]
    lo, hi = sorted((wa[1], wb[1]))
    if e["marks"]:
        now = {x["id"]: x for x in _all(e, admin=True)}  # a deleted mark is not there: the track goes past it
        pts = [now[x["id"]] if x["id"] in now else (x if i in (lo, hi) else None) for i, x in enumerate(chain[lo:hi + 1], lo)]
    else:
        pts = chain[lo:hi + 1]
    out = [[x["lat"], x["lng"]] for x in pts if x]
    return out if wa[1] < wb[1] else out[::-1]


def marks(step: float, bbox=None, admin: bool = False, limit: int = 6000) -> list[dict]:
    """Km posts every `step` km (1, 2, 5, 10) or, for step 0.1, km posts with their pickets, inside bbox."""
    every = 1 if step < 1 else int(step)
    out = []
    for x in _all(load_edits(), admin):
        if bbox and not (bbox[0] <= x["lng"] <= bbox[2] and bbox[1] <= x["lat"] <= bbox[3]):
            continue
        post = abs(x["km"] - round(x["km"])) < 1e-6
        if not post and step >= 1 and (x["label"].startswith("PK") or step > 2):
            continue  # pickets only with pickets; a mark like "3358+350" from zoom 11
        if post and every > 1 and int(round(x["km"])) % every:
            continue
        out.append(x)
        if len(out) >= limit:
            break
    return out
