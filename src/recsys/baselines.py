"""Baselines: popularidade, coocorrência item-item em sessões e TF-IDF sobre artista + faixa."""
from __future__ import annotations

import numpy as np
import pandas as pd
import scipy.sparse as sp
from sklearn.feature_extraction.text import TfidfVectorizer


def catalog_index(track_ids: np.ndarray, catalog_ids: np.ndarray) -> np.ndarray:
    """Posição de cada ``track_id`` no catálogo ordenado; -1 se fora do catálogo."""
    pos = np.searchsorted(catalog_ids, track_ids)
    pos = np.clip(pos, 0, len(catalog_ids) - 1)
    return np.where(catalog_ids[pos] == track_ids, pos, -1)


def popularity(history: pd.DataFrame, catalog_ids: np.ndarray, recent_days: int = 90) -> pd.DataFrame:
    """Popularidade de cada faixa do catálogo: escutas, ouvintes e escutas nos últimos ``recent_days``."""
    h = history[history["track_id"].isin(catalog_ids)]
    cutoff = h["ts"].max() - pd.Timedelta(days=recent_days)
    out = pd.DataFrame({
        "plays": h.groupby("track_id").size(),
        "listeners": h.groupby("track_id")["user_id"].nunique(),
        "plays_recent": h[h["ts"] > cutoff].groupby("track_id").size(),
    }).reindex(catalog_ids).fillna(0).astype(np.int32)
    out.index.name = "track_id"
    return out


def session_sequences(history: pd.DataFrame, catalog_ids: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Sequências de escuta por sessão, já em índices do catálogo e sem repetições consecutivas.

    Devolve (idx, session) alinhados e ordenados por sessão e tempo. ``history`` precisa estar
    ordenado por usuário e tempo (como sai do notebook 01).
    """
    idx = catalog_index(history["track_id"].to_numpy(), catalog_ids)
    sess = history["session_id"].to_numpy()
    keep = idx >= 0
    idx, sess = idx[keep], sess[keep]
    first = np.ones(len(idx), dtype=bool)
    first[1:] = (idx[1:] != idx[:-1]) | (sess[1:] != sess[:-1])
    return idx[first].astype(np.int32), sess[first]


def cooccurrence(idx: np.ndarray, sess: np.ndarray, n_items: int, window: int = 3,
                 top_k: int = 100) -> sp.csr_matrix:
    """Matriz item × item de coocorrência dentro de uma janela de ``window`` posições na mesma sessão.

    Pares mais próximos pesam mais (1/distância). Cada linha mantém só os ``top_k`` vizinhos mais fortes.
    """
    C = sp.csr_matrix((n_items, n_items), dtype=np.float32)
    for lag in range(1, window + 1):
        a, b = idx[:-lag], idx[lag:]
        ok = (sess[:-lag] == sess[lag:]) & (a != b)
        a, b = a[ok], b[ok]
        w = np.full(len(a), 1.0 / lag, dtype=np.float32)
        C = C + sp.csr_matrix((np.concatenate([w, w]), (np.concatenate([a, b]), np.concatenate([b, a]))),
                              shape=(n_items, n_items))
    return _top_k_per_row(C.tocsr(), top_k)


def _top_k_per_row(C: sp.csr_matrix, k: int) -> sp.csr_matrix:
    rows, cols, vals = [], [], []
    for i in range(C.shape[0]):
        s, e = C.indptr[i], C.indptr[i + 1]
        if e == s:
            continue
        d, c = C.data[s:e], C.indices[s:e]
        if e - s > k:
            top = np.argpartition(-d, k)[:k]
            d, c = d[top], c[top]
        rows.append(np.full(len(c), i, dtype=np.int32)); cols.append(c); vals.append(d)
    return sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=C.shape)


def track_texts(tracks: pd.DataFrame, catalog_ids: np.ndarray) -> list[str]:
    """Texto de cada faixa do catálogo: ``"artista - faixa"``."""
    t = tracks.loc[catalog_ids]
    return (t["artist"] + " - " + t["track"]).tolist()


def tfidf_items(texts: list[str]) -> tuple[TfidfVectorizer, sp.csr_matrix]:
    """Matriz TF-IDF (linhas normalizadas) das faixas, por palavras de artista + faixa."""
    vec = TfidfVectorizer(lowercase=True, min_df=2, sublinear_tf=True, token_pattern=r"(?u)\b\w+\b")
    X = vec.fit_transform(texts).astype(np.float32)
    return vec, X.tocsr()


def bm25_items(texts: list[str], k1: float = 1.2, b: float = 0.75) -> tuple[sp.csr_matrix, sp.csr_matrix]:
    """Pesos BM25 das faixas (lado do documento) e matriz binária de termos (lado da consulta).

    Mesma tokenização do TF-IDF (palavras de ``artista - faixa``, termos em pelo menos 2 faixas).
    ``k1`` controla a saturação de termos repetidos; ``b``, a normalização pelo tamanho do texto.
    Devolve (B, X): ``B[i, t]`` é a contribuição do termo ``t`` para a faixa ``i``; ``X`` indica
    quais termos cada faixa contém, para montar a consulta a partir do histórico do usuário.
    """
    from sklearn.feature_extraction.text import CountVectorizer

    cv = CountVectorizer(lowercase=True, min_df=2, token_pattern=r"(?u)\b\w+\b")
    tf = cv.fit_transform(texts).astype(np.float32).tocsr()
    n = tf.shape[0]
    dl = np.asarray(tf.sum(axis=1)).ravel()
    df = np.bincount(tf.indices, minlength=tf.shape[1])
    idf = np.log(1 + (n - df + 0.5) / (df + 0.5)).astype(np.float32)
    rows = np.repeat(np.arange(n), np.diff(tf.indptr))
    t = tf.data
    norm = k1 * (1 - b + b * dl[rows] / dl.mean())
    B = sp.csr_matrix((t * (k1 + 1) / (t + norm) * idf[tf.indices], tf.indices, tf.indptr), shape=tf.shape)
    X = tf.copy(); X.data[:] = 1
    return B.astype(np.float32), X
