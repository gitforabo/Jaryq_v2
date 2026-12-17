from contextlib import asynccontextmanager
import asyncio
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import UPLOADS_DIR, FRONTEND_DIST_DIR, settings
from app.database import get_db
from app.migrate_legacy import init_schema_and_seed
from app.control_service import control_service
from app.sync_worker import sync_worker
from app.telegram_bot import telegram_service
from app.soap_client import soap_client
from app.mssql_client import mssql_client
from app.security import decode_access_token, get_current_user
from app.models import User
from app.ws_manager import ws_manager
from app.utils import logger, now_city
from app.routers import auth_users, gis_control, incidents_orders, reports_settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Запуск Jaryq v2...")
    init_schema_and_seed(import_legacy=False)
    control_service.start()
    sync_worker.start()
    telegram_service.start()
    yield
    logger.info("Остановка Jaryq v2...")
    await telegram_service.stop()
    await sync_worker.stop()
    await control_service.stop()
    await soap_client.logout()


app = FastAPI(
    title="Jaryq v2 — АСУНО г. Уральск",
    version="2.0.0",
    lifespan=lifespan,
)

cors_origins = settings.cors_origins_list
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins if cors_origins else ["*"],
    allow_credentials=bool(cors_origins),
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_users.router)
app.include_router(gis_control.router)
app.include_router(incidents_orders.router)
app.include_router(reports_settings.router)

UPLOADS_ROOT = UPLOADS_DIR.resolve()


@app.get("/api/health", tags=["health"])
async def healthcheck(db: Session = Depends(get_db)):
    pg_ok = False
    mssql_ok = False
    try:
        db.execute(text("SELECT 1"))
        pg_ok = True
    except Exception as exc:
        logger.error("PostgreSQL healthcheck failed: %s", exc)
    try:
        mssql_ok = await asyncio.to_thread(mssql_client.ping)
    except Exception as exc:
        logger.warning("MS SQL healthcheck failed: %s", exc)

    status_code = 200 if pg_ok else 503
    if status_code != 200:
        raise HTTPException(
            status_code=503,
            detail={"status": "degraded", "postgres": pg_ok, "mssql": mssql_ok},
        )
    return {
        "status": "ok" if mssql_ok else "degraded",
        "postgres": pg_ok,
        "mssql": mssql_ok,
        "time": now_city().strftime("%Y-%m-%d %H:%M:%S"),
    }


@app.get("/uploads/{filename:path}", include_in_schema=False)
def serve_protected_upload(filename: str, _: User = Depends(get_current_user)):
    """Раздача загруженных фотографий нарядов-заявок только авторизованным пользователям с защитой от Path Traversal."""
    target = (UPLOADS_ROOT / filename).resolve()
    if not target.is_relative_to(UPLOADS_ROOT) or not target.is_file():
        raise HTTPException(status_code=404, detail="Файл не найден")
    return FileResponse(str(target))


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, token: str = Query("")):
    payload = decode_access_token(token)
    if not payload:
        await websocket.close(code=4401)
        return
    await ws_manager.connect(websocket)
    try:
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_text('{"type":"pong"}')
    except WebSocketDisconnect:
        await ws_manager.disconnect(websocket)
    except Exception:
        await ws_manager.disconnect(websocket)


if FRONTEND_DIST_DIR.exists():
    DIST_ROOT = FRONTEND_DIST_DIR.resolve()
    assets_dir = DIST_ROOT / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        if full_path:
            target = (DIST_ROOT / full_path).resolve()
            if target.is_relative_to(DIST_ROOT) and target.is_file():
                return FileResponse(str(target))
        index_file = DIST_ROOT / "index.html"
        if index_file.exists():
            return FileResponse(str(index_file))
        return {"status": "Frontend not built yet"}
