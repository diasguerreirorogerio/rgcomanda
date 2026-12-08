# API do RG Comanda

Prefixo `/api`. A documentação interativa (OpenAPI) fica em `/api/docs` e o
esquema em `/api/openapi.json`.

## Formato de erro

Toda resposta de erro segue:

```json
{ "erro": "codigo_estavel", "mensagem": "Texto legível em português.", "detalhes": {} }
```

| HTTP | `erro` | Quando |
|---|---|---|
| 400 | `requisicao_invalida` ou código de negócio | Regra de negócio violada |
| 401 | `nao_autenticado` | Sem token ou token inválido |
| 403 | `proibido` | Perfil sem permissão |
| 404 | `nao_encontrado` | Recurso inexistente (ou de outra loja) |
| 409 | `conflito` ou código de negócio | Estado incompatível |
| 422 | `validacao` | Corpo/parâmetros inválidos; `detalhes.campos` lista `{campo, mensagem}` |
| 429 | `muitas_requisicoes` | Rate limit |
| 500 | `erro_interno` | Erro inesperado (detalhes só no log) |

Valores monetários trafegam como string decimal (`"12.50"`), nunca como float.

## Endpoints

### Infra

`GET /api/health`: verifica banco e Redis.

```json
{ "status": "ok", "produto": "RG Comanda", "checks": { "banco": "ok", "redis": "ok" } }
```

Retorna 503 com `"status": "degradado"` se alguma dependência falhar.

Os demais endpoints (seção 8 do `CLAUDE.md`) são documentados aqui à medida que
cada fase é entregue.
