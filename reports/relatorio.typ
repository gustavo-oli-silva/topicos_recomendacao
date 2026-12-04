// Relatório do projeto A2 — compilar a partir da raiz do projeto:
//   typst compile --root . reports/relatorio.typ
//   typst watch   --root . reports/relatorio.typ   (recompila a cada alteração)

#set document(title: "Recomendação de faixas com Neural Search — Last.fm 1K",
              author: ("Alêkson Castro de Souza", "Gustavo Oliveira da Silva"))
#set page(paper: "a4", margin: 2.5cm, numbering: "1")
#set text(lang: "pt", region: "br", size: 11pt)
#set par(justify: true)
#set heading(numbering: "1.")
#show link: underline

// Tabela a partir de um CSV gerado pelos notebooks (primeira linha = cabeçalho).
// Uso: #tabela-csv("/artifacts/metrics/resultados.csv", caption: [Resultados])
// Números com ponto decimal viram vírgula (padrão brasileiro).
#let tabela-csv(caminho, caption: none, tamanho: 10pt) = {
  let linhas = csv(caminho)
  let celula(c) = if c.match(regex("^-?\d+\.\d+$")) != none { c.replace(".", ",") } else { c }
  set par(justify: false)
  set text(hyphenate: false, size: tamanho)
  figure(
    table(
      columns: linhas.first().len(),
      stroke: none,
      align: (x, y) => if x == 0 { left } else { center },
      table.hline(),
      table.header(..linhas.first().map(c => strong(c))),
      table.hline(stroke: 0.5pt),
      ..linhas.slice(1).flatten().map(celula),
      table.hline(),
    ),
    caption: caption,
  )
}

#align(center)[
  #text(17pt, weight: "bold")[Recomendação de faixas com Neural Search] \
  #text(13pt)[Last.fm 1K] \
  #v(0.8em)
  #text(12pt)[Alêkson Castro de Souza #h(1.5em) Gustavo Oliveira da Silva] \
  #v(0.5em)
  Projeto final — Sistemas de Recomendação (A2) \
  Apresentação: 04/12/2026 \
  #v(0.3em)
  Código: #link("https://github.com/gustavo-oli-silva/topicos_recomendacao")[github.com/gustavo-oli-silva/topicos_recomendacao]
]

#v(1em)

= Caso de uso e pergunta base aplicada

*Caso de uso.* Um serviço de streaming de música precisa montar, para cada usuário, uma fileira "Recomendadas para você" com 10 faixas. A escolha parte do histórico de escuta do usuário e é feita sobre um catálogo de cerca de 164 mil faixas recomendáveis, entre as 1,5 milhão de faixas distintas do Last.fm 1K (seção 2), com resposta em poucos milissegundos para que a fileira carregue sem espera.

*Pergunta base aplicada.*

#quote(block: true)[
  Como escolher as 10 faixas que o usuário tem mais chance de ouvir, entre cerca de 164 mil, rápido o bastante para a fileira carregar sem espera?
]

*Papel da busca neural.* Faixas e usuários são representados como vetores (_embeddings_) aprendidos a partir de dois sinais complementares:

- *comportamento*: item2vec, treinado sobre as sessões de escuta, aproxima faixas ouvidas pelo mesmo público;
- *conteúdo*: CLAP (`laion/larger_clap_music_and_speech`), modelo que põe áudio e texto no mesmo espaço vetorial, aproxima faixas que soam parecidas e permite buscar por descrição em linguagem natural ("calm solo piano").

O caso tem, portanto, duas portas de entrada: a fileira personalizada, a partir do histórico, e a *busca por descrição*, em que o usuário diz o que quer ouvir. A segunda é o exemplo mais direto de busca neural: os títulos das faixas não contêm palavras como "calmo" ou "piano", então só um modelo que compara o significado da consulta com o som da faixa consegue atendê-la.

O sistema segue a arquitetura em duas etapas: a *geração de candidatos* junta as faixas mais bem pontuadas por vários modelos baratos (coocorrência em sessões, busca lexical e busca vetorial com FAISS nos _embeddings_), priorizando velocidade e cobertura; o *ranqueamento* ordena esses candidatos com sinais mais detalhados (pontuação de cada modelo, popularidade e afinidade com o artista) e, opcionalmente, diversifica a lista.

*Perguntas que guiam a avaliação.*

+ A busca neural recupera faixas que o usuário de fato ouviu depois melhor do que as alternativas simples (popularidade, coocorrência, TF-IDF, BM25)? E, na busca por descrição, encontra faixas mais relevantes que a busca por palavras-chave?
+ Quanto se perde de recall usando busca aproximada (HNSW, IVF) no lugar da busca exata, e quanto se ganha em latência?
+ Os resultados são confiáveis, ou podem estar inflados por repetição de faixas já ouvidas, vazamento temporal ou viés de popularidade?

= Dados, definição de relevância e divisão temporal

== Dados

Usamos o *Last.fm 1K* (Celma, 2010): o histórico completo de escuta de 992 usuários do Last.fm entre fevereiro de 2005 e junho de 2009. Cada linha registra usuário, data e hora, artista e faixa. O arquivo tem 19.150.868 escutas; descartamos 11 sem nome de faixa e 2 com datas inválidas (2010 e 2013), restando 19.150.855.

*Identificação da faixa.* 11,3% das escutas não têm o identificador MusicBrainz da faixa, por isso cada faixa é identificada pelo par `artista + nome`, normalizado (minúsculas, sem espaços nas pontas). Isso resulta em 1.500.632 faixas distintas.

*Sessões.* Agrupamos as escutas de cada usuário em sessões, encerradas após 30 minutos sem escuta: são 910.711 sessões, com mediana de 10 faixas. As sessões são a unidade de treino do item2vec (seção 3).

*Cauda longa.* A popularidade é muito concentrada: 1% das faixas responde por 31,4% das escutas (@fig-cauda). Isso torna o viés de popularidade uma ameaça central à validade (seção 7).

#figure(
  image("figures/cauda_longa.png", width: 62%),
  caption: [Escutas acumuladas pelas faixas mais ouvidas (treino + validação).],
) <fig-cauda>

== Divisão temporal

A divisão é *global por data*, como numa implantação real: o modelo só conhece o passado e é avaliado no que os usuários ouviram depois.

