"""Read-only serving for verified batch snapshots."""

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .artifacts import Store

WEB = Path(__file__).parent / "web"


def create_app(root: Path) -> FastAPI:
    store = Store(root)
    app = FastAPI(title="Demand Planning Lab", version="1.0.0", docs_url=None, redoc_url=None)
    app.mount("/assets", StaticFiles(directory=WEB), name="assets")

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        )
        return response

    def read_active() -> tuple[str, dict]:
        try:
            return store.active()
        except (OSError, ValueError) as exc:
            raise HTTPException(
                status_code=503, detail="No verified planning snapshot is active."
            ) from exc

    @app.get("/", include_in_schema=False)
    def dashboard():
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/readyz")
    def ready():
        run_id, payload = read_active()
        return {"status": "ready", "run_id": run_id, "issue": payload["issue"]}

    @app.get("/api/v1/snapshot")
    def snapshot(request: Request):
        run_id, payload = read_active()
        etag = f'"{run_id}"'
        headers = {"ETag": etag, "Cache-Control": "no-cache"}
        accepted = [
            value.strip().removeprefix("W/")
            for value in (request.headers.get("if-none-match", "").split(","))
        ]
        if "*" in accepted or etag in accepted:
            return Response(status_code=304, headers=headers)
        return JSONResponse({"run_id": run_id, **payload}, headers=headers)

    return app
