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

### Autenticação

Access token JWT (30 min) no header `Authorization: Bearer <token>`. O refresh
token é opaco, rotativo e fica no cookie httpOnly `rgc_refresh`
(`Path=/api/auth`, `SameSite=Strict`, `Secure` em produção). O front nunca lê
esse cookie.

| Método | Rota | Descrição |
|---|---|---|
| POST | `/api/auth/login` | `{loja, email, senha}`. `loja` é o slug; omita só no login do superadmin. Limite: 5 tentativas/min por IP (429). |
| POST | `/api/auth/refresh` | Troca o cookie por um novo access token e um novo cookie. Reusar um refresh já trocado revoga toda a família (todas as sessões daquele login). |
| POST | `/api/auth/logout` | Revoga a família do cookie e o apaga. 204. |
| GET | `/api/auth/me` | Usuário do token. |

Resposta de login/refresh:

```json
{
  "access_token": "eyJ...",
  "token_type": "bearer",
  "expira_em": "2026-12-08T21:30:00Z",
  "usuario": {
    "id": "…", "nome": "Dona Maria", "email": "dono@…", "perfil": "dono",
    "loja": { "id": "…", "nome": "Padaria Pão Quente", "slug": "pao-quente", "cor_primaria": "#C2410C", "logo_url": null }
  }
}
```

Erros: `credenciais_invalidas` (401, sem revelar se o e-mail existe),
`loja_suspensa` (403), `sessao_expirada` (401), `nao_autenticado` (401),
`proibido` (403, perfil sem acesso).

A cada requisição o token é conferido contra o banco: usuário desativado ou
loja suspensa perdem o acesso na hora.

### Perfis

| Área | Perfis |
|---|---|
| Cozinha (`/painel`) | cozinha, atendente, caixa, gerente, dono |
| Atendente | atendente, caixa, gerente, dono |
| Caixa | caixa, gerente, dono |
| Admin | gerente, dono |
| Plataforma | superadmin |

"Atendente ou superior" = atendente, caixa, gerente, dono. O superadmin não
usa rotas de loja.

### Admin: usuários (dono, gerente)

| Método | Rota | Descrição |
|---|---|---|
| GET | `/api/admin/usuarios` | Usuários da loja do token. |
| POST | `/api/admin/usuarios` | `{nome, email, senha (mín. 8), perfil}`. 409 `email_em_uso`. |
| PATCH | `/api/admin/usuarios/{id}` | Qualquer subconjunto de `{nome, email, senha, perfil, ativo}`. |

Regras: o dono gerencia todos os perfis da loja; o gerente só caixa,
atendente e cozinha (403 `perfil_nao_permitido`). Ninguém altera o próprio
perfil nem se desativa. Desativar, trocar senha ou trocar perfil derruba as
sessões do usuário. Usuário de outra loja responde 404.

## Isolamento entre lojas

1. **Aplicação:** rotas de loja usam a dependência `db_loja`, que pega o
   `loja_id` do token (nunca de parâmetro do cliente).
2. **Banco (RLS):** cada transação dessas rotas roda com `SET LOCAL ROLE
   rgcomanda_rls` e `app.loja_id` definido. As políticas só mostram e só
   aceitam gravar linhas da loja corrente; sem loja definida, nada aparece.
   Toda tabela nova com `loja_id` deve chamar `habilitar_rls()` na migration
   (há um teste que falha se esquecer).