#figure(
  table(
    columns: 4,
    stroke: none,
    table.hline(),
    table.header([*Período*], [*Intervalo*], [*Escutas*], [*Usuários ativos*]),
    table.hline(stroke: 0.5pt),
    [Treino], [fev/2005 – dez/2008], [16.613.316], [944],
    [Validação], [jan – fev/2009], [1.151.069], [710],
    [Teste], [mar – jun/2009], [1.386.470], [912],
    table.hline(),
  ),
  caption: [Divisão temporal das escutas.],
)

#figure(
  image("figures/escutas_por_mes.png", width: 100%),
  caption: [Escutas por mês. As linhas tracejadas marcam os cortes de 01/01/2009 e 01/03/2009.],
)

O trabalho tem duas etapas, cada uma usando só dados anteriores ao período avaliado:
- *desenvolvimento*: modelos ajustados no treino e avaliados na validação; o ranker (seção 3) é treinado com os rótulos desta etapa;
- *final*: modelos reajustados em treino + validação e avaliados uma única vez no teste.

== Catálogo

Uma faixa só pode ser recomendada se foi ouvida por pelo menos 5 usuários distintos *antes* do período avaliado. O catálogo de desenvolvimento (calculado só com o treino) tem 154.662 faixas; o final (treino + validação), 164.194. Nenhuma informação do período avaliado decide quais faixas existem.

== Definição de relevância

Não há notas explícitas: a relevância vem do comportamento. Para cada usuário com pelo menos 10 escutas antes do período avaliado:
- *relevantes* são as faixas do catálogo que ele ouviu no período;
- *novas* são as relevantes que ele nunca tinha ouvido antes.

#tabela-csv("/artifacts/metrics/relevancia_resumo.csv", caption: [Relevância nos períodos de avaliação.])

Dois números orientam a avaliação. Primeiro, só cerca de 36% das faixas relevantes são novas para o usuário: as outras 64% são repetições, que um sistema acerta apenas devolvendo o histórico. Por isso, o cenário principal de avaliação considera *só faixas novas*, e o cenário com repetições é reportado à parte (pergunta 3). Segundo, cerca de 42% das escutas do teste são de faixas fora do catálogo (ouvidas por menos de 5 usuários antes), que nenhum modelo baseado em histórico consegue recomendar; esse teto é discutido na seção 7.

= Baselines e modelo neural (geração de candidatos e ranking)

== Representações das faixas

Cada modelo representa as faixas do catálogo de uma forma diferente. Os baselines seguem as abordagens tradicionais citadas em aula (popularidade, regras de coocorrência e busca lexical); os modelos neurais transformam cada faixa em um vetor denso.

#figure(
  table(
    columns: (auto, auto, 1fr),
    stroke: none,
    align: left,
    table.hline(),
    table.header([*Modelo*], [*Tipo*], [*Como representa a faixa*]),
    table.hline(stroke: 0.5pt),
    [Popularidade], [baseline], [Escutas totais, ouvintes distintos e escutas nos 90 dias antes do corte.],
    [Coocorrência], [baseline tradicional], [Faixas ouvidas a até 3 posições de distância na mesma sessão (peso 1/distância); 100 vizinhos por faixa.],
    [TF-IDF], [baseline lexical], [Palavras de `artista - faixa`, ponderadas pela raridade (vocabulário de ~24 mil termos).],
    [BM25], [baseline lexical], [Mesmas palavras, com saturação de termos repetidos e normalização pelo tamanho do texto.],
    [item2vec], [neural, treinado], [Vetor de 128 dimensões aprendido das sessões de escuta (Word2Vec skip-gram).],
    [MiniLM], [neural, pré-treinado], [Vetor de 384 dimensões do texto `artista - faixa` (`all-MiniLM-L6-v2`, sem ajuste fino).],
    [CLAP], [neural, pré-treinado, multimodal], [Vetor de 512 dimensões do áudio da prévia de 30 s do Deezer (`laion/larger_clap_music_and_speech`), no mesmo espaço de vetores de texto. Calculado para as 5.000 faixas mais ouvidas.],
    table.hline(),
  ),
  caption: [Representações das faixas usadas na geração de candidatos.],
)

*item2vec.* É o modelo neural treinado pelo grupo. Aplica o Word2Vec às escutas: cada sessão é uma "frase" e cada faixa uma "palavra", de modo que faixas ouvidas em sequência por muitos usuários ficam com vetores próximos. Repetições consecutivas da mesma faixa são removidas e sessões com uma só faixa são descartadas. Hiperparâmetros: skip-gram, 128 dimensões, janela 5, 10 amostras negativas, subamostragem de faixas frequentes $10^(-4)$, 10 épocas e expoente da distribuição de negativos `ns_exponent` $= -0.5$. Na etapa final, o treino usou 617.651 sessões (11,3 milhões de escutas) e levou 6,5 minutos em CPU.

*Ajuste do item2vec na validação.* O Word2Vec foi criado para texto, e seu padrão sorteia as amostras negativas proporcionalmente à frequência elevada a 0,75. Caselles-Dupré et al. (2018) mostraram que, em dados de recomendação de música, valores negativos desse expoente melhoram bastante a qualidade. Comparamos quatro configurações na etapa de desenvolvimento (treino → validação, 5 épocas), sem usar o teste:

#figure(
  table(
    columns: 4,
    stroke: none,
    align: (left, center, center, center),
    table.hline(),
    table.header([*Configuração*], [*`ns_exponent`*], [*NDCG\@10*], [*Recall\@200*]),
    table.hline(stroke: 0.5pt),
    [janela 5, subamostragem $10^(-4)$ (padrão)], [0,75], [0,030], [0,036],
    [*janela 5, subamostragem $10^(-4)$*], [*−0,5*], [*0,039*], [*0,039*],
    [janela 10, subamostragem $10^(-5)$], [−0,5], [0,034], [0,039],
    [janela 3, subamostragem $10^(-3)$], [0], [0,033], [0,035],
    table.hline(),
    [_Coocorrência (referência)_], [], [_0,079_], [_0,065_],
    table.hline(),
  ),
  caption: [Ajuste do item2vec na validação (geração de candidatos por vizinhos, faixas novas). Script: `scripts/ajuste_item2vec.py`.],
)

O expoente negativo melhorou o NDCG\@10 em cerca de 30%, e essa configuração foi adotada. Mesmo assim, a coocorrência direta teve o dobro do NDCG na validação, um primeiro indício para a pergunta 1 (seção 5).

