# Recomendação de faixas com Neural Search — Last.fm 1K

Projeto final de Sistemas de Recomendação (A2). Enunciado: [docs/A2_enunciado.pdf](docs/A2_enunciado.pdf).

**Pergunta base:** como escolher poucas faixas que o usuário vai ouvir, entre ~164 mil (de 1,5 milhão de faixas distintas), rápido o bastante para ele não esperar?

## Arquitetura

```
             OFFLINE (notebooks: treino e avaliação)                 ONLINE (aplicação)
 ┌──────────┐   ┌───────────────┐   ┌──────────────┐          ┌─────────────────────────┐
 │ dataset/ │──▶│ 01 dados +    │──▶│ data/        │          │ app/backend (FastAPI)   │
 │ Last.fm  │   │ split temporal│   │ processed/   │          │  /users  /recommend     │
 └──────────┘   └───────────────┘   └──────┬───────┘          │  /search (3 buscadores) │
                                           ▼                  │  /preview (Deezer)      │
           ┌──────────────────────────┬──────────────────┐    └───────────▲─────────────┘
           │ 02 modelos               │ 03 CLAP + Deezer │                │ lê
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
| `notebooks/` | pipeline offline, na ordem 01 → 02 → 04 → 03 | sim |
| `src/recsys/` | código reutilizável (dados, modelos, índice, métricas) | sim |
| `app/backend/` | API FastAPI que serve recomendações | sim |
| `app/frontend/` | página de demonstração (player) | sim |
| `reports/` | relatório, slides e figuras | sim |

## Notebooks

| # | Notebook | Item do relatório |
|---|---|---|
| 01 | `01_dados.ipynb` — limpeza, sessões, divisão temporal, catálogo, relevância | 2 |
| 02 | `02_modelos.ipynb` — baselines (popularidade, coocorrência, TF-IDF), item2vec, MiniLM | 3 |
| 03 | `03_clap.ipynb` — prévias do Deezer, embeddings de áudio com CLAP (`laion/larger_clap_music_and_speech`), busca por texto × BM25 × MiniLM e CLAP na recomendação | 3, 5 |
| 04 | `04_avaliacao.ipynb` — FAISS exato × ANN, candidatos, ranker + MMR, matriz de avaliação | 3, 4, 5, 6, 7 |

Ordem de execução: 01 → 02 → 04 → 03 (o 03 usa a popularidade do 02 e os parâmetros que o 04 salva em `artifacts/models/pipeline.json`). O 04 lê só o que os anteriores salvaram, então ajustar métricas não exige refazer modelos.

**Sobre o CLAP.** O checkpoint previsto, `laion/larger_clap_music`, está quebrado no Hugging Face: o codificador de texto devolve praticamente o mesmo vetor para qualquer descrição (cosseno ~0,999), nas versões 4 e 5 do `transformers`. Usamos `laion/larger_clap_music_and_speech` (mesmo grupo, mesmos dados de música + fala). A extração dos vetores (`scripts/clap_embeddings.py`, chamada pelo notebook 03) roda em CPU, ~1 s por faixa, para as 5.000 faixas mais ouvidas do catálogo; é retomável.

## Como rodar

Ambiente gerenciado com [uv](https://docs.astral.sh/uv/) (Python 3.12, fixado em `.python-version`; dependências em `pyproject.toml` e `uv.lock`).

```bash
uv sync                                         # cria .venv e instala tudo, inclusive o pacote recsys
uv run python scripts/baixar_dataset.py         # baixa o Last.fm 1K (~640 MB, HTTPS) para dataset/ e confere o SHA-256
uv run jupyter lab                              # rodar notebooks 01 → 02 → 04 → 03 (kernel: .venv)
uv run python scripts/clap_embeddings.py        # (opcional) só os vetores CLAP, fora do notebook
uv run uvicorn app.backend.main:app             # aplicação: abrir http://localhost:8000 (~1 min para carregar)
```

**O que está no repositório e o que não está.** O dataset (2,4 GB) e tudo que os notebooks geram (`data/processed/`, embeddings, índices e modelos em `artifacts/`, ~850 MB) ficam fora do git: são baixados pelo script ou recriados rodando os notebooks 01 → 04 (cerca de 40 min em CPU). Só as métricas em `artifacts/metrics/*.csv` são versionadas, porque o relatório as lê.

Para adicionar uma dependência: `uv add <pacote>` (ou `uv add --dev <pacote>` para ferramentas de notebook).

**Se o download do dataset falhar com `CERTIFICATE_VERIFY_FAILED`** (comum no Windows: o servidor do MTG não envia a cadeia completa), baixe com `curl -L -o lastfm-1k.tar.gz https://mtg.upf.edu/static/datasets/last.fm/lastfm-dataset-1K.tar.gz`, extraia os dois TSV em `dataset/` e rode o script de novo para conferir o SHA-256.

## Aplicação de demonstração

`app/backend` (FastAPI) carrega os artefatos dos notebooks e usa as mesmas funções de `src/recsys` que foram avaliadas; `app/frontend` é uma página estática servida pelo próprio backend.

- **Para você**: escolha um ouvinte do Last.fm 1K (estado em 01/03/2009). A fileira principal é o pipeline completo (7 geradores de candidatos → média dos rankers LightGBM → MMR com λ ajustável), com o tempo de cada etapa; faixas que o ouvinte de fato ouviu depois (teste) ficam marcadas. Fileiras extras: vizinhos no item2vec pelo índice HNSW e vizinhos de áudio no CLAP.
- **Busca por descrição**: a mesma consulta em três "bibliotecários" lado a lado — palavras-chave (BM25), significado do texto (MiniLM) e som (CLAP) — e num híbrido que funde MiniLM e CLAP numa lista só (RRF), sobre o mesmo catálogo.
- Clique numa faixa para ouvir a prévia de 30 s (Deezer); o botão ≈ mostra as faixas parecidas no item2vec e no CLAP.

## Regras contra vazamento

- Tudo que é aprendido (item2vec, popularidade, ranker) usa **só** dados anteriores ao corte de teste.
- O ranker é treinado com rótulos do período de **validação** e avaliado no de **teste**.
- Métricas são reportadas em dois cenários: todas as faixas e **só faixas novas** para o usuário.
