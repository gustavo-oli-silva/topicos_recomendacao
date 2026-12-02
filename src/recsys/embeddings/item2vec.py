"""item2vec: Word2Vec (gensim) treinado sobre sessões do período de treino.

Cada sessão vira uma "frase" e cada faixa uma "palavra": faixas ouvidas perto umas das outras,
por muitos usuários, ficam com vetores próximos.
"""
from __future__ import annotations

import os

import numpy as np
from gensim.models import Word2Vec

from recsys import config


def sentences_from_sessions(idx: np.ndarray, sess: np.ndarray, min_len: int = 2) -> list[list[str]]:
    """Converte sequências (índices do catálogo) em listas de tokens, uma por sessão.

    Os tokens são strings compartilhadas (uma por item), para não duplicar memória.
    """
    vocab = np.array([str(i) for i in range(int(idx.max()) + 1)], dtype=object)
    cuts = np.flatnonzero(np.diff(sess)) + 1
    return [s.tolist() for s in np.split(vocab[idx], cuts) if len(s) >= min_len]


def train_item2vec(sentences: list[list[str]], n_items: int, dim: int = config.ITEM2VEC_DIM,
                   window: int = 5, epochs: int = 10, negative: int = 10, sample: float = 1e-4, ns_exponent: float = -0.5,
                   seed: int = config.SEED) -> np.ndarray:
    """Treina skip-gram com amostragem negativa e devolve a matriz (n_items × dim) na ordem do catálogo.

    ``ns_exponent=-0.5`` (em vez do 0.75 do Word2Vec para texto) foi escolhido na validação
    (scripts/ajuste_item2vec.py), seguindo Caselles-Dupré et al. (2018).
    Itens que não aparecem em nenhuma sessão com 2+ faixas ficam com vetor zero.
    """
    model = Word2Vec(
        sentences=sentences, vector_size=dim, window=window, min_count=1, sg=1,
        negative=negative, sample=sample, ns_exponent=ns_exponent, epochs=epochs, seed=seed,
        workers=max(1, (os.cpu_count() or 2) - 1),
    )
    X = np.zeros((n_items, dim), dtype=np.float32)
    keys = np.array([int(k) for k in model.wv.index_to_key])
    X[keys] = model.wv.vectors
    return X
