"""Métricas: Recall/HitRate@K, NDCG/MRR/MAP@K, cobertura, diversidade, novidade, viés de popularidade.

``lists`` é uma matriz usuários × K de itens (posição 0 = topo); ``targets`` é uma lista, por usuário,
com os itens relevantes. Usuários sem itens relevantes são ignorados nas médias.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def per_user(lists: np.ndarray, targets: list[np.ndarray], k: int) -> pd.DataFrame:
    """Métricas de recuperação e ranqueamento por usuário, no top-``k``."""
    disc = 1.0 / np.log2(np.arange(2, k + 2))
    out = []
    for r, rel in enumerate(targets):
        if len(rel) == 0:
            continue
        hit = np.isin(lists[r, :k], rel)
        n_hit = hit.sum()
        idcg = disc[: min(len(rel), k)].sum()
        first = np.argmax(hit) if n_hit else -1
        prec_at = np.cumsum(hit) / np.arange(1, k + 1)
        out.append({
            "row": r,
            "recall": n_hit / len(rel),
            "hit": float(n_hit > 0),
            "precision": n_hit / k,
            "ndcg": (disc * hit).sum() / idcg,
            "mrr": 1.0 / (first + 1) if n_hit else 0.0,
            "map": (prec_at * hit).sum() / min(len(rel), k),
        })
    return pd.DataFrame(out)


def summary(lists: np.ndarray, targets: list[np.ndarray], k: int) -> dict:
    m = per_user(lists, targets, k).drop(columns="row").mean()
    return {f"{c}@{k}": v for c, v in m.items()}


def list_quality(lists: np.ndarray, k: int, n_items: int, artist_of: np.ndarray,
                 item_plays: np.ndarray) -> dict:
    """Qualidade da lista top-``k``: cobertura do catálogo, diversidade de artistas, novidade e popularidade.

    - cobertura: fração do catálogo que aparece em alguma lista;
    - artistas distintos: média de artistas diferentes por lista, dividida por ``k``;
    - novidade: média de -log2(fração das escutas) dos itens recomendados (maior = menos óbvio);
    - percentil de popularidade: posição média dos itens no ranking de popularidade (1 = mais popular).
    """
    L = lists[:, :k]
    L = L[(L >= 0).all(axis=1)]
    p = item_plays / item_plays.sum()
    pct = pd.Series(item_plays).rank(ascending=False, pct=True).to_numpy()
    return {
        f"cobertura@{k}": len(np.unique(L)) / n_items,
        f"artistas_distintos@{k}": np.mean([len(np.unique(artist_of[row])) for row in L]) / k,
        f"novidade@{k}": float(np.mean(-np.log2(np.maximum(p[L], 1e-12)))),
        f"percentil_popularidade@{k}": float(np.mean(pct[L])),
    }