*Baseline lexical: TF-IDF × BM25.* Os dois pontuam as faixas pelas palavras de `artista - faixa` em comum com o histórico do usuário, com a mesma tokenização. O BM25 é o padrão da busca por palavras-chave e tem dois parâmetros: `k1` (quanto um termo repetido continua somando) e `b` (quanto textos longos são penalizados). Ajustamos uma grade na validação e comparamos com o TF-IDF:

#tabela-csv("/artifacts/metrics/lexical_ajuste.csv", caption: [TF-IDF × BM25 na validação (geração de candidatos, faixas novas).], tamanho: 8pt)

O melhor BM25 ($k_1 = 1,2$, $b = 1$) superou o TF-IDF na validação (NDCG\@10 de 0,042 contra 0,037) e foi o baseline lexical escolhido. O melhor $b$ é o máximo, ou seja, normalização total pelo tamanho: penalizar títulos longos ("One More Time (Romanthony's Unplugged)") favorece a versão original da faixa. Sem normalização ($b = 0$), o BM25 fica bem abaixo do TF-IDF. No teste, a vantagem do BM25 se repete (seção 5), mas não é estatisticamente significativa.

*Treino sem vazamento.* Popularidade, coocorrência, TF-IDF, BM25 e item2vec são ajustados duas vezes, cada vez só com o histórico anterior ao período avaliado: com o treino (etapa de desenvolvimento) e com treino + validação (etapa final). O MiniLM não usa escutas, apenas o nome da faixa, por isso é calculado uma única vez.

== CLAP: busca multimodal pelo som

O CLAP (_Contrastive Language-Audio Pretraining_) tem dois codificadores, um de áudio e um de texto, treinados com pares (áudio, descrição) para que um som e a sua descrição fiquem próximos no mesmo espaço de 512 dimensões. É a ideia de _multimodalidade_ vista em aula: a consulta é texto, o item é áudio, e os dois são comparados diretamente.

*Prévias de áudio.* O Last.fm 1K não tem áudio. Para as faixas do catálogo final em ordem de escutas (antes do teste), buscamos cada uma na API pública do Deezer por artista + nome, baixamos a prévia de 30 s e calculamos o vetor dos *10 s centrais* (o CLAP vê janelas de 10 s; um trecho fixo torna o vetor determinístico). Só os vetores e o identificador do Deezer são guardados. Descartamos 113 casamentos em que o Deezer devolveu outra música (título diferente) e ficamos com *4.894 faixas* (97,4% das tentadas), que somam 27% das escutas antes do teste e 14% das do teste. Em CPU, sem GPU, a extração levou cerca de 1 s por faixa (`scripts/clap_embeddings.py`, notebook 03).

*Escolha do checkpoint.* O modelo previsto, `laion/larger_clap_music`, está quebrado na versão publicada no Hugging Face: o codificador de texto devolve praticamente o mesmo vetor para qualquer descrição, o que torna a busca por texto impossível. Adotamos o `laion/larger_clap_music_and_speech`, do mesmo grupo e treinado com os mesmos dados de música mais fala.

#tabela-csv("/artifacts/metrics/clap_checkpoint.csv", caption: [Cosseno entre 5 descrições diferentes ("calm solo piano", "heavy metal with distorted guitars"...) no codificador de texto de cada checkpoint. Valores perto de 1 significam que o modelo não distingue as descrições.], tamanho: 9pt)

O CLAP entra no sistema de duas formas: na *busca por descrição* (consulta em texto → faixas pelo som) e, como teste, na *geração de candidatos* (vizinhos de áudio das faixas do histórico). As duas são avaliadas na seção 5.

== Exemplo qualitativo

A @tab-vizinhos mostra as faixas mais próximas de "Radiohead - Karma Police" em cada modelo. As diferenças antecipam o comportamento esperado na avaliação:
- o *TF-IDF* encontra faixas com o mesmo nome: covers de outros artistas, que raramente são o que o ouvinte quer;
- o *MiniLM* agrupa quase só pelo artista, porque o texto disponível é curto e o nome do artista domina o significado;
- a *coocorrência* e o *item2vec* capturam o que se ouve junto. Os cinco vizinhos no item2vec são do mesmo álbum (_OK Computer_), embora o modelo não tenha nenhuma informação de álbum. O mesmo aparece em outros exemplos: os vizinhos de "Johnny Cash - Hurt" são outras regravações da mesma fase do artista ("Personal Jesus", "The Mercy Seat", "One").

#figure(
  {
    set par(justify: false)
    set text(size: 9.5pt)
    table(
      columns: (auto, 1fr),
      stroke: none,
      align: left,
      table.hline(),
      table.header([*Modelo*], [*5 vizinhos mais próximos*]),
      table.hline(stroke: 0.5pt),
      [Coocorrência], [Radiohead - Let Down · Radiohead - Fitter Happier · Radiohead - Electioneering · Radiohead - Exit Music (For A Film) · Ed Harcourt - Braille],
      [TF-IDF], [Diffuser - Karma · John Vanderslice - Karma Police · The Dresden Dolls - Karma Police · The String Quartet - Karma Police · Easy Star All-Stars - Karma Police],
      [item2vec], [Radiohead - Lucky · Radiohead - Airbag · Radiohead - Paranoid Android · Radiohead - No Surprises · Radiohead - Exit Music (For A Film)],
      [MiniLM], [Radiohead - You · Radiohead - I Might Be Wrong · John Vanderslice - Karma Police · Radiohead - The Gloaming · Radiohead - I Might Be Wrong (Edit)],
      table.hline(),
    )
  },
  caption: [Vizinhos de "Radiohead - Karma Police" no catálogo final. Lista completa em `artifacts/metrics/vizinhos_exemplo.csv`.],
) <tab-vizinhos>

