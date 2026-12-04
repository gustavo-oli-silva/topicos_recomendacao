"""Motor da demonstração: carrega os artefatos dos notebooks e responde recomendações e buscas.

Usa as mesmas funções de ``recsys`` que foram avaliadas no notebook 04 (perfil por recência,
geração de candidatos dos 7 modelos, features e média dos rankers LightGBM, MMR), com os
parâmetros escolhidos na validação (``artifacts/models/pipeline.json``). O "usuário" é o estado
de um ouvinte do Last.fm 1K em 01/03/2009 (início do teste), e as faixas que ele de fato ouviu
depois são marcadas na tela.
"""
from __future__ import annotations

import json
import time

import faiss
import numpy as np
import pandas as pd
import scipy.sparse as sp

from recsys import config
from recsys.baselines import bm25_items, catalog_index, track_texts
from recsys.candidates import (generate, make_stage, score_bm25, score_constant,
                               score_item_item, score_tfidf, score_vectors)
from recsys.embeddings import load_vectors
from recsys.index import knn_graph, load_index, set_search_param
from recsys.ranking import add_features, artist_codes, load_rankers, mmr

P, M = config.PROCESSED_DIR, config.MODELS_DIR


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)


class Engine:
    def __init__(self, log=print):
        t0 = time.perf_counter()
        self.cfg = json.loads((M / "pipeline.json").read_text(encoding="utf-8"))
        self.tracks = pd.read_parquet(P / "tracks.parquet")
        self.cat = pd.read_parquet(P / "catalog_final.parquet")["track_id"].to_numpy()

        cols = ["user_id", "ts", "track_id", "period"]
        L = pd.read_parquet(P / "listens.parquet", columns=cols)
        self.hist = L[L["period"] != "test"].drop(columns="period").reset_index(drop=True)
        self._hist_users = self.hist["user_id"].to_numpy()
        self.targets = pd.read_parquet(P / "targets_test.parquet")
        del L
        log(f"dados: {len(self.hist):,} escutas de histórico")

        # modelos da etapa final (mesmos do notebook 04)
        self.pop = pd.read_parquet(M / "popularity_final.parquet")
        self.artist = artist_codes(self.tracks, self.cat)
        texts = track_texts(self.tracks, self.cat)
        self.B, self.Xb = bm25_items(texts, **self.cfg["bm25"])
        self.C = sp.load_npz(M / "cooc_final.npz")
        self.T = sp.load_npz(M / "tfidf_final.npz")
        ids, self.V = load_vectors("item2vec_final")
        assert (ids == self.cat).all()
        ids_t, Vt = load_vectors("minilm")
        self.Vt = Vt[np.searchsorted(ids_t, self.cat)]

        # índice HNSW do item2vec (escolhido no item 4 do relatório)
        self.hnsw = load_index(config.INDICES_DIR / "item2vec_final_hnsw.faiss")
        set_search_param(self.hnsw, self.cfg.get("hnsw_ef_search", 64))
        power = self.cfg["knn_power"]
        self.G_i2v = self._graph("i2v", lambda: knn_graph(self.V, 100, index=self.hnsw, power=power)[0])
        self.G_txt = self._graph("minilm", lambda: knn_graph(self.Vt, 100, power=power)[0])
        log(f"modelos carregados em {time.perf_counter() - t0:.0f}s")

        pop_score = (np.log1p(self.pop["plays_recent"].to_numpy())
                     + 1e-3 * np.log1p(self.pop["plays"].to_numpy()))
        self.scorers = {
            "pop": score_constant(pop_score),
            "tfidf": score_tfidf(self.T),
            "bm25": score_bm25(self.B, self.Xb),
            "cooc": score_item_item(self.C),
            "i2v_media": score_vectors(self.V),
            "i2v": score_item_item(self.G_i2v),
            "minilm": score_item_item(self.G_txt),
        }
        self.rankers = load_rankers(M, self.cfg["n_rankers"])
        self.features = self.cfg["features"]

        self._load_clap(log)
        self._load_search_index()
        self.warmup()
        log(f"pronto em {time.perf_counter() - t0:.0f}s")

    # --- carregamento ------------------------------------------------------------------------------

    def _graph(self, name, build):
        path = M / f"app_knn_{name}.npz"
        if path.exists():
            return sp.load_npz(path)
        G = build()
        sp.save_npz(path, G)
        return G

    def _load_clap(self, log):
        """Vetores CLAP (subconjunto com prévia) e metadados do Deezer; opcionais."""
        self.clap_ids = np.array([], dtype=np.int64)
        self.clap_V = np.zeros((0, 512), dtype=np.float32)
        self.deezer = pd.DataFrame()
        if (config.EMBEDDINGS_DIR / "clap.npz").exists():
            self.clap_ids, self.clap_V = load_vectors("clap")
            order = np.argsort(self.clap_ids)
            self.clap_ids, self.clap_V = self.clap_ids[order], self.clap_V[order]
            self.clap_index = faiss.IndexFlatIP(self.clap_V.shape[1])
            self.clap_index.add(self.clap_V)
            log(f"CLAP: {len(self.clap_ids):,} faixas com vetor de áudio")
        if (M / "deezer_tracks.parquet").exists():
            self.deezer = pd.read_parquet(M / "deezer_tracks.parquet")

    def _load_search_index(self):
        """Busca textual sobre o mesmo catálogo nos três "bibliotecários": as faixas com vetor CLAP."""
        from sklearn.feature_extraction.text import CountVectorizer

        ids = self.clap_ids if len(self.clap_ids) else self.cat[np.argsort(-self.pop["plays"].to_numpy())[:5000]]
        self.search_ids = np.sort(ids)
        texts = (self.tracks.loc[self.search_ids, "artist"] + " - " + self.tracks.loc[self.search_ids, "track"]).tolist()
        self.search_cv = CountVectorizer(lowercase=True, token_pattern=r"(?u)\b\w+\b")
        tf = self.search_cv.fit_transform(texts).astype(np.float32).tocsr()
        k1, b = self.cfg["bm25"]["k1"], self.cfg["bm25"]["b"]
        n, dl = tf.shape[0], np.asarray(tf.sum(axis=1)).ravel()
        df = np.bincount(tf.indices, minlength=tf.shape[1])
        idf = np.log(1 + (n - df + 0.5) / (df + 0.5)).astype(np.float32)
        rows = np.repeat(np.arange(n), np.diff(tf.indptr))
        norm = k1 * (1 - b + b * dl[rows] / dl.mean())
        self.search_bm25 = sp.csr_matrix((tf.data * (k1 + 1) / (tf.data + norm) * idf[tf.indices],
                                          tf.indices, tf.indptr), shape=tf.shape).tocsc()
        self.search_minilm = self.Vt[catalog_index(self.search_ids, self.cat)]

    # --- utilidades ---------------------------------------------------------------------------------

    def track_info(self, track_id: int, **extra) -> dict:
        t = self.tracks.loc[int(track_id)]
        d = {"track_id": int(track_id), "artist": t["artist"], "track": t["track"]}
        if int(track_id) in self.deezer.index:
            z = self.deezer.loc[int(track_id)]
            d.update(cover=z["cover"], deezer_id=int(z["deezer_id"]))
        d.update(extra)
        return d

    def user_history(self, user_id: int) -> pd.DataFrame:
        lo, hi = np.searchsorted(self._hist_users, [user_id, user_id + 1])
        return self.hist.iloc[lo:hi]

    def users(self, n: int = 40) -> list[dict]:
        """Usuários avaliados no teste, dos que mais têm faixas novas ouvidas depois (bons para a demo)."""
        t = self.targets[self.targets["is_new"]].groupby("user_id").size().rename("novas")
        out = []
        for uid, novas in t.sort_values(ascending=False).iloc[::max(1, len(t) // n)].head(n).items():
            h = self.user_history(uid)
            top = h["track_id"].map(self.tracks["artist"]).value_counts().head(3).index.tolist()
            out.append({"user_id": int(uid), "escutas": len(h), "novas_no_teste": int(novas), "top_artistas": top})
        return out

    # --- recomendação -------------------------------------------------------------------------------

    LIVE_USER = -1

    def recommend(self, user_id: int, k: int = 10, lam: float | None = 0.7) -> dict:
        t0 = time.perf_counter()
        h = self.user_history(user_id)
        tg = self.targets[self.targets["user_id"] == user_id]
        return self._recommend(user_id, h, tg, k, lam, t0)

    def recommend_live(self, listens: list[tuple[int, pd.Timestamp]], k: int = 10, lam: float | None = 0.7) -> dict:
        """Ouvinte "ao vivo": o histórico é só o que ele tocou nesta sessão, no mesmo pipeline avaliado."""
        t0 = time.perf_counter()
        listens = [(int(t), ts) for t, ts in listens if int(t) in self.tracks.index]
        if not listens:
            return self._cold_start(k)
        h = pd.DataFrame({"user_id": np.int16(self.LIVE_USER),
                          "ts": pd.to_datetime([ts for _, ts in listens], utc=True),
                          "track_id": np.array([t for t, _ in listens], dtype=np.int32)})
        return self._recommend(self.LIVE_USER, h, h.iloc[0:0], k, lam, t0, hist_limit=None)

    def _cold_start(self, k: int) -> dict:
        """Sem nenhuma escuta ainda: as mais tocadas no período recente, para o ouvinte começar."""
        order = np.argsort(-self.pop["plays_recent"].to_numpy())[:50 * k]
        _, first = np.unique(self.artist[order], return_index=True)  # uma faixa por artista
        top = order[np.sort(first)][:k]
        return {"user_id": self.LIVE_USER, "historico": [], "tempos": {}, "acertos_top": 0, "novas_no_teste": 0,
                "linhas": [{"titulo": "Comece por aqui",
                            "subtitulo": "Sem histórico ainda: as mais tocadas antes de 01/03/2009. "
                                         "Toque uma faixa (aqui ou na busca) para o perfil começar.",
                            "faixas": [self.track_info(t) for t in self.cat[top]]}]}

    def _recommend(self, user_id: int, h: pd.DataFrame, tg: pd.DataFrame, k: int, lam: float | None,
                   t0: float, hist_limit: int | None = 10) -> dict:
        """hist_limit: quantas faixas do histórico mostrar (None = todas, usado no ouvinte ao vivo)."""
        timings = {}
        if tg.empty:  # usuário sem escutas no teste: um alvo fictício só para montar a etapa
            tg = pd.DataFrame({"user_id": [user_id], "track_id": [int(self.cat[0])], "n_plays": [0], "is_new": [False]})
        st = make_stage("app", h, self.cat, tg, half_life_days=self.cfg["half_life_days"])
        timings["perfil_ms"] = _ms(t0)

        t0 = time.perf_counter()
        lists, feats = generate(st, self.scorers, k=config.K_CANDIDATES, feature_models=list(self.scorers))
        timings["candidatos_ms"] = _ms(t0)
        n_cand = len(feats)

        t0 = time.perf_counter()
        feats = add_features(feats, st, self.pop, self.artist)
        s = np.mean([r.predict(feats[self.features]) for r in self.rankers], axis=0)
        order = np.argsort(-s)[:50]
        items, scores = feats["item"].to_numpy()[order], s[order]
        if lam is not None and lam < 1:
            top = mmr(items[None, :], scores[None, :], self.V, k, lam=lam)[0]
        else:
            top = items[:k]
        timings["ranqueamento_ms"] = _ms(t0)

        heard = set(tg.loc[tg["is_new"], "track_id"].tolist()) if "is_new" in tg else set()
        tid = self.cat[top]
        rec = [self.track_info(t, ouviu_depois=int(t) in heard) for t in tid]

        rows = [{"titulo": "Recomendadas para você",
                 "subtitulo": f"Ranker LightGBM sobre {n_cand} candidatos dos 7 modelos"
                              + (f" + MMR (λ = {lam:.1f})".replace(".", ",") if lam is not None and lam < 1 else ""),
                 "faixas": rec}]

        # fileiras por busca vetorial a partir da faixa mais recente do usuário
        recent = h.sort_values("ts", ascending=False)["track_id"].drop_duplicates()
        seen = set(h["track_id"].tolist())
        recent_cat = [t for t in recent.head(50) if catalog_index(np.array([t]), self.cat)[0] >= 0]
        if recent_cat:
            seed = int(recent_cat[0])
            t0 = time.perf_counter()
            nb = self.similar_item2vec(seed, k=k, exclude=seen)
            timings["hnsw_ms"] = _ms(t0)
            rows.append({"titulo": f"Porque você ouviu {self.tracks.loc[seed, 'track']}",
                         "subtitulo": "Vizinhos no item2vec (comportamento), busca HNSW",
                         "faixas": [self.track_info(t, ouviu_depois=t in heard) for t in nb]})
        clap_seed = next((int(t) for t in recent.head(200) if int(t) in set(self.clap_ids.tolist())), None)
        if clap_seed is not None:
            nb = self.similar_clap(clap_seed, k=k, exclude=seen)
            rows.append({"titulo": f"Som parecido com {self.tracks.loc[clap_seed, 'track']}",
                         "subtitulo": "Vizinhos no CLAP (áudio da prévia)",
                         "faixas": [self.track_info(t, ouviu_depois=t in heard) for t in nb]})

        hist = [self.track_info(t) for t in (recent if hist_limit is None else recent.head(hist_limit))]
        acertos = sum(f["ouviu_depois"] for f in rec)
        return {"user_id": user_id, "linhas": rows, "historico": hist, "tempos": timings,
                "acertos_top": acertos, "novas_no_teste": len(heard)}

    def similar_item2vec(self, track_id: int, k: int = 10, exclude=()) -> list[int]:
        i = catalog_index(np.array([track_id]), self.cat)[0]
        if i < 0:
            return []
        _, I = self.hnsw.search(self.V[i:i + 1], k + 50)
        out = [int(self.cat[j]) for j in I[0] if j >= 0 and j != i and int(self.cat[j]) not in exclude]
        return out[:k]

    def similar_clap(self, track_id: int, k: int = 10, exclude=()) -> list[int]:
        pos = np.searchsorted(self.clap_ids, track_id)
        if pos >= len(self.clap_ids) or self.clap_ids[pos] != track_id:
            return []
        _, I = self.clap_index.search(self.clap_V[pos:pos + 1], k + 50)
        out = [int(self.clap_ids[j]) for j in I[0] if j != pos and int(self.clap_ids[j]) not in exclude]
        return out[:k]

    def similar(self, track_id: int, k: int = 10) -> dict:
        return {"faixa": self.track_info(track_id),
                "item2vec": [self.track_info(t) for t in self.similar_item2vec(track_id, k)],
                "clap": [self.track_info(t) for t in self.similar_clap(track_id, k)]}

    # --- busca por texto: três "bibliotecários" sobre o mesmo catálogo ----------------------------------

    def search(self, q: str, k: int = 10) -> dict:
        from recsys.embeddings.clap import encode_text

        out, tempos = {}, {}
        t0 = time.perf_counter()
        qv = self.search_cv.transform([q])
        s = np.asarray((qv @ self.search_bm25.T).todense()).ravel() if qv.nnz else np.zeros(len(self.search_ids))
        top = [i for i in np.argsort(-s)[:k] if s[i] > 0]
        out["lexical"] = [self.track_info(self.search_ids[i], score=round(float(s[i]), 3)) for i in top]
        tempos["lexical_ms"] = _ms(t0)

        t0 = time.perf_counter()
        v = self._minilm.encode([q], normalize_embeddings=True)[0]
        s = self.search_minilm @ v
        out["minilm"] = [self.track_info(self.search_ids[i], score=round(float(s[i]), 3)) for i in np.argsort(-s)[:k]]
        tempos["minilm_ms"] = _ms(t0)

        s_minilm = s
        if len(self.clap_ids):
            t0 = time.perf_counter()
            v = encode_text([q])[0]
            D, I = self.clap_index.search(v[None, :], k)
            out["clap"] = [self.track_info(self.clap_ids[i], score=round(float(d), 3)) for d, i in zip(D[0], I[0])]
            tempos["clap_ms"] = _ms(t0)

            # híbrido: fusão por posição (RRF, c = 60) das ordenações completas do MiniLM e do CLAP,
            # a mesma regra avaliada no notebook 03 (search_ids e clap_ids estão na mesma ordem)
            t0 = time.perf_counter()
            fused = np.zeros(len(self.search_ids))
            for sc in (s_minilm, self.clap_V @ v):
                pos = np.empty(len(sc))
                pos[np.argsort(-sc)] = np.arange(len(sc))
                fused += 1.0 / (60 + pos + 1)
            out["hibrido"] = [self.track_info(self.search_ids[i], score=round(float(fused[i]) * 100, 2))
                              for i in np.argsort(-fused)[:k]]
            tempos["hibrido_ms"] = round(tempos["minilm_ms"] + tempos["clap_ms"] + _ms(t0), 1)
        else:
            out["clap"], out["hibrido"] = [], []
        return {"q": q, "catalogo": int(len(self.search_ids)), "resultados": out, "tempos": tempos}

    def warmup(self):
        """Carrega os modelos de texto antes do primeiro pedido."""
        from sentence_transformers import SentenceTransformer

        self._minilm = SentenceTransformer(config.TEXT_MODEL, device="cpu")
        if len(self.clap_ids):
            from recsys.embeddings.clap import encode_text
            encode_text(["warmup"])
