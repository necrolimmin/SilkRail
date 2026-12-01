import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect, text

from .db import Base, engine
from .routers import (auth_routes, map_routes, station_routes, dashboard_routes, analytics_routes, users_routes, records_routes,
                      argus_routes, roadworks_routes)

Base.metadata.create_all(engine)
# lightweight migrations for databases created before these columns existed
_NEW_COLUMNS = [
    ("users", "allowed_pages", "JSON"),
    ("users", "allowed_station_tabs", "JSON"),
    ("users", "granted_station_tabs", "JSON"),
    ("users", "allowed_mtus", "JSON"),
    ("users", "idle_minutes", "INTEGER DEFAULT 25"),
    ("stations", "country", "VARCHAR(64) DEFAULT 'O''zbekiston'"),
    ("stations", "road_name", "VARCHAR(128) DEFAULT 'O''zbekiston Temir Yo''llari (O''TY)'"),
    ("stations", "mtu_listed", "BOOLEAN DEFAULT FALSE"),
    ("argus_cameras", "title", "VARCHAR(200)"),
    ("track_classes", "batch", "BIGINT"),
]
with engine.begin() as conn:
    for table, col, ddl in _NEW_COLUMNS:
        if col not in {c["name"] for c in inspect(conn).get_columns(table)}:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}"))
    # track_classes.batch was first made a 32-bit integer; it holds a time in ms. PostgreSQL refuses such a
    # number ("integer out of range"), so the column is widened there. SQLite keeps any integer as it is.
    if conn.dialect.name == "postgresql":
        conn.execute(text("ALTER TABLE track_classes ALTER COLUMN batch TYPE BIGINT"))
    from .main_cleanup import remove_demo_cameras, reset_demo_inactive
    remove_demo_cameras(conn)
    reset_demo_inactive(conn)
    # project was renamed RailVision -> SilkRail
    conn.execute(text("UPDATE stations SET leader_email = REPLACE(leader_email, '@railvision.uz', '@silkrail.uz') "
                      "WHERE leader_email LIKE '%@railvision.uz'"))

# strict division by MTU: every station belongs to the MTU whose territory it stands in (app.scope)
from . import scope  # noqa: E402
from .db import SessionLocal  # noqa: E402
with SessionLocal() as _db:
    _moved = scope.sync_stations(_db)
    if _moved:
        print(f"[SilkRail] stations moved to the MTU of their territory: {_moved}")

app = FastAPI(title="SilkRail API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","),
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
)

@app.middleware("http")
async def isolate_uploads(request, call_next):
    """Uploaded files (incl. virtual tours with their own HTML/JS) are served sandboxed: an opaque origin that cannot
    read the app's storage or tokens, even when opened directly. CORS lets the sandboxed tour load its own files."""
    resp = await call_next(request)
    if request.url.path.startswith("/static/uploads/"):
        resp.headers["Content-Security-Policy"] = "sandbox allow-scripts allow-pointer-lock allow-popups allow-orientation-lock"
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


for r in (auth_routes, map_routes, station_routes, dashboard_routes, analytics_routes, users_routes, records_routes, argus_routes,
          roadworks_routes):
    app.include_router(r.router)
app.include_router(users_routes.settings_router)

os.makedirs("static", exist_ok=True)
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.on_event("startup")
def _warm_external_cache():
    from . import external
    external.warm_up()


@app.get("/api/health")
def health():
    return {"status": "ok"}
