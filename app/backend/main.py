"""API FastAPI da demonstração.

Rodar da raiz do projeto (depois dos notebooks 01, 02, 04 e do scripts/clap_embeddings.py):
    uv run uvicorn app.backend.main:app        ->  http://localhost:8000

Endpoints:
  GET /api/users                  -> usuários de exemplo (avaliados no teste)
  GET /api/recommend/{user_id}    -> fileiras de recomendação (ranker + MMR, item2vec/HNSW, CLAP)
  POST /api/recommend/live        -> o mesmo, para o ouvinte "ao vivo" (histórico = escutas da sessão)
  GET /api/search?q=...           -> busca por texto em três "bibliotecários": BM25, MiniLM e CLAP
  GET /api/similar/{track_id}     -> vizinhos de uma faixa no item2vec e no CLAP
  GET /api/preview/{track_id}     -> capa e URL nova da prévia de 30 s (Deezer)
Serve também app/frontend como arquivos estáticos.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.backend.engine import Engine
from recsys.deezer import Deezer

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
state: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    state["engine"] = Engine(log=lambda m: print(f"[engine] {m}", flush=True))
    state["deezer"] = Deezer()
    yield
    state.clear()


app = FastAPI(title="Recomendação de faixas com Neural Search", lifespan=lifespan)


def engine() -> Engine:
    return state["engine"]


@app.get("/api/users")
def users():
    return engine().users()


@app.get("/api/recommend/{user_id}")
def recommend(user_id: int, mmr: float = Query(0.7, ge=0.0, le=1.0)):
    e = engine()
    if len(e.user_history(user_id)) == 0:
        raise HTTPException(404, "usuário sem histórico")
    return e.recommend(user_id, lam=mmr)


class Listen(BaseModel):
    track_id: int
    ts: datetime


class LiveSession(BaseModel):
    listens: list[Listen] = Field(default_factory=list, max_length=500)


@app.post("/api/recommend/live")
def recommend_live(body: LiveSession, mmr: float = Query(0.7, ge=0.0, le=1.0)):
    return engine().recommend_live([(x.track_id, x.ts) for x in body.listens], lam=mmr)


@app.get("/api/search")
def search(q: str = Query(..., min_length=1, max_length=200)):
    return engine().search(q)


@app.get("/api/similar/{track_id}")
def similar(track_id: int):
    if track_id not in engine().tracks.index:
        raise HTTPException(404, "faixa desconhecida")
    return engine().similar(track_id)


@lru_cache(maxsize=4096)
def _preview(track_id: int) -> dict | None:
    """Pede ao Deezer uma URL nova (as URLs de prévia expiram em algumas horas)."""
    e, dz = engine(), state["deezer"]
    if track_id in e.deezer.index:
        hit = dz.track(int(e.deezer.loc[track_id, "deezer_id"]))
        if hit:
            return hit
    t = e.tracks.loc[track_id]
    return dz.search_track(t["artist"], t["track"])


@app.get("/api/preview/{track_id}")
def preview(track_id: int):
    if track_id not in engine().tracks.index:
        raise HTTPException(404, "faixa desconhecida")
    hit = _preview(track_id)
    if not hit:
        raise HTTPException(404, "sem prévia no Deezer")
    return hit


app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
