# Recomendação de faixas com Neural Search — Last.fm 1K

Projeto final de Sistemas de Recomendação (A2). Enunciado: [docs/A2_enunciado.pdf](docs/A2_enunciado.pdf).

**Pergunta base:** como escolher poucas faixas que o usuário vai ouvir, entre ~164 mil (de 1,5 milhão de faixas distintas), rápido o bastante para ele não esperar?

## Arquitetura

```
             OFFLINE (notebooks: treino e avaliação)                 ONLINE (aplicação)
 ┌──────────┐   ┌───────────────┐   ┌──────────────┐          ┌─────────────────────────┐
 │ dataset/ │──▶│ 01 dados +    │──▶│ data/        │          │ app/backend (FastAPI)   │
 │ Last.fm  │   │ split temporal│   │ processed/   │          │  /users  /recommend     │
 └──────────┘   └───────────────┘   └──────┬───────┘          │  /search (CLAP texto)   │
                                           ▼                  │  /preview (Deezer)      │
           ┌──────────────────────────┬──────────────────┐    └───────────▲─────────────┘
           │ 02 modelos (local)       │ 03 CLAP (Colab)  │                │ lê
           │ baselines/item2vec/MiniLM│ áudio do Deezer  │    ┌───────────┴─────────────┐
           └────────────┬─────────────┴────────┬─────────┘    │ artifacts/              │
                        ▼                      ▼              │  embeddings/ indices/   │
           ┌─────────────────────────────────────────────┐    │  models/ metrics/       │
           │ 04 avaliação: FAISS exato × HNSW × IVF,     │───▶└───────────▲─────────────┘
           │ candidatos, ranking (LightGBM + MMR),       │                │ consome
           │ matriz de métricas                          │                │
           └─────────────────────────────────────────────┘    ┌───────────┴─────────────┐
                                                              │ app/frontend (HTML/JS)  │
                                                              │ player de demonstração  │
                                                              └─────────────────────────┘
```

O código comum fica em `src/recsys/` e é importado **tanto pelos notebooks quanto pelo backend**, para que a aplicação use exatamente a mesma lógica que foi avaliada.

## Pastas

| Pasta | Conteúdo | Versionado? |
|---|---|---|
| `dataset/` | Last.fm 1K bruto (`userid-timestamp-...tsv`, `userid-profile.tsv`) | não |
| `data/processed/` | parquet limpo, splits treino/validação/teste, sessões | não |
| `artifacts/` | embeddings, índices FAISS, modelos, métricas, prévias de áudio | não |
| `notebooks/` | pipeline offline, na ordem 01 → 04 | sim |
| `src/recsys/` | código reutilizável (dados, modelos, índice, métricas) | sim |
| `app/backend/` | API FastAPI que serve recomendações | sim |
| `app/frontend/` | página de demonstração (player) | sim |
| `reports/` | relatório, slides e figuras | sim |

## Notebooks

| # | Notebook | Item do relatório |
|---|---|---|
| 01 | `01_dados.ipynb` — limpeza, sessões, divisão temporal, catálogo, relevância | 2 |
| 02 | `02_modelos.ipynb` — baselines (popularidade, coocorrência, TF-IDF), item2vec, MiniLM | 3 |
| 03 | `03_clap.ipynb` — prévias do Deezer e embeddings de áudio com `laion/larger_clap_music` (**Colab, GPU**) | 3 |
| 04 | `04_avaliacao.ipynb` — FAISS exato × ANN, candidatos, ranker + MMR, matriz de avaliação | 3, 4, 5, 6, 7 |

Cada fronteira tem um motivo: o 03 roda em outro ambiente (GPU) e o 04 lê só o que os anteriores salvaram, então ajustar métricas não exige refazer modelos.

## Como rodar

Ambiente gerenciado com [uv](https://docs.astral.sh/uv/) (Python 3.12, fixado em `.python-version`; dependências em `pyproject.toml` e `uv.lock`).

```bash
uv sync                                         # cria .venv e instala tudo, inclusive o pacote recsys
uv run python scripts/baixar_dataset.py         # baixa o Last.fm 1K (~640 MB, HTTPS) para dataset/ e confere o SHA-256
uv run jupyter lab                              # rodar notebooks 01 → 04 (kernel: .venv)
uv run uvicorn app.backend.main:app --reload    # depois, abrir http://localhost:8000
```

**O que está no repositório e o que não está.** O dataset (2,4 GB) e tudo que os notebooks geram (`data/processed/`, embeddings, índices e modelos em `artifacts/`, ~850 MB) ficam fora do git: são baixados pelo script ou recriados rodando os notebooks 01 → 04 (cerca de 40 min em CPU). Só as métricas em `artifacts/metrics/*.csv` são versionadas, porque o relatório as lê.

Para adicionar uma dependência: `uv add <pacote>` (ou `uv add --dev <pacote>` para ferramentas de notebook).

**No Colab (só o notebook 03, por causa da GPU):** subir a pasta do projeto para o Google Drive, montar o Drive, `%cd` para a pasta do projeto e `!pip install -e .`. Os caminhos vêm de `src/recsys/config.py`.

## Regras contra vazamento

- Tudo que é aprendido (item2vec, popularidade, ranker) usa **só** dados anteriores ao corte de teste.
- O ranker é treinado com rótulos do período de **validação** e avaliado no de **teste**.
- Métricas são reportadas em dois cenários: todas as faixas e **só faixas novas** para o usuário.
