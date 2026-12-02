"""Baixa o Last.fm 1K (≈640 MB, HTTPS) e extrai os dois TSV em dataset/.

Rodar da raiz do projeto: uv run python scripts/baixar_dataset.py
"""
import hashlib
import shutil
import tarfile
import tempfile
import urllib.request
from pathlib import Path

URL = "https://mtg.upf.edu/static/datasets/last.fm/lastfm-dataset-1K.tar.gz"
ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "dataset"
FILES = {
    "userid-timestamp-artid-artname-traid-traname.tsv": "529b8f83aadabdead189de06d816e213557221b92cb43c46f25840e07ef3399a",
    "userid-profile.tsv": "b1a739ee14c1974d54a9073a1a37955bcfc9be31f29063ad8303de5c40d58fa3",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def main() -> None:
    DEST.mkdir(exist_ok=True)
    if all((DEST / n).exists() for n in FILES):
        print("dataset/ já tem os arquivos; nada a fazer.")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            tgz = Path(tmp) / "lastfm-1k.tar.gz"
            print(f"baixando {URL} ...")
            with urllib.request.urlopen(URL) as resp, open(tgz, "wb") as out:
                shutil.copyfileobj(resp, out, length=1 << 20)
            with tarfile.open(tgz) as tar:
                for membro in tar.getmembers():
                    nome = Path(membro.name).name
                    if nome in FILES and membro.isfile():
                        with tar.extractfile(membro) as src, open(DEST / nome, "wb") as dst:
                            shutil.copyfileobj(src, dst, length=1 << 20)
                        print(f"extraído: dataset/{nome}")
    for nome, esperado in FILES.items():
        obtido = sha256(DEST / nome)
        status = "ok" if obtido == esperado else f"DIFERENTE (esperado {esperado})"
        print(f"{nome}: sha256 {obtido} {status}")


if __name__ == "__main__":
    main()
