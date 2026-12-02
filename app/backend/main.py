"""API FastAPI da demonstração.

Endpoints previstos:
  GET /users                 -> usuários de exemplo
  GET /recommend/{user_id}   -> fileiras de recomendação (modelo híbrido)
  GET /search?q=...          -> busca por texto livre com CLAP
  GET /preview/{track_id}    -> capa e prévia de 30s via Deezer
Serve também app/frontend como arquivos estáticos.
"""