No CLAP, os vizinhos de "Karma Police" são faixas de outros artistas com som parecido (Incubus - Talk Shows On Mute, The Shins - Spilt Needles, U2 - Stuck In A Moment You Can't Get Out Of), e os de "Daft Punk - One More Time" são _house_ e _disco_ de outros artistas (Jamiroquai, Eric Prydz, Cut Copy). É o único modelo que encontra semelhança sem que as faixas tenham sido ouvidas juntas ou tenham palavras em comum.

== Geração de candidatos e ranqueamento

*Perfil do usuário.* Cada usuário é representado pelas faixas que ouviu antes do período avaliado, com peso que cai pela metade a cada 7 dias (meia-vida). As faixas que ele já ouviu são excluídas dos candidatos, porque o objetivo é recomendar faixas novas.

*Geração de candidatos (etapa 1).* Cada modelo devolve as 200 faixas mais bem pontuadas para o usuário:
- *popularidade*: as mais ouvidas nos 90 dias antes do corte;
- *coocorrência*: soma, sobre o histórico ponderado, dos vizinhos de sessão de cada faixa;
- *TF-IDF*: cosseno entre o perfil textual do usuário e cada faixa;
- *BM25*: a consulta são as palavras das faixas do histórico (pesadas pela recência), e cada faixa recebe a soma dos pesos BM25 dessas palavras;
- *item2vec e MiniLM, por vizinhos*: para cada faixa do histórico, o FAISS busca as 100 faixas de vetor mais próximo; a pontuação de uma faixa candidata é a soma das similaridades (elevadas ao cubo) com o histórico, ponderada pela recência;
- *item2vec, por vetor médio*: o usuário vira a média ponderada dos vetores das faixas que ouviu, e o FAISS busca as faixas mais próximas desse vetor (a arquitetura clássica de "duas torres").

A *união* dos candidatos de todos os modelos (cerca de 994 faixas por usuário) segue para o ranqueamento.

*Ranqueamento (etapa 2).* Três formas de ordenar e escolher as 10 faixas finais:
- *Híbrido RRF*: fusão das listas de coocorrência, item2vec e MiniLM pela posição de cada faixa (_Reciprocal Rank Fusion_), sem treino;
- *Ranker LightGBM*: um modelo _LambdaRank_ que aprende a ordenar a união dos candidatos a partir de 21 sinais: a pontuação e a posição da faixa em cada um dos 7 modelos, a popularidade (escutas, ouvintes, escutas recentes), a afinidade do usuário com o artista da faixa (fração das escutas, totais e recentes) e o tamanho do histórico. É treinado na etapa de desenvolvimento, com os rótulos da validação, e aplicado uma única vez ao teste. Com só 669 usuários na validação, um único ranker com parada antecipada se mostrou instável: numa primeira versão, parou com apenas 8 árvores. Por isso usamos a *média de 5 rankers*, cada um reservando uma quinta parte diferente dos usuários para a parada antecipada; os modelos pararam entre 42 e 86 árvores;
- *Ranker + MMR*: o top-50 do ranker é reordenado por _Maximal Marginal Relevance_ ($lambda = 0,7$), que penaliza faixas parecidas (cosseno no item2vec) com as já escolhidas, para diversificar a lista.

*Escolhas feitas na validação.* A meia-vida (7 ou 30 dias) e o expoente do peso dos vizinhos (1 ou 3) foram escolhidos pela média de NDCG\@10 na validação. Para transparência: uma exploração inicial comparou as meias-vidas olhando usuários do teste; a escolha foi refeita só na validação, que indicou o mesmo valor (7 dias).

#tabela-csv("/artifacts/metrics/escolhas_validacao.csv", caption: [NDCG\@10 na validação para cada combinação de meia-vida (dias) e expoente.], tamanho: 9pt)

= Busca exata contra ANN: ANN Recall e latência

Comparamos a busca exata (FAISS Flat) com três índices aproximados sobre os vetores do item2vec (164.194 faixas × 128 dimensões): HNSW (grafo em camadas), IVF (agrupamento em 1.024 partições) e IVF-PQ (partições com vetores comprimidos em 16 bytes). As consultas foram feitas uma a uma, em 1 thread, como num pedido online: 2.000 faixas sorteadas (faixa → faixas, a busca usada para montar os vizinhos) e os 797 usuários do teste (vetor médio → faixas).

#tabela-csv("/artifacts/metrics/ann.csv", caption: [Busca exata × ANN. ANN Recall compara com a busca exata (consultas de faixa, exceto a coluna "usuário"). Latência por consulta de faixa. Os tempos variam alguns por cento entre execuções.], tamanho: 7.5pt)

#figure(
  image("figures/ann_recall_latencia.png", width: 80%),
  caption: [ANN Recall\@100 × latência média por consulta (escala log).],
)

*Quanto se ganha.* A busca exata leva cerca de 5,5 ms por consulta. O HNSW com `efSearch=64` responde em 0,15 ms (cerca de 37 vezes mais rápido) mantendo 94,9% dos 100 vizinhos exatos; com `efSearch=128`, recupera 98,7% em 0,24 ms (23 vezes mais rápido). O IVF com `nprobe=16` chega a 96,1% em 0,19 ms e é o mais rápido de construir (4 s contra 53 s do HNSW), mas perde qualidade nas consultas de usuário (85,2%): o vetor médio de um usuário fica entre agrupamentos e o IVF examina só os mais próximos.

*Quanto se perde.* O HNSW usa mais memória que a busca exata (129 MB contra 84 MB). O IVF-PQ comprime o índice para 4,6 MB (18 vezes menor), mas a compressão limita o ANN Recall\@100 a cerca de 67%, qualquer que seja o `nprobe`.

*Efeito na recomendação.* O ANN Recall mede só a fidelidade à busca exata, não a relevância. Para medir o custo real, refizemos os vizinhos do item2vec com cada índice e avaliamos a recomendação no teste.

#tabela-csv("/artifacts/metrics/ann_efeito.csv", caption: [Recomendação do item2vec (vizinhos) no teste, com vizinhos calculados por cada índice.], tamanho: 9pt)

Com o HNSW (`efSearch=64`), os vizinhos das 164 mil faixas são calculados em 18 s, contra 63 s na busca exata, sem perda de relevância (NDCG\@10 de 0,0269 contra 0,0267). Mesmo índices que recuperam só metade dos vizinhos exatos (IVF com `nprobe=1`) não pioram o resultado: as diferenças estão dentro do ruído, porque os vizinhos trocados são quase tão parecidos quanto os originais. Só a compressão do IVF-PQ reduz a relevância (−14%). Como resumido em aula: embeddings ruins com índice fiel dão resultados ruins, fielmente; aqui o limite da qualidade está nos embeddings, não no índice. Adotamos o HNSW com `efSearch=64` na aplicação.

= Resultados pela matriz de avaliação

Todos os resultados são do teste (797 usuários, março a junho de 2009), no cenário de faixas novas, com o ranqueamento sobre o catálogo inteiro (sem amostragem de negativos).

== Recuperação (geração de candidatos)

