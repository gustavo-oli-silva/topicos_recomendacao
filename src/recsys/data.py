"""Leitura do Last.fm 1K, limpeza, IDs de faixa (artista + faixa), sessões, divisão temporal e relevância."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.csv as pacsv

from recsys import config

LISTEN_COLUMNS = ["user", "ts", "artist_mbid", "artist", "track_mbid", "track"]
PERIODS = ["train", "valid", "test"]


def load_listens(path=config.LISTENS_TSV) -> pd.DataFrame:
    """Lê o TSV bruto (sem cabeçalho, sem aspas) com textos como categóricos.

    Linhas malformadas são descartadas e contadas em ``df.attrs["bad_rows"]``.
    """
    bad = []

    def _skip(row):
        bad.append(row.number)
        return "skip"

    table = pacsv.read_csv(
        path,
        read_options=pacsv.ReadOptions(column_names=LISTEN_COLUMNS, block_size=64 << 20),
        parse_options=pacsv.ParseOptions(delimiter="\t", quote_char=False, invalid_row_handler=_skip),
        convert_options=pacsv.ConvertOptions(
            # só a data é tipada: textos ficam inferidos para que auto_dict_encode os codifique
            column_types={"ts": pa.timestamp("s", tz="UTC")},
            strings_can_be_null=True,
            auto_dict_encode=True,
            auto_dict_max_cardinality=10_000_000,
        ),
    )
    df = table.to_pandas()
    df.attrs["bad_rows"] = len(bad)
    return df


def _normalized_codes(cat: pd.Series) -> np.ndarray:
    """Códigos de uma coluna categórica após normalizar o texto (strip + minúsculas) só nas categorias."""
    norm = pd.Series(cat.cat.categories).astype(str).str.strip().str.lower()
    norm_codes, _ = pd.factorize(norm)
    return norm_codes[cat.cat.codes.to_numpy()]


def add_track_ids(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """Cria ``track_id`` (int32) a partir de artista + faixa normalizados.

    Usa o nome e não o MBID porque ~11% das escutas não têm MBID. Devolve (listens, tracks, users);
    ``tracks`` guarda a grafia mais frequente de artista e faixa (para exibição) e um MBID quando houver.
    """
    df = df.dropna(subset=["artist", "track"]).reset_index(drop=True)
    a = _normalized_codes(df["artist"]).astype(np.int64)
    t = _normalized_codes(df["track"]).astype(np.int64)
    track_id, _ = pd.factorize(a * (t.max() + 1) + t)
    df["track_id"] = track_id.astype(np.int32)

    raw = pd.DataFrame({
        "track_id": df["track_id"].to_numpy(),
        "a": df["artist"].cat.codes.to_numpy(),
        "t": df["track"].cat.codes.to_numpy(),
    })
    best = (
        raw.groupby(["track_id", "a", "t"]).size().rename("n").reset_index()
        .sort_values(["track_id", "n"], ascending=[True, False])
        .drop_duplicates("track_id")
        .set_index("track_id")
    )
    tracks = pd.DataFrame({
        "artist": df["artist"].cat.categories[best["a"].to_numpy()].astype(str),
        "track": df["track"].cat.categories[best["t"].to_numpy()].astype(str),
    }, index=best.index)
    mbid = df.loc[df["track_mbid"].notna(), ["track_id", "track_mbid"]].drop_duplicates("track_id")
    tracks["track_mbid"] = mbid.set_index("track_id")["track_mbid"].astype(str).reindex(tracks.index)
    tracks.index.name = "track_id"

    df["user_id"] = df["user"].cat.codes.astype(np.int16)
    users = pd.Series(df["user"].cat.categories.astype(str), name="user")
    users.index.name = "user_id"
    return df[["user_id", "ts", "track_id"]], tracks, users


def add_sessions(df: pd.DataFrame, gap_min: int = config.SESSION_GAP_MIN) -> pd.DataFrame:
    """Ordena por usuário e tempo e numera sessões: nova sessão após ``gap_min`` minutos sem escuta."""
    df = df.sort_values(["user_id", "ts"], kind="stable").reset_index(drop=True)
    new_user = df["user_id"].ne(df["user_id"].shift())
    gap = df["ts"].diff().gt(pd.Timedelta(minutes=gap_min))
    df["session_id"] = (new_user | gap).cumsum().astype(np.int32)
    return df


def split_period(ts: pd.Series, train_end=config.TRAIN_END, valid_end=config.VALID_END) -> pd.Series:
    """Rótulo do período de cada escuta: 'train', 'valid' ou 'test' (divisão temporal global)."""
    t1, t2 = pd.Timestamp(train_end, tz="UTC"), pd.Timestamp(valid_end, tz="UTC")
    codes = np.where(ts < t1, 0, np.where(ts < t2, 1, 2))
    return pd.Series(pd.Categorical.from_codes(codes, PERIODS), index=ts.index)


def catalog(history: pd.DataFrame, min_users: int = config.MIN_USERS_PER_TRACK) -> np.ndarray:
    """IDs das faixas ouvidas por pelo menos ``min_users`` usuários distintos em ``history``.

    O catálogo é calculado só com o histórico anterior ao período avaliado, para não vazar o futuro.
    """
    n_users = history.groupby("track_id")["user_id"].nunique()
    return np.sort(n_users.index[n_users >= min_users].to_numpy())


def relevance_targets(history: pd.DataFrame, future: pd.DataFrame, catalog_ids: np.ndarray,
                      min_history: int = 10) -> pd.DataFrame:
    """Faixas relevantes por usuário: as do catálogo que ele ouviu no período futuro.

    Inclui só usuários com pelo menos ``min_history`` escutas antes do período. Coluna ``is_new``
    marca faixas que o usuário nunca tinha ouvido antes (cenário principal de avaliação).
    """
    hist_count = history.groupby("user_id").size()
    eligible = hist_count.index[hist_count >= min_history]
    fut = future[future["user_id"].isin(eligible) & future["track_id"].isin(catalog_ids)]
    targets = fut.groupby(["user_id", "track_id"]).size().rename("n_plays").reset_index()
    seen = history[["user_id", "track_id"]].drop_duplicates()
    seen["seen"] = True
    targets = targets.merge(seen, on=["user_id", "track_id"], how="left")
    targets["is_new"] = targets.pop("seen").isna()
    return targets
