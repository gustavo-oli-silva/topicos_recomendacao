"""Índices FAISS (Flat exato, HNSW, IVF, IVF-PQ), construção e medição de ANN Recall e latência."""
from __future__ import annotations

import time

import faiss
import numpy as np


def build(kind: str, X: np.ndarray, **p) -> tuple[faiss.Index, float]:
    """Constrói um índice por produto interno (= cosseno, pois os vetores são normalizados).

    kind: 'flat' | 'hnsw' (M, ef_construction) | 'ivf' (nlist) | 'ivfpq' (nlist, m).
    Devolve (índice, segundos de construção).
    """
    X = np.ascontiguousarray(X, dtype=np.float32)
    d = X.shape[1]
    ip = faiss.METRIC_INNER_PRODUCT
    t = time.perf_counter()
    if kind == "flat":
        idx = faiss.IndexFlatIP(d)
    elif kind == "hnsw":
        idx = faiss.IndexHNSWFlat(d, p.get("M", 32), ip)
        idx.hnsw.efConstruction = p.get("ef_construction", 200)
    elif kind == "ivf":
        idx = faiss.IndexIVFFlat(faiss.IndexFlatIP(d), d, p.get("nlist", 1024), ip)
        idx.train(X)
    elif kind == "ivfpq":
        idx = faiss.IndexIVFPQ(faiss.IndexFlatIP(d), d, p.get("nlist", 1024), p.get("m", 16), 8, ip)
        idx.train(X)
    else:
        raise ValueError(kind)
    idx.add(X)
    return idx, time.perf_counter() - t


def set_search_param(idx: faiss.Index, value: int) -> None:
    """efSearch (HNSW) ou nprobe (IVF); ignorado no Flat."""
    if isinstance(idx, faiss.IndexHNSW):
        idx.hnsw.efSearch = value
    elif isinstance(idx, faiss.IndexIVF):
        idx.nprobe = value


def search_one_by_one(idx: faiss.Index, Q: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
    """Busca uma consulta por vez, em 1 thread, como num pedido online. Devolve (ids, latências em ms)."""
    faiss.omp_set_num_threads(1)
    Q = np.ascontiguousarray(Q, dtype=np.float32)
    ids = np.empty((len(Q), k), dtype=np.int64)
    lat = np.empty(len(Q))
    for i in range(len(Q)):
        t = time.perf_counter()
        _, I = idx.search(Q[i : i + 1], k)
        lat[i] = (time.perf_counter() - t) * 1000
        ids[i] = I[0]
    faiss.omp_set_num_threads(0)
    return ids, lat


def ann_recall(I: np.ndarray, I_exact: np.ndarray, k: int) -> float:
    """Fração dos k vizinhos exatos que o índice aproximado também devolve (mede só a aproximação)."""
    return float(np.mean([len(np.intersect1d(a[:k], b[:k])) / k for a, b in zip(I, I_exact)]))


def save_index(idx: faiss.Index, path) -> None:
    """Grava o índice pelo Python: ``faiss.write_index`` (C++) falha em caminhos com acentos no Windows."""
    from pathlib import Path

    Path(path).write_bytes(faiss.serialize_index(idx).tobytes())


def load_index(path) -> faiss.Index:
    from pathlib import Path

    return faiss.deserialize_index(np.frombuffer(Path(path).read_bytes(), dtype=np.uint8))


def size_mb(idx: faiss.Index) -> float:
    return faiss.serialize_index(idx).nbytes / 1e6


def knn_graph(V: np.ndarray, k: int = 100, index: faiss.Index | None = None, power: float = 1.0,
              batch: int = 8192):
    """Grafo item × item com os ``k`` vizinhos mais próximos de cada item (sem o próprio item).

    Usa ``index`` (exato ou aproximado) para a busca; se ``None``, usa busca exata (Flat). O peso de
    cada aresta é ``max(cosseno, 0) ** power``: ``power > 1`` dá mais peso aos vizinhos mais fortes.
    Devolve (grafo esparso, segundos gastos na busca).
    """
    import scipy.sparse as sp

    V = np.ascontiguousarray(V, dtype=np.float32)
    if index is None:
        index, _ = build("flat", V)
    n = len(V)
    D = np.empty((n, k + 1), dtype=np.float32)
    I = np.empty((n, k + 1), dtype=np.int64)
    t = time.perf_counter()
    for s in range(0, n, batch):
        D[s : s + batch], I[s : s + batch] = index.search(V[s : s + batch], k + 1)
    secs = time.perf_counter() - t
    valid = (I != np.arange(n)[:, None]) & (I >= 0)
    order = np.argsort(~valid, axis=1, kind="stable")[:, :k]
    D, I, valid = (np.take_along_axis(a, order, axis=1) for a in (D, I, valid))
    w = np.where(valid, np.maximum(D, 0) ** power, 0).astype(np.float32)
    rows = np.repeat(np.arange(n), k)
    G = sp.csr_matrix((w.ravel(), (rows, np.where(valid, I, 0).ravel())), shape=(n, n))
    G.eliminate_zeros()
    return G, secs
