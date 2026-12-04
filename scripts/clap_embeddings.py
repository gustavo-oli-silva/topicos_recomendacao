"""Embeddings de áudio CLAP das faixas mais ouvidas do catálogo final, a partir das prévias do Deezer.

Para cada faixa (em ordem de escutas antes do teste): busca no Deezer por artista + nome, baixa a
prévia de 30 s, pega os 10 s centrais e calcula o vetor CLAP. O áudio não é guardado, só os vetores
e os metadados do Deezer (id, álbum, gênero), para a aplicação pedir URLs de prévia novas depois.

Retomável: o progresso fica em artifacts/embeddings/clap_parts/; rodar de novo continua de onde parou.

Rodar da raiz: uv run python scripts/clap_embeddings.py [N]   (padrão: config.CLAP_TOP_TRACKS)
Saídas: artifacts/embeddings/clap.npz (track_ids, vectors) e artifacts/models/deezer_tracks.parquet
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from recsys import config
from recsys.deezer import Deezer, title_matches
from recsys.embeddings import save_vectors
from recsys.embeddings.clap import center_window, decode_mp3, encode_audio

N = int(sys.argv[1]) if len(sys.argv) > 1 else config.CLAP_TOP_TRACKS
BATCH = 16
PARTS = config.EMBEDDINGS_DIR / "clap_parts"
PARTS.mkdir(parents=True, exist_ok=True)

tracks = pd.read_parquet(config.PROCESSED_DIR / "tracks.parquet")
pop = pd.read_parquet(config.MODELS_DIR / "popularity_final.parquet")
fila = pop.sort_values("plays", ascending=False).index.to_numpy()

feitos = set()
for f in PARTS.glob("part_*.parquet"):
    feitos.update(pd.read_parquet(f, columns=["track_id"])["track_id"])
dz = Deezer()


def baixar(tid: int) -> dict:
    t = tracks.loc[tid]
    r = {"track_id": int(tid), "ok": False}
    try:
        hit = dz.search_track(t["artist"], t["track"])
        if hit is None:
            return r
        clip = center_window(decode_mp3(dz.download(hit["preview"])))
        r.update({k: hit[k] for k in ("deezer_id", "album_id", "album", "cover", "link", "rank")})
        r["deezer_artist"], r["deezer_title"], r["clip"], r["ok"] = hit["artist"], hit["title"], clip, True
    except Exception as e:  # faixa sem prévia, MP3 corrompido etc.: só registra e segue
        r["erro"] = repr(e)[:200]
    return r


def n_validos() -> int:
    return sum(int(pd.read_parquet(f, columns=["ok"])["ok"].sum()) for f in PARTS.glob("part_*.parquet"))


pendentes = [t for t in fila if t not in feitos]
validos = n_validos()
print(f"já processadas: {len(feitos)} ({validos} com vetor); meta: {N} com vetor", flush=True)
t0 = time.time()
parte = len(list(PARTS.glob("part_*.parquet")))
with ThreadPoolExecutor(max_workers=6) as ex:
    pos = 0
    while validos < N and pos < len(pendentes):
        lote = pendentes[pos:pos + BATCH]
        pos += BATCH
        res = list(ex.map(baixar, lote))
        oks = [r for r in res if r["ok"]]
        if oks:
            V = encode_audio([r.pop("clip") for r in oks])
            for r, v in zip(oks, V):
                r["vector"] = v.tolist()
        pd.DataFrame(res).to_parquet(PARTS / f"part_{parte:05d}.parquet")
        parte += 1
        validos += len(oks)
        el = time.time() - t0
        print(f"{validos}/{N} com vetor | {pos} tentadas nesta execução | {el/60:.1f} min", flush=True)

df = pd.concat([pd.read_parquet(f) for f in sorted(PARTS.glob("part_*.parquet"))], ignore_index=True)
ok = df[df["ok"]].drop_duplicates("track_id")
# descarta casamentos com outra música (título diferente), inclusive os feitos antes do filtro em deezer.py
titulo = [title_matches(tracks.loc[t, "track"], d) for t, d in zip(ok["track_id"], ok["deezer_title"])]
print(f"descartadas {len(ok) - sum(titulo)} faixas cujo resultado no Deezer tem outro título")
ok = ok[titulo]
save_vectors("clap", ok["track_id"].to_numpy(), np.stack(ok["vector"].to_numpy()))
meta = ok.drop(columns=["vector", "ok"] + [c for c in ["erro"] if c in ok]).set_index("track_id")
meta.to_parquet(config.MODELS_DIR / "deezer_tracks.parquet")
print(f"salvo: {len(ok)} vetores; {len(df) - len(ok)} faixas sem prévia ({(len(df)-len(ok))/len(df):.1%})")
