from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from config import Config
from database.db import db_session, init_db
from database.migrations import run_migrations
from database.seed import seed_database
from routes.auth_routes import router as auth_router
from routes.deps import AuthRedirectException, get_request_context, render
from routes.public_routes import router as public_router
from routes.workspace_routes import router as workspace_router
from services.synthetic_seed import ensure_synthetic_demo_data

BASE_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    Path(Config.PRIVATE_UPLOAD_FOLDER).mkdir(parents=True, exist_ok=True)
    init_db()
    with db_session() as db:
        seed_database(db)
        run_migrations(db)
        ensure_synthetic_demo_data(db)
    yield


app = FastAPI(
    title=Config.APP_NAME,
    description=Config.APP_DESCRIPTION,
    docs_url=None if Config.ENV == "production" else "/api/docs",
    redoc_url=None,
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

app.include_router(public_router)
app.include_router(auth_router)
app.include_router(workspace_router)


@app.exception_handler(AuthRedirectException)
async def auth_redirect_handler(request: Request, exc: AuthRedirectException):
    return RedirectResponse(url=exc.location, status_code=303)


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    template = "errors/403.html" if exc.status_code == 403 else "errors/404.html"
    with db_session() as db:
        ctx = {
            "request": request,
            "db": db,
            "session": {"nonce": "", "user_id": None, "is_new": False},
            "current_user": None,
            "csrf_token": "",
            "flash": None,
            "open_alerts_count": 0,
        }
        try:
            ctx = get_request_context(request, db)
        except Exception:
            pass
        return render(request, template, ctx, {"detail": exc.detail}, status_code=exc.status_code)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=False)

