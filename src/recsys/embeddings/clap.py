"""Embeddings de áudio e de texto com CLAP (prévias de 30 s do Deezer).

CLAP (Contrastive Language-Audio Pretraining) treina um codificador de áudio e um de texto para que
um áudio e a sua descrição fiquem próximos no mesmo espaço de 512 dimensões. Isso permite a busca
multimodal: o usuário descreve o que quer ouvir ("piano calmo", "rock pesado") e a consulta é
comparada diretamente com o *som* das faixas, sem depender de palavras em comum com o título.

Modelo: ``config.CLAP_MODEL``. O checkpoint ``laion/larger_clap_music`` publicado no Hugging Face
devolve praticamente o mesmo vetor para qualquer texto (cosseno ~0,999 entre descrições diferentes,
nas versões 4 e 5 do ``transformers``), por isso usamos ``laion/larger_clap_music_and_speech``,
treinado nos mesmos dados de música mais fala.
"""
from __future__ import annotations

import io
from functools import lru_cache

import numpy as np

from recsys import config

SR = 48_000          # taxa de amostragem esperada pelo CLAP
WINDOW_S = 10        # o CLAP sem "fusion" vê 10 s; usamos um trecho fixo para ser determinístico


@lru_cache(maxsize=2)
def load(model_name: str = config.CLAP_MODEL):
    """(modelo, processador) em modo de avaliação, carregados uma vez por processo."""
    from transformers import ClapModel, ClapProcessor

    model = ClapModel.from_pretrained(model_name).eval()
    proc = ClapProcessor.from_pretrained(model_name)
    return model, proc


def decode_mp3(data: bytes) -> np.ndarray:
    """MP3 (bytes) -> áudio mono a 48 kHz, float32.

    As prévias do Deezer começam com uma tag ID3v2 vazia que confunde o libsndfile; ela é pulada
    a partir do tamanho declarado no cabeçalho.
    """
    import librosa
    import soundfile as sf

    if data[:3] == b"ID3":
        size = (data[6] << 21) | (data[7] << 14) | (data[8] << 7) | data[9]
        data = data[10 + size:]
    y, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
    y = y.mean(axis=1)
    return librosa.resample(y, orig_sr=sr, target_sr=SR) if sr != SR else y


def center_window(y: np.ndarray, seconds: int = WINDOW_S) -> np.ndarray:
    """Trecho central de ``seconds`` segundos (completa com zeros se o áudio for mais curto)."""
    n = seconds * SR
    if len(y) <= n:
        return np.pad(y, (0, n - len(y)))
    start = (len(y) - n) // 2
    return y[start:start + n]


def _features(out):
    # transformers 5 devolve um objeto com ``pooler_output``; a 4, o tensor projetado direto
    return getattr(out, "pooler_output", out)


def encode_audio(clips: list[np.ndarray], model_name: str = config.CLAP_MODEL) -> np.ndarray:
    """Vetores (normalizados) de uma lista de trechos de áudio a 48 kHz."""
    import torch

    model, proc = load(model_name)
    with torch.inference_mode():
        inp = proc(audio=clips, sampling_rate=SR, return_tensors="pt")
        v = _features(model.get_audio_features(**inp))
        v = torch.nn.functional.normalize(v, dim=-1)
    return v.numpy().astype(np.float32)


def encode_text(texts: list[str], model_name: str = config.CLAP_MODEL) -> np.ndarray:
    """Vetores (normalizados) de descrições em linguagem natural, no mesmo espaço do áudio."""
    import torch

    model, proc = load(model_name)
    with torch.inference_mode():
        inp = proc(text=texts, return_tensors="pt", padding=True)
        v = _features(model.get_text_features(**inp))
        v = torch.nn.functional.normalize(v, dim=-1)
    return v.numpy().astype(np.float32)