#tabela-csv("/artifacts/metrics/recuperacao.csv", caption: [Recuperação das faixas novas relevantes entre os candidatos de cada modelo.], tamanho: 9pt)

A coocorrência é o melhor modelo isolado: seus 200 candidatos contêm 5,7% das faixas novas que o usuário ouviu, e ao menos uma delas para 70% dos usuários. Entre os neurais, o MiniLM (3,9%) e o item2vec por vizinhos (3,3%) ficam abaixo, e o item2vec por vetor médio é o pior (1,3%): resumir gostos variados num único vetor perde informação. Os dois baselines lexicais ficam empatados (3,0%). A *união* dos candidatos recupera 12,7%, mais que o dobro da coocorrência sozinha. Os modelos recuperam faixas diferentes, o que dá espaço para o ranqueamento combiná-los.

== Ranqueamento

#tabela-csv("/artifacts/metrics/ranking.csv", caption: [Qualidade do top-10 no teste.], tamanho: 9pt)

Os dois rankers LightGBM são os melhores: NDCG\@10 de 0,0797 sem sinais neurais e 0,0788 com eles, cerca de 11% acima da coocorrência (0,0713). Entre eles, o completo tem Recall\@10 e MAP\@10 um pouco maiores, e o sem sinais neurais, NDCG\@10 e MRR\@10 um pouco maiores. A fusão por posição (RRF) fica abaixo da coocorrência: misturar listas sem aprender pesos dilui o modelo mais forte. Os modelos neurais, sozinhos, ficam abaixo da coocorrência, e o BM25 fica 11% acima do TF-IDF.

#tabela-csv("/artifacts/metrics/significancia.csv", caption: [Diferenças de NDCG\@10 por usuário, com intervalo de confiança de 95% (bootstrap) e teste de Wilcoxon.], tamanho: 8pt)

O teste pareado separa o ganho real do que pode ser ruído:
- o ranker sem sinais neurais supera a coocorrência em 11,8% ($p = 0,011$ no teste de Wilcoxon; o intervalo de 95% do _bootstrap_, de −0,0003 a 0,017, fica no limite);
- o ranker completo supera a coocorrência em 10,6%, mas sem significância a 5% ($p = 0,054$);
- entre os dois rankers *não há diferença* (−1%, $p = 0,30$): retirar os sinais neurais do ranqueamento não muda o resultado;
- o BM25 supera o TF-IDF em 11%, sem significância ($p = 0,16$);
- a coocorrência é muito superior ao item2vec isolado ($p < 0,001$).

Conclusão: o ganho sobre o melhor baseline vem de *aprender a combinar* sinais (coocorrência, afinidade com o artista, popularidade e texto), não dos sinais neurais. Uma versão anterior do ranker, treinada sem o conjunto de 5 modelos, sugeria +5% dos sinais neurais; com o ranker estável, esse efeito desapareceu, o que mostra como diferenças pequenas podem ser só ruído (seção 7).

== Qualidade da lista

#tabela-csv("/artifacts/metrics/qualidade_lista.csv", caption: [Qualidade do top-10: cobertura do catálogo, fração de artistas distintos, novidade ($-log_2$ da fração das escutas) e percentil médio de popularidade (0 = mais popular).], tamanho: 8pt)

A coocorrência e os rankers recomendam faixas muito populares (percentil médio entre 5% e 6%), enquanto as faixas novas que os usuários de fato ouviram estão, em média, no percentil 28%. Há um *viés de popularidade*: o sistema acerta mais apostando no que é popular. O item2vec vai na direção oposta: listas menos populares (percentil 65%), mais novas e com mais artistas distintos.

#tabela-csv("/artifacts/metrics/mmr_tradeoff.csv", caption: [Troca entre relevância e diversidade no MMR ($lambda = 1$: só relevância).], tamanho: 9pt)

O MMR com $lambda = 0,7$ aumenta a fração de artistas distintos de 46% para 58% (+26%) ao custo de 4% de NDCG\@10. Com $lambda = 0,5$, a diversidade chega a 72% com perda de 5%. A escolha é de produto: para uma fileira de descoberta, a troca compensa.

== Busca por descrição: CLAP × alternativas simples

Na busca, a pergunta 1 é direta: dada uma descrição em linguagem natural, qual método traz faixas mais relevantes? Os três "bibliotecários" recebem a mesma consulta e procuram no mesmo catálogo (as 4.894 faixas com vetor CLAP):
- *BM25* sobre as palavras de `artista - faixa` (busca por palavras-chave, com os parâmetros escolhidos na validação);
- *MiniLM* sobre o texto `artista - faixa` (embedding do significado do nome);
- *CLAP* sobre o áudio; e um *híbrido* que funde MiniLM e CLAP por posição (RRF).

Sem julgamentos humanos, usamos um rótulo externo que nenhum modelo viu: o *gênero do álbum no Deezer* (99% das faixas têm um). Cada consulta é o nome de um gênero em inglês ("rock music", "metal music"...) e as faixas relevantes são as desse gênero; usamos os 8 gêneros com pelo menos 30 faixas.

#tabela-csv("/artifacts/metrics/busca_texto.csv", caption: [Busca por descrição: média das 8 consultas de gênero. Latência mediana por consulta em CPU, incluindo codificar o texto. O MAP do BM25 é quase zero porque ele só devolve as poucas faixas com alguma palavra em comum com a consulta.], tamanho: 9pt)

O CLAP é muito superior: P\@10 de 0,44 contra 0,16 do MiniLM e 0,11 do BM25, este praticamente igual a uma lista aleatória (0,10, a fração média de faixas de cada gênero). O motivo é simples: títulos de faixas quase nunca contêm o gênero ou o clima da música. Na consulta "heavy metal guitar riffs", por exemplo, o BM25 só acha "metal" em "Heavy Metal Drummer" (Wilco); o MiniLM acerta quando reconhece o artista pelo nome (Black Sabbath, Metallica), mas não sabe como soa uma faixa; o CLAP compara a consulta com o som. A fusão com o MiniLM *piora* o CLAP no topo (0,36): misturar uma lista boa com uma fraca dilui a melhor, como já tinha acontecido com o RRF na recomendação.

#tabela-csv("/artifacts/metrics/busca_por_genero.csv", caption: [P\@10 por gênero (consulta "_gênero_ music").], tamanho: 9pt)

