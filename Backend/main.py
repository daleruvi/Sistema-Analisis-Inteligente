"""FastAPI entrypoint for the simplified MVP RAG backend."""

import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routers.ask import router as ask_router
from app.routers.datasets import router as datasets_router
from app.routers.health import router as health_router
from app.routers.load_from_url import router as load_from_url_router
from app.routers.reports import router as reports_router
from app.routers.upload import router as upload_router

load_dotenv()


def _get_allowed_origins() -> list[str]:
    configured = os.getenv("CORS_ALLOW_ORIGINS", "")
    if configured.strip():
        return [origin.strip() for origin in configured.split(",") if origin.strip()]

    return [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Log minimal startup information for local troubleshooting."""
    if os.getenv("GOOGLE_API_KEY"):
        print("GOOGLE_API_KEY cargada correctamente")
    else:
        print("WARNING: GOOGLE_API_KEY no encontrada en variables de entorno")
    print("Servidor iniciado correctamente")
    yield


app = FastAPI(title="Backend RAG MVP", lifespan=lifespan)

ALLOWED_ORIGINS = _get_allowed_origins()

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(load_from_url_router)
app.include_router(upload_router)
app.include_router(datasets_router)
app.include_router(ask_router)
app.include_router(reports_router)
app.include_router(health_router)


@app.get("/")
def read_root() -> dict[str, str]:
    """Expose a small status message for local development."""
    return {"message": "Backend RAG MVP activo"}
