"""Features de ranqueamento, ranker LightGBM e re-ranking por diversidade (MMR)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import scipy.sparse as sp

from recsys.candidates import Stage


def artist_codes(tracks: pd.DataFrame, catalog_ids: np.ndarray) -> np.ndarray:
    """Código do artista (nome normalizado) de cada item do catálogo."""
    codes, _ = pd.factorize(tracks.loc[catalog_ids, "artist"].str.strip().str.lower())
    return codes


def add_features(feats: pd.DataFrame, st: Stage, pop: pd.DataFrame, artist_of: np.ndarray) -> pd.DataFrame:
    """Acrescenta às pontuações dos modelos: popularidade, afinidade com o artista e tamanho do histórico."""
    f = feats.copy()
    items, rows = f["item"].to_numpy(), f["row"].to_numpy()
    for c in ["plays", "listeners", "plays_recent"]:
        f[f"log_{c}"] = np.log1p(pop[c].to_numpy()[items])

    n_art = artist_of.max() + 1
    A = sp.csr_matrix((np.ones(len(artist_of), dtype=np.float32), (np.arange(len(artist_of)), artist_of)),
                      shape=(len(artist_of), n_art))
    share_recent = (st.W @ A).tocsr()                         # escutas recentes do usuário por artista
    cnt = st.counts @ A
    share_all = sp.diags(1.0 / np.maximum(np.asarray(cnt.sum(axis=1)).ravel(), 1)) @ cnt
    art = artist_of[items]
    f["artist_share_recent"] = np.asarray(share_recent[rows, art]).ravel()
    f["artist_share_all"] = np.asarray(share_all.tocsr()[rows, art]).ravel()
    f["artist_known"] = (f["artist_share_all"] > 0).astype(np.int8)
    f["log_user_history"] = np.log1p(np.asarray(st.counts.sum(axis=1)).ravel()[rows])
    return f


def add_labels(feats: pd.DataFrame, targets: list[np.ndarray]) -> pd.DataFrame:
    rel = pd.DataFrame([(r, i) for r, items in enumerate(targets) for i in items], columns=["row", "item"])
    rel["label"] = 1
    out = feats.merge(rel, on=["row", "item"], how="left")
    out["label"] = out["label"].fillna(0).astype(np.int8)
    return out


def feature_columns(feats: pd.DataFrame) -> list[str]:
    return [c for c in feats.columns if c not in ("row", "item", "label")]


def train_ranker(train: pd.DataFrame, valid: pd.DataFrame, cols: list[str], seed: int = 42):
    """LambdaRank (LightGBM) com parada antecipada em usuários separados para validação."""
    import lightgbm as lgb

    train, valid = train.sort_values("row"), valid.sort_values("row")
    model = lgb.LGBMRanker(
        objective="lambdarank", n_estimators=500, learning_rate=0.05, num_leaves=31,
        min_child_samples=100, subsample=0.8, subsample_freq=1, colsample_bytree=0.8,
        random_state=seed, verbose=-1,
    )
    model.fit(
        train[cols], train["label"], group=train.groupby("row").size().to_numpy(),
        eval_set=[(valid[cols], valid["label"])], eval_group=[valid.groupby("row").size().to_numpy()],
        eval_at=[10], callbacks=[lgb.early_stopping(30, verbose=False)],
    )
    return model


def lists_from_scores(feats: pd.DataFrame, score: np.ndarray, n_users: int, k: int):
    """Ordena os candidatos de cada usuário por ``score``.

    Devolve (itens, pontuações), matrizes usuários × k; posições vazias têm item -1.
    """
    f = feats[["row", "item"]].assign(s=score).sort_values(["row", "s"], ascending=[True, False])
    items = np.full((n_users, k), -1, dtype=np.int64)
    scores = np.full((n_users, k), -np.inf, dtype=np.float32)
    for r, g in f.groupby("row"):
        top = g.iloc[:k]
        items[r, : len(top)] = top["item"].to_numpy()
        scores[r, : len(top)] = top["s"].to_numpy()
    return items, scores


def mmr(lists: np.ndarray, scores: np.ndarray, V: np.ndarray, k: int, lam: float = 0.7) -> np.ndarray:
    """Maximal Marginal Relevance: troca um pouco de relevância por diversidade.

    ``lists``/``scores``: candidatos já ordenados (usuários × N) e suas pontuações. A cada passo escolhe
    o item que maximiza ``lam * relevância - (1 - lam) * similaridade máxima com os já escolhidos``,
    usando o cosseno entre vetores ``V``.
    """
    out = np.full((lists.shape[0], k), -1, dtype=np.int64)
    for r in range(lists.shape[0]):
        cand = lists[r][lists[r] >= 0]
        s = scores[r][: len(cand)]
        rel = (s - s.min()) / max(s.max() - s.min(), 1e-9)
        sim = V[cand] @ V[cand].T
        chosen = [0]
        max_sim = sim[0].copy()
        for _ in range(1, min(k, len(cand))):
            gain = lam * rel - (1 - lam) * max_sim
            gain[chosen] = -np.inf
            j = int(np.argmax(gain))
            chosen.append(j)
            max_sim = np.maximum(max_sim, sim[j])
        out[r, : len(chosen)] = cand[chosen]
    return out


class RankerEnsemble:
    """Média de rankers treinados em dobras de usuários (cada dobra reservada uma vez para parada antecipada).

    Com poucos usuários, um único ranker com parada antecipada é instável (pode parar com poucas
    árvores por ruído); a média de ``n_folds`` modelos reduz essa variância.
    """

    def __init__(self, feats: pd.DataFrame, cols: list[str], n_folds: int = 5, seed: int = 42):
        rng = np.random.default_rng(seed)
        rows = rng.permutation(feats["row"].unique())
        folds = np.array_split(rows, n_folds)
        self.cols = cols
        self.models = []
        for i, val_rows in enumerate(folds):
            va = feats[feats["row"].isin(val_rows)]
            tr = feats[~feats["row"].isin(val_rows)]
            self.models.append(train_ranker(tr, va, cols, seed=seed + i))

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return np.mean([m.predict(X[self.cols]) for m in self.models], axis=0)

    @property
    def n_trees(self) -> list[int]:
        return [m.best_iteration_ for m in self.models]

    def gain(self) -> pd.Series:
        g = sum(m.booster_.feature_importance("gain") for m in self.models)
        return pd.Series(g, index=self.cols)

    def save(self, folder) -> None:
        # grava pelo Python: o LightGBM (C++) não abre caminhos com acentos no Windows
        for i, m in enumerate(self.models):
            (folder / f"ranker_{i}.txt").write_text(m.booster_.model_to_string(), encoding="utf-8")


def load_rankers(folder, n: int) -> list:
    """Boosters salvos por :meth:`RankerEnsemble.save` (lidos pelo Python, pelo mesmo motivo)."""
    import lightgbm as lgb

    return [lgb.Booster(model_str=(folder / f"ranker_{i}.txt").read_text(encoding="utf-8")) for i in range(n)]