O ganho aparece em 7 dos 8 gêneros. A @tab-busca-exemplo mostra o mesmo efeito numa consulta que não é um gênero: o BM25 e o MiniLM se prendem à palavra "calm" e trazem "Calm Like A Bomb" (Rage Against The Machine); o CLAP traz faixas que de fato são calmas e de piano.

#figure(
  {
    set par(justify: false)
    set text(size: 9pt)
    table(
      columns: (auto, 1fr),
      stroke: none,
      align: left,
      table.hline(),
      table.header([*Método*], [*3 primeiras faixas para "calm solo piano"*]),
      table.hline(stroke: 0.5pt),
      [BM25], [Architecture In Helsinki - City Calm Down · Rage Against The Machine - Calm Like A Bomb · Yann Tiersen - La Valse D'Amélie (Piano Version)],
      [MiniLM], [Rage Against The Machine - Calm Like A Bomb · Múm - We Have A Map Of The Piano · Yann Tiersen - La Valse D'Amélie (Version Piano)],
      [CLAP], [Nine Inch Nails - The Frail · Yanni - Felitsa · Akira Yamaoka - Theme Of Laura (Reprise)],
      table.hline(),
    )
  },
  caption: [Exemplo de busca por descrição. Mais exemplos em `artifacts/metrics/busca_exemplos.csv`.],
) <tab-busca-exemplo>

*Custo.* A busca no índice é desprezível (5 mil vetores); o custo está em codificar a consulta: 29 ms no CLAP e 7 ms no MiniLM, em CPU. Para o catálogo inteiro de 164 mil faixas, a busca vetorial usaria o mesmo HNSW da seção 4.

== CLAP na recomendação

O som ajuda a recomendar? Repetimos a geração de candidatos por vizinhos (mesma regra da seção 3) restrita às 4.894 faixas com vetor CLAP, no teste, com faixas novas (656 usuários).

#tabela-csv("/artifacts/metrics/clap_recomendacao.csv", caption: [Geração de candidatos no catálogo das faixas com vetor CLAP (teste, faixas novas). A última linha soma os vizinhos de coocorrência e de áudio (pesos normalizados por faixa).], tamanho: 8pt)

Sozinho, o CLAP recomenda mal: NDCG\@10 de 0,021, no nível da popularidade e bem abaixo da coocorrência (0,074) e do item2vec (0,057). Somá-lo à coocorrência também piora (0,040). Em compensação, suas listas são as mais diversas (83% de artistas distintos, contra 49% da coocorrência) e pouco populares. A conclusão é que "soar parecido" não prevê o que alguém vai ouvir em seguida: o comportamento (sessões, artista) prevê muito melhor. O CLAP é útil onde o comportamento não ajuda: na busca por descrição e em faixas sem histórico de escuta.

= Benefícios: o que explica o ganho

*Os sinais se complementam por popularidade da faixa.* A tabela abaixo mostra quanto das faixas relevantes de cada grupo de popularidade os candidatos recuperam.

#tabela-csv("/artifacts/metrics/beneficio_popularidade.csv", caption: [Recall\@200 por popularidade da faixa relevante (cabeça = 1% mais ouvidas; cauda = 90% menos ouvidas). A última linha mostra quanto das faixas relevantes está em cada grupo.], tamanho: 9pt)

A coocorrência domina a cabeça (18% das faixas populares relevantes recuperadas), mas recupera só 1,5% da cauda. O item2vec faz o contrário: quase nada da cabeça e 2,8% da cauda, quase o dobro da coocorrência. Como 65% das faixas novas que os usuários ouvem estão na cauda, os candidatos do item2vec trazem faixas que nenhum baseline traria: a união dos candidatos recupera mais que o dobro da coocorrência sozinha (seção 5). Esse é o principal benefício da busca neural neste caso: ampliar a *geração de candidatos* para a cauda. No ranqueamento final, porém, o ranker escolhe sobretudo faixas populares, e os sinais neurais não mudam o top-10.

*Por perfil de usuário.* Os dois rankers superam a coocorrência nos três terços de usuários, com o maior ganho entre os de histórico longo (0,072 contra 0,057), em que a coocorrência sozinha mais perde. Entre os rankers com e sem sinais neurais não há padrão consistente: o completo é melhor no histórico curto e pior no médio e no longo.

#tabela-csv("/artifacts/metrics/beneficio_usuarios.csv", caption: [NDCG\@10 por terço de usuários, pelo tamanho do histórico.], tamanho: 9pt)

*O que o ranker usa.* As features mais importantes são a pontuação da coocorrência (16% do ganho), a afinidade recente do usuário com o artista da faixa (12%) e a popularidade (10%). Os sinais neurais somam 17% do ganho, mas retirá-los não piora o resultado: o modelo os usa, mas a informação que trazem para o top-10 já está nos outros sinais.

#figure(
  image("figures/importancia_features.png", width: 62%),
  caption: [Importância das features do ranker (ganho no LightGBM).],
)

*Na busca, o ganho vem da modalidade.* O CLAP supera as alternativas porque é o único que olha para o *som*: a informação que a consulta pede (gênero, clima, instrumentos) não está no texto disponível sobre a faixa. Este é o benefício mais claro da busca neural no projeto, e só aparece quando a pergunta do usuário é sobre significado e não sobre nomes.

*Por que os modelos neurais sozinhos perdem.* Neste caso, as faixas novas que alguém ouve costumam vir do mesmo artista e álbum que está ouvindo (a afinidade com o artista é o sinal mais forte), e a coocorrência em sessão captura isso diretamente. O item2vec suaviza essas relações para generalizar, o que ajuda na cauda e atrapalha na cabeça. O MiniLM só tem o nome da faixa, que na prática codifica o artista.

= Ameaças à validade e proposta de teste A/B

== Resultados inflados

#tabela-csv("/artifacts/metrics/ameacas.csv", caption: [Como repetições e vazamento inflam os resultados.], tamanho: 9pt)

