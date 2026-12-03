"""Caminhos e parâmetros compartilhados por notebooks e aplicação."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# dados
RAW_DIR = ROOT / "dataset"
LISTENS_TSV = RAW_DIR / "userid-timestamp-artid-artname-traid-traname.tsv"
PROFILE_TSV = RAW_DIR / "userid-profile.tsv"
PROCESSED_DIR = ROOT / "data" / "processed"

# artefatos gerados pelos notebooks e lidos pela aplicação
ARTIFACTS = ROOT / "artifacts"
EMBEDDINGS_DIR = ARTIFACTS / "embeddings"
INDICES_DIR = ARTIFACTS / "indices"
MODELS_DIR = ARTIFACTS / "models"
METRICS_DIR = ARTIFACTS / "metrics"
PREVIEWS_DIR = ARTIFACTS / "previews"

# divisão temporal global (confirmada no notebook 01: ~890 usuários com histórico antes e escutas depois)
TRAIN_END = "2009-01-01"   # treino:    < TRAIN_END
VALID_END = "2009-03-01"   # validação: [TRAIN_END, VALID_END)
DATA_END = "2009-07-01"    # teste:     [VALID_END, DATA_END); depois disso só há 2 registros com data errada

# pré-processamento
SESSION_GAP_MIN = 30       # minutos sem escuta que encerram uma sessão
MIN_USERS_PER_TRACK = 5    # remove faixas raras

# modelos
# larger_clap_music está quebrado no Hugging Face (mesmo vetor para qualquer texto); ver embeddings/clap.py
CLAP_MODEL = "laion/larger_clap_music_and_speech"
TEXT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
ITEM2VEC_DIM = 128
CLAP_TOP_TRACKS = 5_000    # faixas mais ouvidas do catálogo final com prévia do Deezer (CPU: ~1 s/faixa)

# avaliação
K_CANDIDATES = 200
K_LIST = 10
SEED = 42
