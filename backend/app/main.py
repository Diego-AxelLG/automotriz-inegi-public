from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.endpoints import (
    brands,
    china,
    competition,
    market_share,
    origin,
    overview,
    ranking,
    segments,
    timeline,
)

app = FastAPI(
    title="Mercado Automotriz México API",
    version="0.1.0",
    description="Dashboard de ventas de vehículos ligeros — datos INEGI RAIAVL",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(overview.router, prefix="/api/v1")
app.include_router(market_share.router, prefix="/api/v1")
app.include_router(ranking.router, prefix="/api/v1")
app.include_router(segments.router, prefix="/api/v1")
app.include_router(origin.router, prefix="/api/v1")
app.include_router(brands.router, prefix="/api/v1")
app.include_router(competition.router, prefix="/api/v1")
app.include_router(china.router, prefix="/api/v1")
app.include_router(timeline.router, prefix="/api/v1")


@app.get("/api/v1/health")
def health():
    return {"status": "ok"}