- *Repetições.* Se faixas já ouvidas pudessem ser recomendadas e contassem como acerto, devolver o que o usuário mais ouviu recentemente daria NDCG\@10 de 0,47, quase seis vezes o melhor resultado com faixas novas, sem recomendar nada novo. A coocorrência também pareceria quatro vezes melhor (0,31). Por isso o cenário principal exclui as faixas já ouvidas.
- *Vazamento temporal.* Uma popularidade calculada com as escutas do próprio período de teste (informação do futuro) dobra o NDCG\@10 da popularidade (0,041 contra 0,018). A divisão temporal global, o catálogo calculado só com o passado e o ajuste de hiperparâmetros só na validação evitam esse problema.
- *Métrica mal escolhida.* Cada usuário tem em média 78 faixas novas relevantes, então o Recall\@10 é baixo por construção (no máximo 10/78); o NDCG\@10 e a Precision\@10 são mais informativos. Avaliamos sobre o catálogo inteiro: amostrar poucos negativos por usuário, prática comum, inflaria as métricas.
- *Viés de popularidade.* O ranker aprende que faixas populares são acertos frequentes e recomenda faixas no percentil 5% de popularidade, contra 28% das faixas que os usuários de fato ouvem. Isso concentra a exposição e reduz a cobertura do catálogo (1,8%).
- *Instabilidade do ranker.* Com 669 usuários para treinar, o ranker é sensível a detalhes: acrescentar uma única feature (BM25) fez a primeira versão parar com 8 árvores e mudou as conclusões sobre os sinais neurais. A média de 5 rankers reduziu essa variância, mas diferenças de poucos por cento entre rankers devem ser lidas com cautela, como mostra o teste de significância.

- *Variação entre execuções.* O item2vec é treinado com várias _threads_, o que não é determinístico. Reexecutando os notebooks 02 e 04, os números mudam na terceira casa (ranker completo: NDCG\@10 de 0,0788 para 0,0803) e o valor-p de "ranker completo − coocorrência" passa de 0,054 para 0,003; as conclusões (os dois rankers empatam e superam a coocorrência) se mantêm. As tabelas deste relatório são da primeira execução.
- *Avaliação da busca.* A relevância da busca por descrição é o gênero do *álbum* no Deezer, um rótulo ruidoso (um álbum de rock pode ter faixas eletrônicas) e grosso. São só 8 consultas, uma por gênero, o que não permite teste de significância; a vantagem do CLAP é grande e consistente (7 de 8 gêneros), mas o valor exato da P\@10 é incerto. O CLAP foi treinado em inglês, por isso as consultas são em inglês.
- *Subconjunto do CLAP.* Os vetores de áudio cobrem as 4.894 faixas mais ouvidas com prévia no Deezer, e o casamento por nome pode errar (descartamos 113 casos com título diferente; restam casos de outra versão da mesma faixa, como remasterizações).

== Limitações dos dados

- *Teto do catálogo:* 42% das escutas do teste são de faixas ouvidas por menos de 5 usuários antes, que nenhum modelo baseado em histórico consegue recomendar. Modelos de conteúdo (como áudio, com o CLAP) poderiam reduzir esse teto.
- *Escuta não é preferência:* o Last.fm registra o que tocou, inclusive em reprodução automática; ouvir não significa ter gostado.
- *Amostra:* 992 usuários de 2005 a 2009, que instalaram o Last.fm e não representam os ouvintes atuais.
- *Uma única divisão temporal:* os resultados vêm de um único período de teste; outros períodos podem dar números diferentes.

== Proposta de teste A/B

A avaliação offline mede se o sistema prevê o que o usuário ouviria de qualquer forma; só um teste com usuários mede se a recomendação muda o comportamento.

- *Unidade:* usuário, sorteado em dois grupos de mesmo tamanho.
- *Controle:* fileira gerada pelo ranker sem sinais neurais. *Tratamento:* ranker completo com MMR ($lambda = 0,7$). Offline os dois empatam em NDCG, mas o tratamento recomenda listas mais diversas; só o teste com usuários mede se diversidade e descoberta aumentam a escuta.
- *Métrica principal:* fração das faixas exibidas na fileira que o usuário ouve por pelo menos 30 segundos.
- *Métricas secundárias:* taxa de pulos, faixas salvas, artistas novos descobertos por semana.
- *Métricas de proteção:* tempo total de escuta e latência p95 da fileira.
- *Duração:* pelo menos duas semanas, para cobrir o ciclo semanal e diluir o efeito de novidade.
- *Tamanho:* tomando a Precision\@10 do controle (cerca de 8%) como taxa de base, detectar um aumento relativo de 5% com 95% de confiança e 80% de poder exige cerca de 77 mil exibições da fileira por grupo (teste de duas proporções: $n approx 16 p (1-p) slash delta^2$).

= Conclusão

*Resposta à pergunta base.* Para escolher as 10 faixas novas que um usuário tem mais chance de ouvir, entre 164 mil, sem fazê-lo esperar, a arquitetura em duas etapas funcionou assim:
+ *geração de candidatos* barata e ampla: coocorrência em sessões, BM25 e vizinhos aprendidos (item2vec e MiniLM) buscados com HNSW, somando cerca de 994 candidatos por usuário e recuperando 12,7% das faixas que ele de fato ouviu depois, mais que o dobro de qualquer modelo isolado;
+ *ranqueamento* com LightGBM, que combina esses sinais com a afinidade do usuário com o artista e a popularidade, escolhendo as 10 faixas finais;
+ *MMR* opcional para diversificar a lista, com custo pequeno de relevância.

*Pergunta 1: a busca neural recupera itens mais relevantes que as alternativas simples?* Depende da pergunta do usuário. Na *busca por descrição*, sim, e com folga: o CLAP, que compara a consulta com o som, tem P\@10 de 0,44 contra 0,11 do BM25 (igual ao acaso) e 0,16 do MiniLM, porque o texto disponível sobre a faixa não descreve como ela soa. Na *recomendação a partir do histórico*, sozinha, não. A coocorrência em sessões é muito superior ao item2vec e ao MiniLM isolados ($p < 0,001$), porque as faixas novas que alguém ouve costumam continuar o artista e o álbum que está ouvindo. Entre as alternativas lexicais, o BM25 supera o TF-IDF (+11%, sem significância). A contribuição da busca neural está na *geração de candidatos*: o item2vec recupera quase o dobro das faixas de cauda que a coocorrência recupera, e a união dos candidatos rende mais que o dobro de qualquer modelo. No top-10 final, o ranker supera o melhor baseline em cerca de 11% de NDCG\@10 ($p = 0,011$), mas esse ganho vem de combinar sinais: retirar os sinais neurais do ranker não muda o resultado.

*Pergunta 2: quanto se perde com ANN e quanto se ganha em velocidade?* Com HNSW (`efSearch=64`), a busca fica cerca de 37 vezes mais rápida (0,15 ms contra 5,5 ms por consulta) mantendo 94,9% dos vizinhos exatos, e os vizinhos de todo o catálogo são calculados em 18 s em vez de 63 s. A perda de relevância na recomendação é nula: o limite de qualidade está nos embeddings, não no índice. Só a compressão do IVF-PQ, que reduz a memória em 18 vezes, custa relevância (−14%).

