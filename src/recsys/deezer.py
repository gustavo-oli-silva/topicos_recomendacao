"""Cliente da API pública do Deezer: busca faixa por artista + nome, capa e URL da prévia.

A API não exige chave, mas limita a ~50 pedidos a cada 5 s por IP; ``Deezer`` respeita esse limite.
As URLs de prévia são assinadas e expiram em algumas horas: guardamos o ``deezer_id`` e pedimos uma
URL nova (``track``) quando a aplicação precisa tocar a faixa.
"""
from __future__ import annotations

import threading
import time
from collections import deque

import httpx

API = "https://api.deezer.com"


class Deezer:
    def __init__(self, max_per_5s: int = 45, timeout: float = 15.0):
        self.client = httpx.Client(timeout=timeout, follow_redirects=True,
                                   headers={"User-Agent": "recsys-demo/0.1"})
        self.max_per_5s = max_per_5s
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def _wait(self) -> None:
        with self._lock:
            while True:
                now = time.monotonic()
                while self._calls and now - self._calls[0] > 5.0:
                    self._calls.popleft()
                if len(self._calls) < self.max_per_5s:
                    self._calls.append(now)
                    return
                time.sleep(5.0 - (now - self._calls[0]) + 0.01)

    def get(self, path: str, **params) -> dict:
        for tentativa in range(4):
            self._wait()
            try:
                r = self.client.get(f"{API}{path}", params=params)
                d = r.json()
            except (httpx.HTTPError, ValueError):
                time.sleep(1 + tentativa)
                continue
            if isinstance(d, dict) and d.get("error", {}).get("code") == 4:   # quota excedida
                time.sleep(5)
                continue
            return d
        return {}

    def search_track(self, artist: str, track: str) -> dict | None:
        """Melhor resultado para ``artist`` + ``track`` com prévia; ``None`` se não houver."""
        q = f'artist:"{_clean(artist)}" track:"{_clean(track)}"'
        data = self.get("/search", q=q, limit=5).get("data") or []
        if not data:   # busca livre como segunda tentativa (grafias diferentes)
            data = self.get("/search", q=f"{artist} {track}", limit=5).get("data") or []
        a = artist.strip().lower()
        # só aceita resultados com o mesmo título: a busca livre às vezes devolve outra música
        data = [d for d in data if d.get("preview") and title_matches(track, d.get("title", ""))]
        if not data:
            return None
        # prefere o mesmo artista (a busca livre pode trazer covers)
        data.sort(key=lambda d: d.get("artist", {}).get("name", "").strip().lower() != a)
        return _summary(data[0])

    def track(self, deezer_id: int) -> dict | None:
        """Dados atuais de uma faixa (URL de prévia nova)."""
        d = self.get(f"/track/{int(deezer_id)}")
        return _summary(d) if d.get("id") else None

    def album_genre(self, album_id: int) -> str | None:
        g = (self.get(f"/album/{int(album_id)}").get("genres") or {}).get("data") or []
        return g[0]["name"] if g else None

    def download(self, url: str) -> bytes:
        r = self.client.get(url)
        r.raise_for_status()
        return r.content


def _norm(s: str) -> str:
    import re
    import unicodedata

    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


def title_matches(ours: str, theirs: str, n: int = 8) -> bool:
    """Mesmo título, tolerando sufixos como "(Remastered)": o início de um contém o do outro."""
    a, b = _norm(ours), _norm(theirs)
    return bool(a and b) and (a[:n] in b or b[:n] in a)


def _clean(s: str) -> str:
    return s.replace('"', " ").strip()


def _summary(d: dict) -> dict:
    album = d.get("album") or {}
    return {
        "deezer_id": d.get("id"),
        "title": d.get("title"),
        "artist": (d.get("artist") or {}).get("name"),
        "album_id": album.get("id"),
        "album": album.get("title"),
        "cover": album.get("cover_medium"),
        "preview": d.get("preview"),
        "link": d.get("link"),
        "rank": d.get("rank"),
    }
