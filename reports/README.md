# Entregas

- `relatorio.typ`: relatório em Typst seguindo a estrutura mínima do enunciado (itens 1 a 8)
- `slides/`: apresentação de 04/12
- `figures/`: gráficos gerados pelos notebooks

Compilar (da raiz do projeto): `typst compile --root . reports/relatorio.typ`, ou `typst watch --root . reports/relatorio.typ` para recompilar a cada alteração. Tabelas de métricas: `#tabela-csv("/artifacts/metrics/<arquivo>.csv", caption: [...])`.