*Pergunta 3: os resultados são confiáveis?* Seriam fortemente inflados sem os cuidados adotados: permitir faixas já ouvidas multiplicaria o NDCG\@10 por seis, e usar informação do período de teste dobraria o da popularidade. A divisão temporal global, o catálogo e os modelos ajustados só com o passado, as escolhas feitas na validação, a avaliação sobre o catálogo inteiro e o teste de significância evitam esses problemas. O próprio projeto mostrou o risco: uma diferença de +5% atribuída aos sinais neurais desapareceu quando o ranker foi estabilizado. Permanecem o viés de popularidade do ranker, o teto de 42% de escutas fora do catálogo e as limitações de uma amostra de 992 usuários de 2005 a 2009, que só um teste A/B resolveria.

*Aplicação.* A arquitetura foi levada a uma aplicação de demonstração (Apêndice A) que usa o mesmo código avaliado: a fileira personalizada (7 geradores de candidatos, média dos rankers e MMR) responde em cerca de 100 ms em CPU, e a busca por descrição, com as quatro colunas lado a lado, em menos de 100 ms (dos quais cerca de 30 ms para codificar a consulta no CLAP, seção 5).

*Trabalho futuro.* O CLAP mostrou que o som não prevê bem o que o usuário ouve em seguida, mas atende pedidos que nenhum outro modelo atende. Os próximos passos são usá-lo onde o comportamento falha, nas faixas sem histórico (o teto de 42% de escutas fora do catálogo), e combinar busca e perfil: ordenar os resultados de uma descrição pelo gosto do usuário.

#pagebreak()

#heading(numbering: none)[Apêndice A — Aplicação de demonstração]

A aplicação (`app/`) é uma API FastAPI e uma página web. O backend carrega os artefatos dos notebooks e chama as mesmas funções de `src/recsys` que foram avaliadas, com os parâmetros escolhidos na validação; não há lógica de recomendação própria da aplicação. Para rodar: `uv run uvicorn app.backend.main:app` e abrir `http://localhost:8000`. O código completo (notebooks, `src/recsys` e a aplicação) e as instruções para recriar os artefatos estão em #link("https://github.com/gustavo-oli-silva/topicos_recomendacao").

*Para você* (@fig-app-rec). O usuário escolhe um ouvinte do Last.fm 1K, visto como estava em 01/03/2009. A fileira principal é o pipeline completo em duas etapas, com o tempo de cada uma na tela; as faixas que o ouvinte *de fato ouviu depois* (no período de teste) ficam destacadas, o que torna a avaliação offline visível. O controle de diversidade muda o $lambda$ do MMR. As fileiras seguintes vêm de busca vetorial: vizinhos no item2vec da faixa mais recente, pelo índice HNSW (menos de 1 ms), e vizinhos de áudio no CLAP.

*Ouvinte ao vivo.* Além dos ouvintes do dataset, há um ouvinte "ao vivo", que começa sem histórico. Cada faixa tocada na página, inclusive pela busca, entra no histórico dele (guardado no navegador), e a fileira "Para você" é recalculada pelo mesmo pipeline, com o histórico da sessão no lugar do histórico do Last.fm; cada atualização leva menos de 100 ms. Sem nenhuma escuta, a página mostra as faixas mais tocadas nos 90 dias antes de 01/03/2009, uma por artista, para o ouvinte começar (partida a frio). Por exemplo, depois de tocar só "Karma Police", a fileira principal e a do item2vec trazem outras faixas do Radiohead e a do CLAP traz The Shins, Muse e Travis; ao tocar em seguida "Gimme More", Britney Spears passa a dividir a lista com o Radiohead. Como esse ouvinte não tem período de teste, a página não mostra acertos para ele: é uma demonstração do comportamento, não uma medida.

*Busca por descrição* (@fig-app-busca). A mesma consulta vai aos três "bibliotecários" da seção 5 (BM25, MiniLM e CLAP), lado a lado, sobre o mesmo catálogo, e a uma quarta coluna, o *híbrido*, que junta as listas do MiniLM e do CLAP numa só por fusão de posições (RRF), a mesma regra avaliada na seção 5. Na média das consultas de gênero o híbrido fica abaixo do CLAP sozinho, mas há consultas em que ele junta o melhor dos dois: em "heavy metal guitar riffs", o MiniLM reconhece Metallica pelo nome e o CLAP reconhece o som pesado, e o híbrido traz três faixas do Metallica nas primeiras posições (seis entre as dez). Qualquer faixa toca a prévia de 30 s do Deezer.

*Player.* A barra inferior funciona como a de um serviço de streaming: tocar, pausar, avançar e voltar na barra de progresso, volume e mudo. A próxima faixa vem do próprio recomendador. Para um ouvinte do dataset, o player segue a fileira (ou coluna da busca) de onde a faixa foi tocada e, quando ela acaba, continua pelas "Recomendadas para você", como o _autoplay_ dos serviços de streaming. Para o ouvinte ao vivo, a próxima é sempre a primeira recomendação ainda não tocada: cada faixa entra no histórico, a fileira é recalculada e a faixa seguinte já sai do perfil atualizado, como uma rádio que se ajusta ao que se ouve, sem nenhum clique. A barra mostra a faixa que vem a seguir e de onde ela vem; o botão de anterior volta pelo que foi de fato tocado, faixas sem prévia no Deezer são puladas e o botão de repetir alterna entre desligado, repetir a fila e repetir a faixa.

#figure(image("figures/app_recomendacao.png", width: 100%), caption: [Aba "Para você": ouvinte com Radiohead, Bloc Party e Muse no histórico. Duas das faixas recomendadas foram de fato ouvidas por ele depois (contorno verde). Na barra inferior, o player com anterior, tocar, próxima, repetir e volume.]) <fig-app-rec>

#figure(image("figures/app_busca.png", width: 100%), caption: [Aba "Busca por descrição" com a consulta "heavy metal guitar riffs": palavras-chave, MiniLM, CLAP e o híbrido de MiniLM e CLAP, sobre as 1.326 faixas com vetor CLAP já extraídas na captura. Os tempos na tela estão acima do normal porque a extração do CLAP rodava em paralelo na mesma CPU.]) <fig-app-busca>
