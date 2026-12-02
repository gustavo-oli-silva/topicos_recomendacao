"""Perfil do usuário (média ponderada por recência) e geração de candidatos por modelo.

Tudo trabalha no "espaço do catálogo": a faixa ``catalog_ids[j]`` é o item ``j``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd
import scipy.sparse as sp

from recsys.baselines import catalog_index


def _row_normalize(M: sp.csr_matrix) -> sp.csr_matrix:
    s = np.asarray(M.sum(axis=1)).ravel()
    return sp.diags(1.0 / np.maximum(s, 1e-30)) @ M


def l2_rows(X: np.ndarray) -> np.ndarray:
    return X / np.maximum(np.linalg.norm(X, axis=1, keepdims=True), 1e-12)


@dataclass
class Stage:
    """Tudo que uma etapa (dev ou final) precisa para gerar e avaliar recomendações."""

    name: str
    catalog: np.ndarray            # track_ids do catálogo, ordenados
    users: np.ndarray              # user_ids avaliados
    W: sp.csr_matrix               # usuários × itens: escutas ponderadas por recência, linhas somam 1
    counts: sp.csr_matrix          # usuários × itens: número de escutas
    rel_new: list[np.ndarray]      # por usuário: itens relevantes novos
    rel_all: list[np.ndarray]      # por usuário: itens relevantes (inclui repetições)
    cutoff: pd.Timestamp
    extra: dict = field(default_factory=dict)

    @property
    def n_items(self) -> int:
        return len(self.catalog)


def make_stage(name: str, history: pd.DataFrame, catalog_ids: np.ndarray, targets: pd.DataFrame,
               half_life_days: float = 30.0) -> Stage:
    """Monta a etapa: perfis dos usuários avaliados (só com ``history``) e seus alvos."""
    users = np.sort(targets["user_id"].unique())
    row_of = pd.Series(np.arange(len(users)), index=users)
    h = history[history["user_id"].isin(users)]
    idx = catalog_index(h["track_id"].to_numpy(), catalog_ids)
    keep = idx >= 0
    h, idx = h[keep], idx[keep]
    rows = row_of.loc[h["user_id"].to_numpy()].to_numpy()

    cutoff = history["ts"].max()
    age_days = (cutoff - h["ts"]).dt.total_seconds().to_numpy() / 86400.0
    w = np.power(0.5, age_days / half_life_days)
    shape = (len(users), len(catalog_ids))
    W = sp.csr_matrix((w, (rows, idx)), shape=shape)
    W.sum_duplicates()
    counts = sp.csr_matrix((np.ones(len(idx), dtype=np.float32), (rows, idx)), shape=shape)
    counts.sum_duplicates()

    t = targets.assign(item=catalog_index(targets["track_id"].to_numpy(), catalog_ids))
    t = t[t["item"] >= 0]
    t["row"] = row_of.loc[t["user_id"].to_numpy()].to_numpy()
    rel_all = [np.array([], dtype=np.int64)] * len(users)
    rel_new = [np.array([], dtype=np.int64)] * len(users)
    for r, g in t.groupby("row"):
        rel_all[r] = g["item"].to_numpy()
        rel_new[r] = g.loc[g["is_new"], "item"].to_numpy()

    return Stage(name, catalog_ids, users, _row_normalize(W).astype(np.float32).tocsr(),
                 counts.tocsr(), rel_new, rel_all, cutoff)


# --- funções de pontuação: (stage, linhas de usuários) -> matriz densa usuários × itens -------------

Scorer = Callable[[Stage, np.ndarray], np.ndarray]


def score_constant(v: np.ndarray) -> Scorer:
    """Mesma pontuação para todos os usuários (popularidade)."""
    v = np.asarray(v, dtype=np.float32)
    return lambda st, rows: np.broadcast_to(v, (len(rows), len(v))).copy()


def score_history() -> Scorer:
    """Faixas que o próprio usuário mais ouviu recentemente (só faz sentido sem excluir as já ouvidas)."""
    return lambda st, rows: st.W[rows].toarray()


def score_item_item(C: sp.csr_matrix) -> Scorer:
    """Soma das similaridades item-item (coocorrência) com o histórico ponderado do usuário."""
    return lambda st, rows: (st.W[rows] @ C).toarray()


def score_tfidf(T: sp.csr_matrix) -> Scorer:
    """Cosseno entre o perfil TF-IDF do usuário (soma ponderada das faixas) e cada faixa."""
    def f(st, rows):
        Q = (st.W[rows] @ T).toarray()
        Q = l2_rows(Q).astype(np.float32)
        return np.asarray(T @ Q.T).T
    return f


def score_bm25(B: sp.csr_matrix, X: sp.csr_matrix) -> Scorer:
    """BM25: a consulta são os termos das faixas do histórico (pesados pela recência), e cada faixa
    é pontuada pela soma dos pesos BM25 desses termos."""
    def f(st, rows):
        q = (st.W[rows] @ X).tocsr()
        return (q @ B.T).toarray()
    return f


def user_vectors(st: Stage, V: np.ndarray, rows: np.ndarray | None = None) -> np.ndarray:
    """Vetor do usuário = média dos vetores das faixas ouvidas, ponderada por recência (normalizado)."""
    W = st.W if rows is None else st.W[rows]
    return l2_rows(np.asarray(W @ V)).astype(np.float32)


def score_vectors(V: np.ndarray) -> Scorer:
    """Cosseno entre o vetor do usuário e cada faixa (busca exata)."""
    return lambda st, rows: user_vectors(st, V, rows) @ V.T


# --- geração de candidatos ---------------------------------------------------------------------------

def _top_k(S: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
    part = np.argpartition(-S, k, axis=1)[:, :k]
    vals = np.take_along_axis(S, part, axis=1)
    order = np.argsort(-vals, axis=1)
    return np.take_along_axis(part, order, axis=1), np.take_along_axis(vals, order, axis=1)


def generate(st: Stage, scorers: dict[str, Scorer], k: int = 200, exclude_seen: bool = True,
             feature_models: list[str] | None = None, chunk: int = 64):
    """Top-``k`` de cada modelo para todos os usuários da etapa.

    Devolve ``lists`` (modelo -> matriz usuários × k de itens) e, se ``feature_models`` for dado,
    um DataFrame com a união dos candidatos desses modelos e, para cada par usuário-item, a pontuação
    e a posição em **todos** os modelos (features do ranqueamento).
    """
    n = len(st.users)
    lists = {m: np.empty((n, k), dtype=np.int64) for m in scorers}
    feats = []
    for start in range(0, n, chunk):
        rows = np.arange(start, min(start + chunk, n))
        scores = {}
        if exclude_seen:
            seen = st.counts[rows].tocoo()
        for m, f in scorers.items():
            S = np.asarray(f(st, rows), dtype=np.float32)
            if exclude_seen:
                S[seen.row, seen.col] = -np.inf
            lists[m][rows], _ = _top_k(S, k)
            scores[m] = S
        if feature_models:
            for i, r in enumerate(rows):
                cand = np.unique(np.concatenate([lists[m][r] for m in feature_models]))
                d = {"row": np.full(len(cand), r), "item": cand}
                for m in scorers:
                    d[f"score_{m}"] = scores[m][i, cand]
                    rank = np.full(st.n_items, k + 1, dtype=np.int32)
                    rank[lists[m][r]] = np.arange(1, k + 1)
                    d[f"rank_{m}"] = rank[cand]
                feats.append(pd.DataFrame(d))
    return lists, (pd.concat(feats, ignore_index=True) if feats else None)


def rrf(lists: dict[str, np.ndarray], models: list[str], k: int, c: int = 60) -> np.ndarray:
    """Fusão por posição recíproca (Reciprocal Rank Fusion): híbrido simples, sem treino."""
    n = next(iter(lists.values())).shape[0]
    out = np.empty((n, k), dtype=np.int64)
    for r in range(n):
        score: dict[int, float] = {}
        for m in models:
            for pos, item in enumerate(lists[m][r]):
                score[item] = score.get(item, 0.0) + 1.0 / (c + pos + 1)
        best = sorted(score, key=score.get, reverse=True)[:k]
        out[r, :len(best)] = best
        out[r, len(best):] = -1
    return out
