"""Geradores de embeddings de faixa e utilitários para salvar e carregar vetores."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from recsys import config


def l2_normalize(X: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(X, axis=1, keepdims=True)
    return (X / np.maximum(norms, 1e-12)).astype(np.float32)


def save_vectors(name: str, track_ids: np.ndarray, X: np.ndarray, folder: Path = config.EMBEDDINGS_DIR) -> Path:
    """Salva vetores (normalizados) alinhados a ``track_ids`` em ``<folder>/<name>.npz``."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.npz"
    np.savez(path, track_ids=np.asarray(track_ids), vectors=l2_normalize(np.asarray(X, dtype=np.float32)))
    return path


def load_vectors(name: str, folder: Path = config.EMBEDDINGS_DIR) -> tuple[np.ndarray, np.ndarray]:
    """Carrega (track_ids, vectors) salvos por :func:`save_vectors`."""
    d = np.load(folder / f"{name}.npz")
    return d["track_ids"], d["vectors"]
