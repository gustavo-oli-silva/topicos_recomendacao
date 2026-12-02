"""Embeddings de texto de artista + faixa com sentence-transformers/all-MiniLM-L6-v2."""
from __future__ import annotations

import numpy as np

from recsys import config


def encode_texts(texts: list[str], model_name: str = config.TEXT_MODEL, batch_size: int = 256) -> np.ndarray:
    """Codifica textos em vetores normalizados (modelo pré-treinado, sem ajuste fino)."""
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(model_name, device="cpu")
    return model.encode(texts, batch_size=batch_size, normalize_embeddings=True,
                        show_progress_bar=True, convert_to_numpy=True).astype(np.float32)
