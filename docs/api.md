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
| POST | `/api/auth/senha` | `{senha_atual, nova_senha}` (mín. 8). Troca a própria senha, derruba as outras sessões e devolve token e cookie novos. Erros: `senha_atual_incorreta`, `senha_igual`, `senha_fraca`. |
| POST | `/api/auth/esqueci` | `{loja?, email}`. Sempre 204 (não revela se a conta existe). Envia por e-mail um link `/redefinir-senha?token=` válido por 30 min. Limite: 5/min por IP e 3/min por e-mail. |
| POST | `/api/auth/redefinir` | `{token, nova_senha}`. Uso único; pedir outro link invalida o anterior. Erro: `link_invalido`. 204. |
| POST | `/api/auth/login/2fa` | `{desafio, codigo}`. Segunda etapa: quando o usuário tem duas etapas ligadas, o login devolve `{precisa_2fa: true, desafio, expira_em}` (5 min) sem token nem cookie. O código é o de 6 dígitos do aplicativo autenticador ou um código de recuperação. Erros: `codigo_invalido`, `desafio_expirado`. Limite: 5/min por IP. |
| GET | `/api/auth/2fa` | `{ativo, permitido, codigos_recuperacao_restantes}`. Só dono, gerente e superadmin podem ligar. |
| POST | `/api/auth/2fa/iniciar` | Gera o segredo: `{segredo, uri, qr}` (`uri` otpauth:// e `qr` em data URI PNG). Erro: `2fa_ja_ativo`. |
| POST | `/api/auth/2fa/ativar` | `{codigo}`. Liga e devolve 8 `codigos_recuperacao` (aparecem uma vez só). |
| POST | `/api/auth/2fa/recuperacao` | `{codigo}`. Gera 8 códigos de recuperação novos. |
| POST | `/api/auth/2fa/desativar` | `{senha, codigo}`. Desliga. O dono também pode desligar de outro usuário com `DELETE /api/admin/usuarios/{id}/2fa`; o superadmin, pela CLI. |
| GET | `/api/cadastro` | `{aberto, precos}`: se o cadastro público está ligado (`CADASTRO_ABERTO`). |
| POST | `/api/cadastro` | `{loja_nome, slug, telefone?, dono_nome, email, senha, aceite_termos: true}`. Cria loja free com 10 mesas, balcão e cardápio de exemplo e devolve o login do dono (201). Erros: `cadastro_fechado` (403), `slug_em_uso` (409). Limite: 3/hora por IP. |

Fora de `APP_ENV=dev`, o login com a senha de exemplo `rgcomanda123` é
recusado com `senha_padrao` (403).

Resposta de login/refresh:

```json
{
  "access_token": "eyJ...",
  "token_type": "bearer",
  "expira_em": "2026-12-08T21:30:00Z",
  "usuario": {
    "id": "…", "nome": "Dona Maria", "email": "dono@…", "perfil": "dono",
    "loja": { "id": "…", "nome": "Padaria Pão Quente", "slug": "pao-quente", "cor_primaria": "#1F6FEB", "logo_url": null }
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

### Admin: cardápio (dono, gerente)

Dinheiro entra e sai como **texto** decimal com 2 casas (`"12.50"`). Número
JSON com casas decimais (float) é recusado com 422; inteiro é aceito (`7` vira
`"7.00"`).

| Método | Rota | Descrição |
|---|---|---|
| GET/POST | `/api/admin/categorias` | Lista (com `total_produtos`) / cria `{nome, ativo, horario_disponivel}`. |
| PATCH/DELETE | `/api/admin/categorias/{id}` | Edita / exclui. Excluir com produtos: 409 `categoria_com_produtos`. |
| PUT | `/api/admin/categorias/ordem` | `{ids}` com **todas** as categorias na nova ordem (400 `ordem_incompleta`). |
| GET | `/api/admin/produtos?categoria_id=` | Lista produtos. |
| POST | `/api/admin/produtos` | `{categoria_id, nome, descricao, preco, unidade (un\|kg), setor_preparo, disponivel, destaque, codigo}`. 409 `codigo_em_uso`. |
| GET/PATCH/DELETE | `/api/admin/produtos/{id}` | Detalhe (com `grupo_ids` e `sugestao_ids`) / edita / exclui (apaga as fotos). Trocar de categoria leva o produto para o fim da nova. |
| PUT | `/api/admin/produtos/ordem` | `{categoria_id, ids}` com todos os produtos da categoria. |
| PUT | `/api/admin/produtos/{id}/adicionais` | `{ids}` dos grupos de adicionais, na ordem de exibição. |
| PUT | `/api/admin/produtos/{id}/sugestoes` | `{ids}` do "leve também" (até 10, não pode sugerir a si mesmo). |
| POST/DELETE | `/api/admin/produtos/{id}/foto` | Envio `multipart/form-data` no campo `arquivo` / remove. |
| GET/POST | `/api/admin/adicionais` | Grupos com opções / cria `{nome, min_escolhas, max_escolhas, obrigatorio, opcoes: [{nome, preco_extra, disponivel}]}`. |
| PATCH/DELETE | `/api/admin/adicionais/{id}` | Edita / exclui o grupo (e suas opções e vínculos). |
| POST | `/api/admin/adicionais/{id}/opcoes` | Cria opção. |
| PATCH/DELETE | `/api/admin/adicionais/opcoes/{id}` | Edita / exclui opção. |
| PUT | `/api/admin/adicionais/{id}/opcoes/ordem` | `{ids}` com todas as opções do grupo. |

**Horário de categoria:** `{"inicio": "06:00", "fim": "11:00", "dias": [0,1,2,3,4]}`
no fuso da loja (`dias`: 0 = segunda … 6 = domingo; omitido = todos). Fim é
exclusivo; fim menor que início atravessa a meia-noite (`18:00`–`02:00`).

**Adicionais:** obrigatório ⇔ `min_escolhas ≥ 1`. Marcar obrigatório com
mínimo 0 sobe o mínimo para 1; desmarcar zera o mínimo. `max_escolhas ≥ 1` e
`≥ min_escolhas`.

**Fotos:** só JPEG, PNG ou WebP (pelo conteúdo, não pela extensão), até 5 MB
(413 `arquivo_grande`; formato errado 415 `imagem_invalida`). O servidor
corrige a rotação, remove metadados (EXIF/GPS), recusa imagens acima de 40
megapixels e gera WebP de até 800 px (`foto_url`) e 200 px (`foto_thumb_url`),
servidos em `/api/arquivos/...`.

### Público: cardápio

`GET /api/publico/lojas/{slug}/cardapio`: sem login, só leitura (link para
divulgar o cardápio). Loja inexistente ou suspensa: 404 `loja_nao_encontrada`.
O mesmo conteúdo sai em `GET /api/publico/{qr_token}/cardapio`.

```json
{
  "loja": { "nome": "…", "slug": "…", "logo_url": null, "cor_primaria": "#1F6FEB", "fuso": "America/Sao_Paulo", "mensagem_boas_vindas": null },
  "categorias": [{
    "id": "…", "nome": "Café da manhã",
    "horario_disponivel": { "inicio": "06:00", "fim": "11:00", "dias": null },
    "disponivel_agora": false,
    "produtos": [{
      "id": "…", "nome": "Misto quente", "descricao": "…", "preco": "14.00", "unidade": "un",
      "foto_url": null, "foto_thumb_url": null, "disponivel": true, "destaque": true,
      "grupos": [{ "id": "…", "nome": "Tipo de pão", "min_escolhas": 1, "max_escolhas": 1, "obrigatorio": true,
                   "opcoes": [{ "id": "…", "nome": "Integral", "preco_extra": "1.50" }] }],
      "sugestoes": ["<id de produto>"]
    }]
  }],
  "destaques": ["<id de produto>"]
}
```

- Só categorias ativas e com produtos; opções indisponíveis ficam de fora;
  produto esgotado aparece com `disponivel: false`.
- Campos internos (`codigo`, `setor_preparo`) não são expostos.
- `destaques`: produtos em destaque, disponíveis e com a categoria no horário.
- **Cache:** a estrutura fica no Redis (10 min) e é invalidada a cada escrita
  no admin do cardápio; `disponivel_agora` é calculado a cada requisição. A
  resposta tem `ETag` e `Cache-Control: no-cache`: com `If-None-Match` igual, a
  API devolve 304 sem corpo. Com o Redis fora, o cardápio é lido direto do banco.

### Admin: pontos de atendimento e QR Codes (dono, gerente)

| Método | Caminho | |
|---|---|---|
| GET | `/api/admin/pontos` | lista em ordem natural (Mesa 2 antes de Mesa 10), com `qr_token` e `url` |
| POST | `/api/admin/pontos` | `{tipo: mesa\|balcao\|totem, identificador, ativo}`; nome repetido: 409 `identificador_em_uso` |
| POST | `/api/admin/pontos/lote` | `{tipo, prefixo, inicio, fim}` → "Mesa 01" … (até 200 por vez; pula os que já existem) |
| PATCH | `/api/admin/pontos/{id}` | tipo, identificador, ativo |
| POST | `/api/admin/pontos/{id}/regenerar-token` | QR novo; o antigo para de funcionar |
| DELETE | `/api/admin/pontos/{id}` | só sem histórico; com sessões: 409 `ponto_com_historico` (desative) |
| GET | `/api/admin/pontos/{id}/qrcode.png` | PNG com o nome do ponto |
| GET | `/api/admin/pontos/qrcodes.pdf?ids=…` | A4, 6 por folha, com linhas de corte; sem `ids`, todos os ativos |

O `qr_token` tem 24 caracteres aleatórios (144 bits); a URL do QR é
`{PUBLIC_BASE_URL}/m/{qr_token}`.

### Público: mesa, balcão e pedido (via `qr_token`)

A loja vem sempre do QR. Token inexistente, ponto inativo ou loja suspensa:
404 `qr_invalido`.

| Método | Caminho | |
|---|---|---|
| GET | `/api/publico/{qr_token}` | `{loja: {nome, logo_url, cor_primaria, mensagem_boas_vindas, aberta, …}, ponto: {tipo, identificador}, sessao}` |
| GET | `/api/publico/{qr_token}/cardapio` | igual ao cardápio por slug (com ETag) |
| GET | `/api/publico/{qr_token}/sessao` | sessão com pedidos e totais; sem sessão: 404 `sessao_nao_encontrada` |
| POST | `/api/publico/{qr_token}/pedidos` | cria o pedido (header `Idempotency-Key` obrigatório) |

**Sessão.** Mesa: abrir o QR (`GET /publico/{qr_token}`) com a loja aberta já
ocupa a mesa, reaproveitando a sessão `aberta` ou `conta_solicitada` ou criando
uma (aviso `sessao.atualizada` à equipe); todos na mesa veem a mesma conta.
Sessão sem pedidos é cancelada sozinha após o tempo de inatividade. Balcão e totem abrem
uma sessão por pedido e devolvem `sessao_token`; o aparelho manda esse valor no
header `X-Sessao` para acompanhar o próprio pedido (sem ele, `sessao` vem nula).

**Pedido.**

```http
POST /api/publico/{qr_token}/pedidos
Idempotency-Key: 6f1c…  (8 a 100 caracteres)

{ "itens": [{ "produto_id": "…", "quantidade": "2", "opcoes": ["<id opção>"], "observacao": "sem cebola" }],
  "observacao": null, "nome_cliente": "Ana" }
```

Resposta 201 (novo) ou 200 (mesma chave de antes, mesmo pedido):
`{pedido: {id, numero, status, origem, total, itens: [...]}, sessao: {...}, sessao_token}`.

- Preço e total vêm do cardápio vigente no servidor; qualquer preço enviado é
  ignorado. Item guarda nome, preço e adicionais da hora (snapshot).
- Quantidade: `un` inteira de 1 a 99; `kg` maior que zero com até 3 casas.
  Total do item = (preço + adicionais) × quantidade, half-up em 2 casas.
- Erros por item (409 `itens_invalidos`, `detalhes.itens[]` com `indice`,
  `produto_id`, `erro`, `mensagem`): `produto_inexistente`,
  `produto_indisponivel` (esgotado ou categoria oculta), `fora_do_horario`,
  `quantidade_invalida`, `adicionais_invalidos` (mínimo/máximo do grupo,
  opção repetida, esgotada ou de outro produto).
- Loja fora do horário de funcionamento: 409 `loja_fechada`.
- Mesma chave usada em outro ponto: 409 `idempotency_key_em_uso`.
- Número do pedido: sequencial por loja e dia (no fuso da loja).
- Status inicial: `aguardando_confirmacao` se a loja exige confirmação e a
  sessão ainda não teve pedido aceito; `pronto` se todos os itens são de setor
  `nenhum`; senão `recebido`. (Pagamento antecipado entra com o Pix, Fase 8.)
- Totais da sessão: subtotal dos itens não cancelados; taxa de serviço (% da
  config) só em mesa; total = subtotal + taxa − desconto.
- Rate limit: 10 pedidos/min por ponto e 20/min por IP (429).

**Sessões paradas (worker, a cada 10 min).** Sem movimento há
`sessao_inatividade_horas` (padrão 6): sem pedidos válidos, é cancelada; com
valor em aberto, ganha `alerta_inatividade_em` para o caixa. O nome do cliente
é apagado 30 dias após o fechamento.

### Pedido online: retirada e entrega

Cada loja tem um ponto `online`, criado quando o dono liga o pedido online.
Ele não aparece em Mesas e QR. O link de divulgação é `/p/<slug>`.

- `GET /publico/lojas/{slug}/online` → `{qr_token}` do ponto online (404 se
  desligado). O front redireciona para `/m/<qr_token>`.
- `GET /publico/{qr_token}` traz `loja.online` (retirada, entrega, bairros com
  taxa, pedido mínimo, tempos e forma de pagamento).
- `POST /publico/{qr_token}/pedidos` exige `entrega`:
  `{modalidade: "retirada"|"entrega", nome, telefone, endereco?, complemento?,
  bairro?, referencia?}`. A taxa de entrega vem da tabela de bairros da loja
  (o navegador não manda valor). Erros: `online_desligado`,
  `entrega_obrigatoria`, `modalidade_indisponivel`, `pedido_minimo`,
  `endereco_obrigatorio`, `bairro_fora_da_area`.
- Cada pedido online abre sua própria conta (`sessao_token`, como no balcão),
  com `taxa_entrega` e `entrega`. Total = subtotal + taxa de entrega −
  desconto (sem taxa de serviço). Origem `online`.
- Pagamento `pix`: nasce `aguardando_pagamento`; o Pix do pedido inclui a taxa
  de entrega. Pagamento `na_entrega` (ou Pix desligado): nasce
  `aguardando_confirmacao` e a loja aceita pelo atendente.
- Sem chamados, transferência ou juntar mesas. Painel mostra só modalidade e
  bairro; atendente e caixa veem nome, telefone e endereço.
- LGPD: 30 dias após fechar, nome, telefone e endereço são apagados; ficam a
  modalidade e o bairro.
- Admin: `GET/PUT /admin/online` (dono, gerente) com `ativo`, `retirada`,
  `entrega`, `bairros[{nome, taxa}]`, `pedido_minimo`, `tempo_retirada_min`,
  `tempo_entrega_min`, `pagamento` (`pix` | `na_entrega`). Devolve `link`.

### Estoque com ficha técnica (dono, gerente)

- `GET/POST /admin/estoque/insumos`, `PATCH/DELETE /admin/estoque/insumos/{id}`:
  `nome`, `unidade` (`un`, `kg`, `g`, `l`, `ml`), `estoque_minimo`, `ativo`.
  A saída traz `saldo`, `baixo` e `em_uso`. Insumo com movimentos não é
  excluído (`insumo_com_historico`): desative.
- `POST /admin/estoque/insumos/{id}/movimentos` `{tipo: entrada|perda|contagem,
  quantidade, motivo}`. Perda exige motivo; contagem define o saldo.
- `GET /admin/estoque/movimentos?insumo_id=&limite=`: histórico com saldo
  depois de cada movimento (entrada, perda, contagem, baixa, estorno).
- `GET/PUT /admin/estoque/produtos/{id}/ficha` e `/admin/estoque/opcoes/{id}/ficha`:
  `[{insumo_id, quantidade}]`, consumo por unidade (ou por kg) do produto, ou
  por item com a opção. `GET /admin/estoque/fichas` lista quem tem ficha.

Regras:
- O pedido baixa o estoque dos itens com ficha; se não houver saldo, o item
  volta com `sem_estoque` (409 `itens_invalidos`) e nada é baixado.
- Cancelar item ou pedido devolve exatamente o que foi baixado.
- Produto ou opção cuja ficha não cabe no saldo fica indisponível sozinho
  (`esgotado_auto`) e volta quando o estoque é reposto. Indisponível marcado à
  mão pela loja não é religado. Insumo desativado não trava nada.
- Ao cruzar o mínimo, a equipe recebe `estoque.baixo` no tempo real.
- Produtos sem ficha técnica não mexem no estoque.

### Fidelidade com cashback

- Config (dono, gerente): `GET/PUT /admin/fidelidade` `{ativo, pct, validade_dias,
  resgate_minimo}`. `GET /admin/fidelidade/clientes?busca=`,
  `GET /admin/fidelidade/clientes/{id}/movimentos`,
  `DELETE /admin/fidelidade/clientes/{id}` (LGPD: apaga celular, saldo e histórico).
- Cliente: `GET /publico/{qr_token}` traz `loja.fidelidade` (`pct`,
  `validade_dias`, `resgate_minimo`) quando ligado.
  `POST /publico/{qr_token}/fidelidade` `{telefone, nome?, aceite: true}` liga a
  conta ao cliente (cria o cadastro na primeira vez). Sem `aceite`:
  `aceite_obrigatorio`. Limite: 5/min por IP.
- Caixa: `POST /caixa/sessoes/{id}/fidelidade` `{telefone, nome?}`;
  `POST /caixa/sessoes/{id}/cashback` `{valor?}` (sem valor: o máximo possível);
  `DELETE /caixa/sessoes/{id}/cashback` devolve o saldo.
- A conta (`sessao`) traz `cashback_usado` e `fidelidade` (`telefone` mascarado,
  `nome`, `saldo`, `previsto`, `pode_usar`). Total = subtotal + taxas − desconto −
  cashback usado.
- Crédito ao fechar a conta: `pct` % de (subtotal − desconto − cashback usado),
  sem taxa de serviço e de entrega. Uma vez por conta.
- Saldo sem compra há `validade_dias` expira (job diário). 0 = nunca.

### Tempo real

Os avisos são curtos; quem recebe recarrega o estado pela API (e sempre
recarrega ao reconectar), então um aviso perdido nunca deixa a tela errada.
Internamente: Redis pub/sub, canal `rgcomanda:loja:{loja_id}`.

```json
{ "tipo": "pedido.criado", "pedido_id": "…", "sessao_id": "…", "ponto_id": "…",
  "status": "recebido", "numero": 12, "ts": "2026-12-08T23:00:00+00:00" }
```

Tipos: `pedido.criado`, `pedido.atualizado`, `chamado.criado`
(com `chamado`, `identificador`), `chamado.atualizado`, `sessao.atualizada`
(mesa transferida, contas juntadas, pessoas/nome alterados, pagamento,
taxa, desconto, conta fechada; um aviso por ponto envolvido),
`turno.atualizado`.

**Equipe: `WS /api/ws?ticket=<ticket>`.** O ticket vem de
`POST /api/ws/ticket` (com o token de acesso no header): vale uma única
conexão e expira em 30 s, para o token nunca ir na URL. Primeira mensagem:
`{"tipo": "conectado", "perfil": "..."}`; depois avisos e `{"tipo": "ping"}`
a cada 25 s. A cozinha só recebe pedidos já liberados para a produção
(nada de chamados nem de `aguardando_confirmacao`); os demais perfis da loja
recebem tudo. Fechamentos: `4401` ticket inválido ou token vencido (renove em
`/auth/refresh`, peça outro ticket e reconecte), `4403` usuário sem loja.

**Cliente: `GET /api/publico/{qr_token}/eventos` (SSE).** Balcão/totem:
`?sessao=<sessao_token>`. Eventos `ola` (ao conectar), `pedido`
(`{tipo, pedido_id, numero, status}`), `chamado` e `sessao`; comentário `: ping` a cada
15 s. Mesa recebe os eventos do ponto; balcão só os da própria sessão. Ids de
sessão e de ponto não são enviados. A conexão dura até 1 h (o navegador
reconecta sozinho) e não segura conexão do banco.

### Painel da cozinha (cozinha, atendente, caixa, gerente, dono)

| Método | Caminho | |
|---|---|---|
| GET | `/api/painel/pedidos?setor=cozinha\|chapa\|bar\|balcao` | recebidos, em preparo e prontos das últimas 2 h, mais antigos primeiro; mais `alerta_amarelo_min`, `alerta_vermelho_min` |
| PATCH | `/api/painel/pedidos/{id}` | `{status}`: `recebido → em_preparo → pronto → entregue`, pode pular para `pronto` e voltar um passo |

- Itens de setor `nenhum` e itens cancelados não aparecem; pedido só com esses
  itens não entra no painel. Com `setor`, só os itens daquele setor (o pedido
  aparece em cada setor que tiver item).
- `entregue` é do salão: a cozinha recebe 403. Transição inválida: 409
  `transicao_invalida`.
- Marcos gravados no pedido: `preparo_em`, `pronto_em`, `entregue_em` (voltar
  um passo apaga o marco desfeito). Cada mudança gera evento de auditoria
  `pedido.status` com `{de, para}`.

### Chamados

| Método | Caminho | |
|---|---|---|
| POST | `/api/publico/{qr_token}/chamados` | `{tipo: garcom\|conta}` (balcão: header `X-Sessao`); 201 novo, 200 se já havia um aberto do mesmo tipo |
| GET | `/api/atendente/chamados` | abertos, mais antigos primeiro (atendente, caixa, gerente, dono) |
| PATCH | `/api/atendente/chamados/{id}` | `{status: "atendido"}` |

- Chamar o garçom numa mesa sem sessão abre a mesa.
- Pedir a conta exige consumo (409 `sessao_sem_consumo`) e muda a sessão para
  `conta_solicitada`; a mesa ainda pode pedir mais.
- A sessão pública traz `chamados` com os tipos em aberto.
- Limite: 6 chamados/min por ponto e 12/min por IP.

### Atendente (atendente, caixa, gerente, dono)

| Método | Caminho | |
|---|---|---|
| GET | `/api/atendente/mesas` | pontos ativos com `situacao` (`livre`, `ocupada`, `conta`, `chamado`) e as sessões abertas (total, pessoas, nome, chamados, `aguardando`, `prontos`, `parada`) |
| GET | `/api/atendente/pedidos` | pedidos `aguardando_confirmacao` e `pronto` das contas abertas, com ponto e itens (inclusive os sem preparo) |
| GET | `/api/atendente/cardapio` | o mesmo cardápio do cliente |
| GET | `/api/atendente/sessoes/{id}` | conta com pedidos, itens (com `motivo_cancelamento`), `pessoas`, `ponto` |
| PATCH | `/api/atendente/sessoes/{id}` | `{pessoas?, nome_cliente?}` |
| POST | `/api/atendente/pontos/{ponto_id}/pedidos` | lança pela mesa (usa a conta aberta ou abre); no balcão abre pedido novo. Header `Idempotency-Key` |
| POST | `/api/atendente/sessoes/{id}/pedidos` | lança numa conta escolhida (ex.: pedido de balcão). Header `Idempotency-Key` |
| POST | `/api/atendente/pedidos/{id}/confirmar` | aceita pedido do QR; vai para `recebido` (ou `pronto`, se nada precisa de preparo). 409 `pedido_ja_confirmado` |
| POST | `/api/atendente/pedidos/{id}/cancelar` | `{motivo}`: cancela todos os itens (recusar pedido falso). 409 `pedido_ja_cancelado` |
| POST | `/api/atendente/itens/{id}/cancelar` | `{motivo}`; cancelar o último item cancela o pedido. 409 `item_ja_cancelado` |
| POST | `/api/atendente/sessoes/{id}/transferir` | `{ponto_id}`: leva a conta inteira (pedidos e chamados). 409 `mesa_ocupada`, `mesmo_ponto`, `ponto_inativo` |
| POST | `/api/atendente/sessoes/juntar` | `{destino_id, origens: [...]}`: pedidos e chamados vão para o destino; as origens ficam `cancelada` e zeradas. 409 `mesma_sessao` |

- Pedido lançado pelo atendente tem `origem: "atendente"`, `criado_por` e não
  passa pela confirmação do primeiro pedido.
- `motivo` é obrigatório (3 a 200 caracteres). Cancelar e operar exige conta
  aberta (409 `sessao_encerrada`). Totais e taxa de serviço são recalculados
  (transferir de balcão para mesa passa a cobrar a taxa).
- Juntar soma pessoas e desconto e leva os pagamentos; se alguma origem pediu a conta, o
  destino fica `conta_solicitada`.

### Caixa (caixa, gerente, dono)

| Método | Caminho | |
|---|---|---|
| GET | `/api/caixa/turnos/atual` | turno aberto **de quem está logado** (ou `null`) com `resumo` e movimentos |
| GET | `/api/caixa/turnos/abertos` | todos os caixas abertos na loja (um por operador) |
| GET | `/api/caixa/turnos?dias=7` · `/api/caixa/turnos/{id}` | turnos recentes / um turno |
| POST | `/api/caixa/turnos` | `{valor_abertura}`: abre o caixa do operador (um por operador; 409 `turno_ja_aberto`) |
| POST | `/api/caixa/turnos/{id}/fechar` | `{valor_contado}`: grava o resumo e a `diferenca` (contado − esperado em dinheiro); o caixa de outro operador só gerente ou dono fecha (403 `turno_de_outro_operador`) |
| POST | `/api/caixa/movimentos` | `{tipo: sangria\|suprimento, valor, motivo}`; sangria acima do dinheiro esperado: 409 `sangria_maior_que_saldo` |
| GET | `/api/caixa/sessoes` | contas abertas (conta pedida primeiro) com `pendente` |
| GET | `/api/caixa/sessoes/{id}` | conta com pedidos, `pagamentos`, `pendente`, `cobrar_taxa` |
| PUT | `/api/caixa/sessoes/{id}/taxa` | `{cobrar_taxa}`: o cliente pode recusar a taxa de serviço |
| PUT | `/api/caixa/sessoes/{id}/desconto` | `{valor, motivo?}` em reais; **só gerente ou dono**; 0 remove |
| GET | `/api/caixa/sessoes/{id}/divisao?pessoas=3` | partes iguais do que falta pagar (centavos que sobram nas primeiras) |
| POST | `/api/caixa/sessoes/{id}/divisao/itens` | `{itens: [...]}`: valor dos itens com a taxa proporcional e uma `descricao` |
| POST | `/api/caixa/sessoes/{id}/pagamentos` | `{metodo, valor, recebido?, descricao?}` → `{pagamento_id, troco, conta}` |
| POST | `/api/caixa/pagamentos/{id}/estornar` | `{motivo}`; **só gerente ou dono**, com a conta aberta. Pagamento de turno já fechado: o fechamento não muda; em dinheiro, a devolução sai do caixa aberto de quem estorna (movimento `estorno`; sem caixa aberto, 409 `turno_fechado`) |
| POST | `/api/caixa/sessoes/{id}/fechar` | fecha se `total_pago >= total` (409 `conta_pendente`) e sem pedido aguardando confirmação (409 `pedido_aguardando`) |
| GET | `/api/caixa/fechadas` | últimas contas fechadas |

- Métodos no balcão: `dinheiro`, `credito`, `debito`, `pix_balcao`, `voucher`,
  `outro`. Cartão e Pix no balcão são só registrados (maquininha e app do
  banco são externos). Pix online do cliente entra na Fase 8.
- Cada operador tem o próprio caixa (turno). Todo pagamento no balcão entra no
  caixa aberto de quem registra (sem caixa aberto, 409 `turno_fechado`) e não pode
  passar do que falta pagar (422 `valor_maior_que_pendente`). Em dinheiro,
  `valor` é o que abate da conta e `troco = recebido − valor`.
- `total_pago` é sempre a soma dos pagamentos `pago`. Recusar a taxa ou dar
  desconto depois de pago, deixando o pago acima do total, é recusado (409
  `pago_maior_que_total`): estorne antes.
- Fechar a conta dá os chamados abertos como atendidos e libera a mesa.
- Resumo do turno: total por método, sangrias, suprimentos e
  `dinheiro_esperado = fundo + dinheiro + suprimentos − sangrias − estornos_dinheiro`.

### Auditoria

Tabela `evento` (append-only: a API não pode alterar nem apagar): `tipo`,
`ref_tabela`, `ref_id`, `usuario_id`, `dados`. Hoje: `pedido.criado`,
`pedido.status`, `pedido.confirmado`, `pedido.cancelado`, `item.cancelado`
(com motivo, item e valor), `sessao.transferida`, `sessao.juntada`,
`chamado.criado`, `chamado.atendido`, `turno.aberto`, `turno.fechado`,
`caixa.sangria`, `caixa.suprimento`, `pagamento.registrado`,
`pagamento.estornado`, `sessao.taxa`, `sessao.desconto`, `sessao.fechada`,
`pix.criado`, `pix.pago`, `pix.cancelado`.

### Pix

Modos por loja (`/admin/pix`): `desligado`, `estatico` (BR Code com a chave
da loja; o caixa confirma à mão) e `psp` (cobrança no PSP: `fake` em
desenvolvimento, `efi` em produção). Credenciais cifradas com Fernet
(`FERNET_KEY`); a API nunca as devolve. Cobrança expira em 10 min; `txid`
de 32 caracteres alfanuméricos (25 no estático).

**Confirmação só pelo PSP**: webhook ou consulta. O navegador não confirma.

| Método | Rota | Quem |
|---|---|---|
| POST | `/publico/{qr}/pagamentos/pix` `{valor?, pedido_id?}` | cliente: total, parte ou pedido antecipado |
| GET | `/publico/{qr}/pagamentos/{id}` | cliente: status |
| POST | `/publico/{qr}/pagamentos/{id}/simular` | só `APP_ENV=dev`, PSP `fake` |
| POST | `/caixa/sessoes/{id}/pagamentos/pix` `{valor}` | caixa: QR na tela (exige turno) |
| POST | `/caixa/pagamentos/{id}/confirmar` | caixa: só Pix estático |
| POST | `/caixa/pagamentos/{id}/consultar` | caixa: consulta o PSP |
| POST | `/caixa/pagamentos/{id}/cancelar` | caixa |
| POST | `/caixa/pagamentos/{id}/simular` | só dev |
| POST | `/webhooks/pix/{psp}/{loja_slug}` | PSP (Efí: `?hmac=` na URL) |
| GET/PUT | `/admin/pix`, POST `/admin/pix/testar` | dono/gerente (Efí: também cadastra o webhook) |
| GET/PUT | `/admin/config` | dono/gerente: configurações gerais |

- O webhook só indica o `txid`; o servidor consulta o PSP e aplica.
  Repetir a notificação não muda nada.
- Worker `conciliar_pix` a cada 2 min: consulta pendentes no PSP e vence o
  Pix estático expirado (o caixa ainda pode confirmá-lo).
- Pagamento antecipado (`exigir_pagamento_antecipado` com Pix ativo): pedido
  pelo QR nasce `aguardando_pagamento`, fica fora da cozinha e vai para
  `recebido` (ou `pronto`, se nada precisa de preparo) quando o Pix é pago.
  Pedido lançado pelo atendente não espera Pix.
- Fechar a conta cancela as cobranças pendentes; estorno de Pix do PSP faz
  a devolução no próprio PSP.
- Evento de tempo real `pagamento.atualizado` (SSE `pagamento`, com
  `pagamento_id` e `status`).

### Relatórios (dono/gerente)

`GET /admin/relatorios?de=AAAA-MM-DD&ate=AAAA-MM-DD` (padrão: últimos 30
dias; máximo um ano; datas no fuso da loja) devolve `resumo` (vendas,
pedidos, ticket médio por conta fechada, tempo médio de preparo, itens
cancelados), `dias`, `horas`, `produtos`, `origem` (QR × atendente ×
balcão), `pagamentos` e `cancelamentos` (com motivo e quem cancelou).
Vendas contam itens não cancelados de pedidos não cancelados.

`GET /admin/relatorios/{dias|horas|produtos|origem|pagamentos|cancelamentos}.csv`:
CSV para Excel (separador `;`, vírgula decimal, UTF-8 com BOM).

### Plataforma (superadmin)

| Método | Rota | |
|---|---|---|
| GET | `/plataforma/lojas` | lojas com uso: pedidos no mês e no anterior, usuários, pontos |
| POST | `/plataforma/lojas` | onboarding: loja + dono + mesas/balcão + cardápio de exemplo |
| GET/PATCH | `/plataforma/lojas/{id}` | editar, plano (`free`/`basico`/`pro`), suspender (`ativo: false`) |

Loja suspensa: a equipe não entra (tokens param na hora) e os QR Codes
respondem "QR não ativo". O superadmin entra sem informar loja.

### Assinatura das lojas

| Método | Rota | |
|---|---|---|
| GET/PUT | `/plataforma/cobranca` | preços por plano, dia de vencimento (1 a 28), tolerância em dias e Pix da plataforma (`desligado`, `estatico` ou `psp`; credenciais cifradas, nunca devolvidas) |
| POST | `/plataforma/cobranca/testar` | confere as credenciais; na Efí cadastra o webhook |
| GET | `/plataforma/faturas?status=&loja_id=` | faturas com nome da loja e se ela está bloqueada |
| POST | `/plataforma/faturas/{id}/pagar` | confirmação manual (idempotente) |
| POST | `/plataforma/faturas/{id}/cancelar` | perdoa a fatura |
| POST | `/plataforma/faturas/gerar` | roda já o job diário (faturas do mês e bloqueios) |
| GET | `/admin/assinatura` | (dono, gerente) plano, valor, bloqueio e faturas da loja |
| POST | `/admin/assinatura/faturas/{id}/pix` | gera (ou reaproveita) o Pix da fatura, válido por 24 h |
| GET | `/admin/assinatura/faturas/{id}` | situação, para acompanhar a confirmação |
| POST | `/webhooks/pix-plataforma/{psp}` | aviso do PSP da plataforma; confirma pela consulta |

Regras:
- O worker gera, todo dia, a fatura do mês para lojas ativas em plano com
  preço maior que zero. O mês em que a loja foi criada não é cobrado.
- Fatura em aberto depois do vencimento mais a tolerância bloqueia os pedidos
  pelo QR (`pedidos_indisponiveis`, 409; `GET /publico/{qr}` traz
  `loja.indisponivel: true`). A equipe continua entrando e lançando pedidos.
- Pagar (Pix confirmado pelo PSP, confirmação manual ou cancelamento) libera
  na hora, se não houver outra fatura atrasada.

### Impressão térmica direta

| Método | Rota | |
|---|---|---|
| GET/POST | `/admin/impressoras` | (dono, gerente) lista e cria; o `POST` devolve o `token` (`rgci_...`) uma única vez, só o hash fica no banco |
| PATCH/DELETE | `/admin/impressoras/{id}` | nome, setores (vazio = todos), colunas (32 a 64), ativo |
| POST | `/admin/impressoras/{id}/token` | gera outro token; o anterior para de funcionar |
| POST | `/painel/pedidos/{id}/reimprimir` | manda o pedido de novo às impressoras térmicas |
| GET | `/impressao/pendentes` | (agente, `Authorization: Bearer rgci_...`) pedidos ainda não impressos nesta impressora, das últimas 6 h, com os itens dos setores dela |
| POST | `/impressao/confirmar` | (agente) `{ "pedidos": [ids], "agente": {...} }` marca como impressos |

`GET /painel/pedidos` traz `impressoras`: quantas impressoras térmicas ativas a
loja tem. Pedidos aguardando confirmação ou pagamento não são impressos.

### NFC-e (dono, gerente)

A nota nasce `pendente` quando a conta fecha (com `emitir_auto`) ou pelo botão do
caixa, e o worker emite a cada minuto. Provedor `fake` autoriza na hora com uma
chave de 44 dígitos de mentira; provedor `apinotas` chama a API de notas por HTTP.

| Método | Rota | |
|---|---|---|
| GET/PUT | `/admin/fiscal` | `ativo`, `provedor` (fake, apinotas), `ambiente` (homologacao, producao), `serie`, `emitir_auto`, `ncm`, `cfop`, `csosn`, `url`, `token` (gravado cifrado; a saída só diz `token_definido`) e `caminhos` |
| GET | `/admin/fiscal/notas` | últimas notas com status, chave, protocolo e link do DANFE |
| POST | `/admin/fiscal/notas/{id}/reemitir` | volta uma nota rejeitada ou com erro para a fila |
| POST | `/admin/fiscal/notas/{id}/cancelar` | `{ "motivo": "..." }` (15 a 255 caracteres) |
| POST | `/caixa/sessoes/{id}/nfce` | (caixa) pede a nota de uma conta fechada |

**Contrato assumido da ApiNotas.** O formato real não estava documentado, então o
adaptador (`api/app/services/fiscal/apinotas.py`) assume o seguinte e deixa os
caminhos configuráveis por loja:

- `POST {url}/nfce` com os dados da nota em JSON; `GET {url}/nfce/{id}`;
  `POST {url}/nfce/{id}/cancelar` com `{ "motivo": "..." }`.
- Cabeçalho `Authorization: Bearer {token}`.
- Resposta com `id`, `status` (autorizada, rejeitada, processando, cancelada ou o
  cStat da SEFAZ: 100, 135, 103, 105), `numero`, `serie`, `chave`, `protocolo`,
  `danfe_url` e `motivo`.

Padrões globais em `APINOTAS_URL` e `APINOTAS_TOKEN`. Se o contrato for outro, só
esse arquivo muda.

### Maquininha (TEF)

Modos por loja: `desligado`, `fake` (aprova na hora, para teste) e `agente` (um
programa no computador do caixa fala com o pinpad). O programa do pinpad
(SiTef, PayGo ou o da adquirente) não faz parte deste repositório; ele só precisa
seguir o contrato abaixo.

| Método | Rota | |
|---|---|---|
| GET/PUT | `/admin/tef` | `modo`, `parcelas_max` (1 a 12) |
| POST | `/admin/tef/token` | gera o token do agente (`rgt_...`), mostrado uma única vez |
| POST | `/caixa/sessoes/{id}/tef` | `{ "metodo": "credito" \| "debito", "valor": "20.00", "parcelas": 1 }` cria a cobrança e devolve a transação e a conta |
| GET | `/caixa/tef/{id}` | o caixa consulta até sair de `pendente`/`processando` |
| POST | `/caixa/tef/{id}/cancelar` | cancela enquanto o agente não respondeu |

Contrato do agente (`Authorization: Bearer rgt_...`):

1. `GET /api/tef/agente/proxima` a cada 1 ou 2 segundos. Devolve
   `{ "transacao": null }` ou a cobrança mais antiga (`id`, `metodo`, `valor`,
   `parcelas`), que passa a `processando`. Cobrança que ninguém pegou em 3 minutos
   é cancelada.
2. O agente passa o valor no pinpad e responde
   `POST /api/tef/agente/{id}/resultado` com
   `{ "aprovada": true, "nsu": "...", "autorizacao": "...", "bandeira": "VISA", "mensagem": "...", "comprovante": "texto" }`.
   Aprovada vira um pagamento de crédito ou débito na conta, com NSU e parcelas na
   descrição; negada fica com a mensagem para o caixa.

Pagamento passado em outra maquininha continua sendo só registrado, como antes.

### Painel de senhas na TV

| Método | Rota | |
|---|---|---|
| GET/PUT | `/admin/senhas` | `ativo`, `tipos` (balcao, totem, mesa, online, ifood), `mostrar_nome`, `pronto_min`, `falar`; a saída traz `link` |
| POST | `/admin/senhas/link` | troca o link (a TV antiga para de funcionar) |
| GET | `/publico/senhas/{token}` | sem login: `preparando` e `prontos` com número e primeiro nome, cores e logo da loja |

A tela fica em `/senhas/{token}` e chama o número em voz alta depois do primeiro toque.

### Aviso por WhatsApp

| Método | Rota | |
|---|---|---|
| GET/PUT | `/admin/whatsapp` | `provedor` (desligado, fake, evolution), `url`, `instancia`, `apikey` (cifrada), `avisar_pronto`, `texto_retirada`, `texto_entrega` |
| POST | `/admin/whatsapp/testar` | `{ "telefone": "..." }` manda uma mensagem de teste |
| GET | `/admin/whatsapp/mensagens` | as últimas mensagens e o status de cada uma |

Quando um pedido online com telefone fica pronto, a mensagem entra numa fila na
mesma transação e o worker envia (com novas tentativas). O provedor `evolution`
usa `POST {url}/message/sendText/{instancia}` com o cabeçalho `apikey`, como a
Evolution API; não foi testado contra um servidor real.

### Promoções, cupons e combos (dono, gerente)

| Método | Rota | |
|---|---|---|
| CRUD | `/admin/promocoes` | `nome`, `tipo` (percentual, preco_fixo), `valor`, `produtos`, `categorias`, `horario` (`inicio`, `fim`, `dias` 0 = segunda), `valida_de`, `valida_ate`, `ativo` |
| CRUD | `/admin/cupons` | `codigo`, `tipo` (percentual, valor), `valor`, `pedido_minimo`, `valido_ate`, `limite_usos`, `ativo`; a saída traz `usos` |
| GET | `/admin/combos` | produtos que são combos, com as partes |
| GET/PUT | `/admin/produtos/{id}/combo` | `{ "itens": [{ "produto_id": "...", "quantidade": "1" }] }`; lista vazia desfaz o combo |
| POST/DELETE | `/caixa/sessoes/{id}/cupom` | o caixa aplica ou tira o cupom da conta |
| POST | `/publico/{qr_token}/cupom` | o cliente aplica (`{ "codigo": "..." }`) ou tira (`{ "codigo": null }`), com `X-Sessao` |

No cardápio público, produto em promoção traz `preco_promocional` e `promocao` (o
nome); `preco` continua sendo o preço cheio.
O servidor aplica a promoção vigente na hora do pedido. Combo fica indisponível
quando alguma parte está indisponível, a cozinha vê as partes e o estoque baixa
cada uma.

### Avaliação depois da conta

| Método | Rota | |
|---|---|---|
| POST | `/publico/{qr_token}/avaliacao` | `{ "sessao_id": "...", "nota": 1..5, "comentario": "..." }`, uma por conta, até 12 h depois de fechar |
| GET | `/admin/avaliacoes` | `?de&ate&nota&limite`: resumo (`total`, `media`, `por_nota`) e a lista |

### Filiais

Uma rede junta lojas do mesmo dono. Cada loja continua isolada (RLS); só o dono
vê a rede.

| Método | Rota | |
|---|---|---|
| GET | `/admin/rede` | (dono) a rede e as lojas; 404 `sem_rede` quando a loja não está em uma |
| GET | `/admin/rede/relatorio` | `?de&ate`: vendas, pedidos, ticket médio e cancelamentos por loja e somados |
| POST | `/admin/rede/entrar/{loja_id}` | troca de loja sem novo login (exige um dono com o mesmo e-mail na outra loja) |
| CRUD | `/plataforma/redes` | (superadmin) cria a rede e define as lojas (`PUT /plataforma/redes/{id}/lojas`) |

### Pedidos do iFood

| Método | Rota | |
|---|---|---|
| GET/PUT | `/admin/ifood` | `provedor` (desligado, fake, api), `merchant_id`, `client_id`, `client_secret` (cifrado), `confirmar_auto` |
| GET | `/admin/ifood/pedidos` | os últimos pedidos recebidos |
| POST | `/admin/ifood/simular` | (provedor fake) cria um pedido de teste que chega pelo mesmo caminho de um real |

O worker consulta os eventos a cada 30 segundos, cria o pedido no ponto "iFood"
(vai para a cozinha e para a TV), confirma no iFood quando `confirmar_auto` está
ligado e avisa "pronto" quando a cozinha marca. O item é achado pelo código PDV
(`codigo` do produto = `externalCode` no iFood) ou pelo nome. Credenciais globais
do aplicativo em `IFOOD_CLIENT_ID` e `IFOOD_CLIENT_SECRET`.

O provedor `api` segue a Merchant API v1.0 (`/authentication/v1.0/oauth/token`,
`/order/v1.0/events:polling`, `/order/v1.0/events/acknowledgment`,
`/order/v1.0/orders/{id}` e as ações `confirm`, `readyToPickup`, `dispatch`), mas
não foi testado contra o iFood: precisa de credenciais de homologação.

### Reserva de mesa

O cliente reserva pelo link `/r/<slug>` (sem login) e acompanha em
`/reserva/<token>`. A equipe vê e confirma em `/atendente/reservas`; perto do
horário a mesa reservada aparece como `situacao: "reservada"` em
`/atendente/mesas`, com `reserva {id, nome, pessoas, inicio, status}`.

| Método | Rota | |
|---|---|---|
| GET/PUT | `/admin/reservas/config` | `ativo`, `confirmacao` (manual, automatica), `antecedencia_min`, `dias_max`, `max_pessoas`, `duracao_min`, `aviso_min` (quanto antes a mesa aparece reservada), `tolerancia_min`; devolve também o `link` |
| GET | `/publico/lojas/{slug}/reservas` | dados para a tela do link (inclui `fuso`). Erro `reservas_desligadas` (404) |
| POST | `/publico/lojas/{slug}/reservas` | `{nome, telefone, pessoas, inicio, observacao?}`; `inicio` sem fuso é lido no fuso da loja. Devolve o `token` e o telefone mascarado. Limite por IP |
| GET | `/publico/reservas/{token}` | a própria reserva |
| POST | `/publico/reservas/{token}/cancelar` | cancela (409 se já não puder) |
| GET | `/atendente/reservas?dia=` | `{dia, ativo, reservas}` do dia (no fuso da loja) |
| POST | `/atendente/reservas` | `{nome, telefone, pessoas, inicio, duracao_min?, ponto_id?, observacao?}`; já nasce confirmada |
| PATCH | `/atendente/reservas/{id}` | `status` (pendente → confirmada/cancelada/chegou; confirmada → chegou/cancelada/nao_veio/pendente; nao_veio → confirmada), `ponto_id`, `inicio`, `pessoas`, `observacao`. Mesa já reservada no horário: `mesa_reservada` (409) |

### Garçom da mesa e gorjeta

`GET /atendente/garcons` lista quem pode atender. `PUT
/atendente/sessoes/{id}/garcom` com `{usuario_id}` (ou `null`) define quem
atende a mesa: o atendente só pode assumir para si ou soltar a que é dele;
caixa, gerente e dono passam para qualquer um. A sessão mostra `garcom` no
resumo e `garcom {id, nome}` no detalhe. O relatório (`/admin/relatorios`)
ganha `garcons`: por garçom, contas fechadas, vendas e taxa de serviço
recebida, para o acerto da gorjeta (também no CSV).

### Entregadores (motoboy)

| Método | Rota | |
|---|---|---|
| GET/POST | `/admin/entregadores` | `{nome, telefone?, taxa_padrao?, ativo}`; o caixa também lê a lista |
| PUT | `/admin/entregadores/{id}` | edita |
| GET | `/caixa/entregas?dia=` | `{dia, sem_entregador, entregas}`: pedidos de entrega do dia ainda sem motoboy e os já passados |
| POST | `/caixa/entregas` | `{sessao_id, entregador_id, taxa?}` (sem `taxa`, usa a taxa padrão do entregador) |
| POST | `/caixa/entregas/{id}/status` | `{status: saiu, entregue, cancelada}` |
| GET | `/caixa/entregas/acerto?dia=` | por entregador: `entregas`, `total`, `a_acertar`, `acertado` |
| POST | `/caixa/entregas/acerto` | `{entregador_id, dia}`: marca as entregas entregues do dia como acertadas |

O relatório ganha `entregadores` (entregas e taxas no período).

### Cupom de aniversário

`GET/PUT /admin/fidelidade/aniversario`: `{ativo, tipo (percentual, valor),
valor, pedido_minimo, texto}`. O texto aceita `{nome}`, `{loja}`, `{cupom}`,
`{desconto}` e `{validade}`. O cliente informa a data de nascimento ao entrar na
fidelidade (`nascimento` no cadastro público; `aniversario: true` em
`/publico/.../fidelidade` mostra o campo). O worker roda duas vezes por dia e
gera, para quem faz aniversário no mês, um cupom pessoal de uso único que vale
até o fim do mês, e põe o aviso na fila do WhatsApp quando a loja tem WhatsApp
ligado. Ao ligar, o PUT já gera os do mês corrente e devolve `cupons_gerados`.

### Cardápio em inglês e espanhol

| Método | Rota | |
|---|---|---|
| GET/PUT | `/admin/idiomas` | `{ativos: ["en", "es"], boas_vindas: {en, es}}` |
| GET | `/admin/traducoes` | categorias, produtos, grupos e opções com `nome`, `descricao`, `en {nome, descricao}` e `es {...}` |
| PUT | `/admin/traducoes` | `{itens: [{tipo, id, en?, es?}]}`; grava só os itens enviados |

O cardápio público aceita `?idioma=en` ou `?idioma=es` e troca nome e descrição
onde houver tradução (o que faltar fica em português). A loja pública informa
`idiomas` e `boas_vindas_idiomas`. Só o conteúdo do cardápio é traduzido; os
botões da tela seguem em português.

### Fornecedores, contas a pagar e sugestão de compra (dono, gerente)

| Método | Rota | |
|---|---|---|
| GET/POST | `/admin/fornecedores` | `{nome, documento? (CPF/CNPJ), telefone?, email?, observacao?, ativo}`. Erro `nome_em_uso` (409) |
| PUT | `/admin/fornecedores/{id}` | edita |
| POST | `/admin/compras` | `{fornecedor_id?, documento?, itens: [{insumo_id, quantidade, custo}], vencimento?, pago, forma_pagamento?, observacao?}`. Dá entrada no estoque (custo médio atualizado) e, se não estiver paga, cria a conta a pagar. Devolve `{conta, insumos}` |
| GET | `/admin/contas-pagar?status=` | `aberta`, `paga`, `cancelada` ou `vencidas`; devolve `{contas, totais {em_aberto, vencido, proximos_7_dias}}` |
| POST | `/admin/contas-pagar` | conta avulsa (aluguel, luz) |
| POST | `/admin/contas-pagar/{id}/pagar` | `{forma_pagamento?}` |
| POST | `/admin/contas-pagar/{id}/cancelar` | cancela |
| GET | `/admin/estoque/sugestao-compra?semanas=4&dias=7` | por insumo: consumo médio por dia nas últimas `semanas`, saldo, quanto comprar para durar `dias` (respeitando o mínimo), último custo e fornecedor |
| GET | `/admin/estoque/sugestao-compra.csv` | o mesmo em CSV |

### Cartão online

O cliente paga com cartão no pedido online e na conta da mesa, num checkout do
provedor. A loja configura em `/admin/cartao` (`ativo`, `psp`: `fake` ou
`mercadopago`, `credenciais {access_token, segredo_webhook}` cifradas; o GET só
diz se estão preenchidas) e testa com `POST /admin/cartao/testar`. No pedido
online, `cartao: true` em `/admin/online` liga o cartão como forma antecipada
(`aceita_pix` e `aceita_cartao` na loja pública).

| Método | Rota | |
|---|---|---|
| POST | `/publico/{qr}/pagamentos/cartao` | `{pedido_id?}` (sem pedido, paga o que falta da conta). Devolve `{id, valor, status, checkout_url, expira_em, ...}`; o cliente vai para `checkout_url` e volta em `/m/{qr}?pagamento=` ou `/p/{slug}?pagamento=`. Erro `cartao_desligado` (409) |
| GET | `/publico/{qr}/pagamentos/{id}` | situação (`pendente`, `pago`, `expirado`, `estornado`, `falhou`); com provedor real consulta o provedor no máximo a cada 15 s |
| POST | `/publico/{qr}/pagamentos/{id}/simular` | `{aprovar}`; só em dev com o provedor `fake` |
| POST | `/webhooks/cartao/{psp}/{slug}` | aviso do provedor; o servidor sempre confirma consultando o provedor. No Mercado Pago a assinatura `x-signature` é conferida com o `segredo_webhook` |

O worker concilia os pagamentos pendentes a cada dois minutos. Pago, o pedido online
vai para a cozinha e o valor entra na conta como os outros pagamentos. O
adaptador do Mercado Pago (Checkout Pro) foi escrito pela documentação pública
e testado só com HTTP simulado: precisa de credenciais de teste para validar.

### Lista de espera

O cliente entra na fila pelo QR da porta (`/f/<slug>`, sem login) e acompanha a
posição em `/fila/<token>`. A equipe vê a fila em `/atendente/fila`; quando uma
mesa fica livre, os aparelhos da equipe recebem o evento `fila.mesa_livre` com o
próximo grupo que cabe nela. Ao chamar, o aviso "sua mesa está pronta" entra na
fila do WhatsApp (destino `fila_espera`) se a loja tiver WhatsApp ligado.

| Método | Rota | |
|---|---|---|
| GET/PUT | `/admin/fila/config` | `ativo`, `max_pessoas`, `max_aguardando` (0 = sem limite), `minutos_por_grupo`, `tolerancia_min`, `texto_chamada` ({nome}, {loja}, {mesa}); devolve também o `link` |
| GET | `/publico/lojas/{slug}/fila` | dados da tela: tamanho da fila e espera estimada. Erro `fila_desligada` (404) |
| POST | `/publico/lojas/{slug}/fila` | `{nome, telefone, pessoas, observacao?}`; devolve o `token`. Limite por IP; o mesmo telefone não entra duas vezes |
| GET | `/publico/fila/{token}` | posição, espera estimada e se já foi chamado |
| POST | `/publico/fila/{token}/desistir` | sai da fila |
| GET/POST | `/atendente/fila` | lista do dia; põe alguém na fila (`{nome, telefone?, pessoas, observacao?}`) |
| PATCH | `/atendente/fila/{id}` | `{status: aguardando, chamado, sentou, desistiu, nao_veio, ponto_id?}` |

O worker marca como `nao_veio` quem foi chamado e passou da tolerância.

### Alérgenos e restrições

Produto ganha `alergenos`: lista com `gluten`, `lactose`, `leite`, `ovo`,
`soja`, `amendoim`, `castanhas`, `peixe`, `crustaceos`, `gergelim`, `vegano`,
`vegetariano`, `sem_acucar` e `picante` (no POST/PATCH de `/admin/produtos`). O
cardápio público devolve o campo; a tela do cliente mostra o que cada produto
contém e tem filtros "Sem glúten", "Sem lactose", "Vegetariano" e "Vegano" que
escondem o que não serve. A informação é a que a loja cadastrou.

### Balança por quilo

O agente local lê a balança pela porta serial (`--balanca COM3` ou
`/dev/ttyUSB0`, protocolo Toledo/Filizola com STX/ETX) e manda cada leitura em
`POST /impressao/balanca` (`{peso_kg, estavel, balanca}`, autenticado pelo token
da impressora). A leitura vale 8 segundos. Ao lançar um produto vendido por kg,
atendente e caixa tocam em "Ler balança" e a tela chama `GET /atendente/balanca`:
peso estável vira a quantidade; sem leitura recente, erro `balanca_sem_leitura`
(404); com o peso ainda mexendo, `peso_instavel` (409); balança vazia,
`peso_zero` (409). `--balanca-teste 0.512` manda um peso fixo, para testar sem
balança.

### Etiquetas de produção

Produto ganha `validade_horas` (validade depois de preparado). A cozinha abre
`/etiquetas` no painel, escolhe o produto, um insumo ou escreve o nome, e a
etiqueta sai com nome, preparo, validade, conservação, lote e quem fez.

| Método | Rota | |
|---|---|---|
| GET | `/painel/etiquetas` | últimas etiquetas, impressoras e `produtos` com `validade_horas` |
| POST | `/painel/etiquetas` | `{produto_id? \| insumo_id? \| nome?, preparado_em?, validade_horas?, conservacao?, lote?, copias, impressora_id?, no_navegador}`. Com `no_navegador` a etiqueta já nasce impressa (a tela imprime) |
| POST | `/painel/etiquetas/{id}/reimprimir` | volta para a fila do agente |
| GET | `/impressao/etiquetas` | (agente) etiquetas pendentes desta impressora |
| POST | `/impressao/etiquetas/confirmar` | (agente) `{etiquetas: [ids]}` |

### Validade e lotes no estoque

A entrada de estoque (e a compra) aceita `validade` e `lote` por item: com
validade, nasce um lote. Baixa por venda, perda e contagem consome primeiro o
lote que vence antes. O saldo do insumo continua sendo a soma do estoque.

| Método | Rota | |
|---|---|---|
| GET | `/admin/estoque/validades` | `{aviso_validade_dias, lotes}`: lotes vencidos ou que vencem dentro do aviso |
| PUT | `/admin/estoque/validades/config` | `{aviso_validade_dias}` (padrão 3) |
| GET | `/admin/estoque/insumos/{id}/lotes` | lotes com saldo do insumo |
| POST | `/admin/estoque/lotes/{id}/descartar` | joga fora o que sobrou do lote (vira perda) |

Uma vez por dia o worker manda a lista pelo Telegram, se a loja ligou
`avisar_validade`.

### Vale-presente

Venda online em `/v/<slug>`: o comprador escolhe o valor, paga por Pix e recebe
o link `/vale/<token>` com o código (`XXXX-XXXX-XXXX`) para mandar a quem vai
ganhar. Com PSP, o vale ativa sozinho quando o Pix é confirmado (webhook ou
conciliação, nunca pelo navegador); com Pix estático, a loja confirma no admin.
O caixa também vende no balcão. O código paga a conta toda ou em parte, e o que
sobra fica no vale. Estornar o pagamento devolve o saldo.

| Método | Rota | |
|---|---|---|
| GET/PUT | `/admin/vales/config` | `ativo`, `valores` sugeridos, `valor_min`, `valor_max`, `validade_meses` |
| GET/POST | `/admin/vales` | lista; venda no balcão `{valor, forma_pagamento, comprador_nome, ...}` (dinheiro entra na gaveta) |
| GET | `/admin/vales/{id}/movimentos` | extrato do vale |
| POST | `/admin/vales/{id}/confirmar` | confirma o Pix estático |
| POST | `/admin/vales/{id}/cancelar` | `{motivo}`; o saldo deixa de valer. Pix online pago e nunca usado é devolvido pelo PSP |
| GET/POST | `/publico/lojas/{slug}/vales` | dados da tela; compra `{valor, comprador_nome, comprador_telefone, presenteado_nome?, mensagem?}` devolve o Pix e o `token` |
| GET | `/publico/vales/{token}` | situação, saldo e o código (só depois de pago) |
| GET | `/caixa/vales/{codigo}` | saldo antes de usar |
| POST | `/caixa/sessoes/{id}/vale` | `{codigo, valor?}` (sem valor, usa o que der); devolve `valor` e `saldo_restante` |

O pagamento entra com o método `vale_presente` (na NFC-e, tPag 05). O worker
concilia os Pix pendentes e expira vales vencidos.

### Comissão por garçom

`comissao_pct` em `/admin/config` é o percentual padrão; cada usuário pode ter o
seu em `comissao_percentual` (`/admin/usuarios`, vazio usa o padrão). O
relatório ganha `comissoes`: por garçom, contas fechadas, consumo (sem a taxa
de serviço), percentual e comissão, também em CSV. A gorjeta (`garcons`) segue à
parte.

### Consulta pelo Telegram

O dono cria um bot no @BotFather e cola o token em `/admin/integracoes/telegram`.

| Método | Rota | |
|---|---|---|
| GET/PUT | `/admin/integracoes/telegram` | `provedor` (desligado, fake, api), `token` (cifrado; vazio mantém), `autorizados` (ids de chat), `avisar_validade` |
| POST | `/admin/integracoes/telegram/testar` | confere o token (`getMe`) |
| POST | `/admin/integracoes/telegram/simular` | (provedor fake) `{chat_id, texto}` devolve a resposta que o bot daria |

Comandos: `/vendas` (hoje), `/caixa` (turnos abertos), `/estoque` (abaixo do
mínimo e validades), `/id` e `/ajuda`. Só os ids autorizados recebem dados; para
os outros o bot só diz o id, para o dono autorizar. O bot só lê, nunca muda
nada. O worker busca mensagens com `getUpdates` a cada 5 segundos, sem webhook.

### Rastreio da entrega

Ao passar um pedido para o entregador (`POST /caixa/entregas`), nascem dois
links, que o caixa copia: `/acompanhar/<token>` para o cliente e
`/entregador/<token>` para o motoboy. Reatribuir gera um novo link de
entregador e invalida o anterior.

| Método | Rota | |
|---|---|---|
| GET | `/publico/rastreio/{token}` | status, horários e, a caminho, a última posição (se tiver menos de 10 minutos) |
| GET | `/publico/entregador/{token}` | endereço, itens, valor a cobrar |
| POST | `/publico/entregador/{token}/saiu` | marca que saiu (com WhatsApp ligado, o cliente recebe o link) |
| POST | `/publico/entregador/{token}/entregue` | marca entregue |
| POST | `/publico/entregador/{token}/posicao` | `{lat, lng, precisao_m?}`; só enquanto a entrega anda |

Só a última posição fica guardada, e é apagada ao entregar ou cancelar. A tela
do cliente pela mesa (`/m/<qr>`) também mostra `rastreio_url`.

### Rappi, 99Food e aiqfome

No mesmo molde do iFood: o worker busca pedidos novos a cada 30 segundos, cria
o pedido no ponto do app (vai para a cozinha e para a TV), confirma no app com
`confirmar_auto` e avisa "pronto" quando a cozinha marca. O pagamento entra
como `app_delivery` (pago no app, fora da gaveta; na NFC-e, tPag 99). Os
relatórios mostram a origem de cada app.

| Método | Rota | |
|---|---|---|
| GET | `/admin/integracoes/delivery` | config dos três apps |
| PUT | `/admin/integracoes/delivery/{app}` | `app`: `rappi`, `99food` ou `aiqfome`; `{provedor, loja_externa, client_id, client_secret, confirmar_auto}` |
| GET | `/admin/integracoes/delivery/pedidos` | últimos pedidos recebidos |
| POST | `/admin/integracoes/delivery/{app}/simular` | (provedor fake) cria um pedido de teste |

Os contratos do provedor `api` (rotas, campos e autenticação) foram escritos a
partir de documentação pública e de suposições, e nunca foram testados contra
os apps: precisam de conta de parceiro e ajuste antes de usar em produção.

### Custo e margem por produto (dono, gerente)

O custo de cada produto é a soma, na ficha técnica, de quantidade × último
custo de cada insumo. Sem ficha, ou com insumo sem custo, o produto aparece
marcado e a margem fica vazia. O CMV do período usa o custo de hoje sobre o
que foi vendido (com o custo das opções de adicional escolhidas). A receita do
rodízio entra no total.

| Método | Rota | |
|---|---|---|
| GET | `/admin/margem?de=&ate=` | `{itens: [{produto, preco, custo, margem, margem_pct, cmv_pct, vendidos, receita, cmv, lucro_bruto}], totais}` |
| GET | `/admin/margem.csv?de=&ate=` | o mesmo em CSV |

### Importar XML da NF-e de compra (dono, gerente)

O XML da nota do fornecedor vira entrada de estoque e contas a pagar. A
prévia não grava nada: acha o fornecedor pelo CNPJ e sugere o insumo de cada
item (o de-para salvo da última nota desse fornecedor ou o insumo com o mesmo
nome). Na importação, cada item ligado a um insumo entra com quantidade × fator
(ex.: 1 caixa = 50 un) e custo do item com frete, seguro, outras despesas, IPI
e ST, menos desconto. Cada duplicata vira uma conta a pagar (sem duplicata,
uma conta com o total da nota, vencendo hoje). Fornecedor novo é cadastrado. A
chave de acesso impede importar a mesma nota duas vezes. XML com DOCTYPE é
recusado e o arquivo não é guardado (só o resumo em `nota_compra`).

| Método | Rota | |
|---|---|---|
| POST | `/admin/compras/xml/previa` | `{xml}` → fornecedor, itens com sugestão, duplicatas, `ja_importada`, `outro_destinatario` |
| POST | `/admin/compras/xml` | `{xml, itens: [{numero, insumo_id \| null, fator}], pago, forma_pagamento}` |
| GET | `/admin/compras/notas` | últimas notas importadas |

### Conferência de cartões e repasses (dono, gerente)

Compara o que deveria cair na conta (vendas em crédito, débito, voucher,
cartão online, iFood e outros apps, menos a taxa, na data do prazo) com o que
caiu (lançado à mão ou importado do CSV do extrato). Diferença de até R$ 0,05
conta como conferido. Crédito parcelado entra pelo prazo informado.

| Método | Rota | |
|---|---|---|
| GET/PUT | `/admin/conferencia/taxas` | `{credito: {taxa_pct, prazo_dias}, debito, voucher, cartao_online, ifood, app_delivery}` |
| GET | `/admin/conferencia?de=&ate=` | por dia previsto e forma: bruto, taxa, líquido previsto, recebido, diferença; totais e repasses lançados |
| GET | `/admin/conferencia.csv` | o mesmo em CSV |
| POST | `/admin/conferencia/repasses` | `{data, origem, valor, descricao?}` (valor negativo para estorno ou ajuste) |
| POST | `/admin/conferencia/repasses/csv` | `{csv, origem?}`: colunas data; valor; forma; descrição. Aceita `;` ou `,`, dd/mm/aaaa ou aaaa-mm-dd, 1.234,56 ou 1234.56 |
| DELETE | `/admin/conferencia/repasses/{id}` | apaga um lançamento errado |

### Couvert artístico e consumação mínima

Configurados em `/admin/config` (`couvert_valor` e `consumacao_minima_valor`,
por pessoa; 0 desliga). Só valem em mesa e só depois que há consumo. As pessoas
vêm do campo "Pessoas" da conta (ou do rodízio; sem nada, conta 1). A
consumação mínima completa o que faltar até o mínimo × pessoas (o rodízio conta
como consumo). A taxa de serviço não incide sobre couvert nem complemento. Na
NFC-e, os dois entram como "outras despesas".

| Método | Rota | |
|---|---|---|
| PUT | `/caixa/sessoes/{id}/couvert` | `{cobrar_couvert}`: tira (ou volta) o couvert da conta |
| PATCH | `/atendente/sessoes/{id}` | `{pessoas}` recalcula couvert e consumação |

A conta (`sessao`) traz `couvert`, `cobrar_couvert`, `consumacao_complemento` e
`rodizio`.

### Rodízio

Preço por pessoa (adulto e, opcional, criança). As categorias marcadas no
rodízio saem a R$ 0 enquanto a mesa está nele (os adicionais continuam
cobrados) e o item fica com `rodizio: true`. O valor (pessoas × preço) fica
gravado na conta quando a mesa entra no rodízio: mudar o preço depois só vale
para as próximas mesas. Só em mesa. Para tirar do rodízio, não pode haver item
lançado como rodízio. Juntar mesas soma pessoas e valor (rodízios diferentes
não juntam). A taxa de serviço incide sobre o rodízio; na NFC-e ele entra como
item.

| Método | Rota | |
|---|---|---|
| GET/POST | `/admin/rodizios` | `{nome, preco_adulto, preco_crianca?, categorias: [ids], ativo}` |
| PUT | `/admin/rodizios/{id}` | editar |
| GET | `/atendente/rodizios` | rodízios ligados |
| POST | `/atendente/pontos/{ponto_id}/rodizio` | `{rodizio_id, adultos, criancas}`: abre a conta se preciso |
| PUT | `/atendente/sessoes/{id}/rodizio` | muda pessoas ou, com `rodizio_id: null`, tira do rodízio |

### Previsão de vendas (dono, gerente)

Quanto produzir num dia: média das últimas N semanas no mesmo dia da semana,
contando só os dias em que a loja vendeu, mais uma folga. Com a ficha técnica,
soma os insumos dessa produção e o que falta no estoque.

| Método | Rota | |
|---|---|---|
| GET | `/admin/previsao?data=&semanas=8&margem_pct=10` | padrão: amanhã; `{itens: [{produto, media, minimo, maximo, ultimo, sugerido}], insumos}` |
| GET | `/admin/previsao.csv` | o mesmo em CSV |

### Indique um amigo

Com `indicacao_bonus` (R$) maior que zero em `/admin/fidelidade`, cada cliente
da fidelidade tem um código de 6 letras e números (aparece na conta). Quem entra
na fidelidade pela primeira vez pode informar o código de um amigo
(`codigo_indicacao` em `POST /publico/{qr}/fidelidade`). Quando o indicado
fecha a primeira conta com consumo, quem indicou ganha o bônus em cashback
(movimento `indicacao`), uma vez só por indicado. Código de cliente antigo é
ignorado; código que não existe dá `codigo_indicacao_invalido`.

### Avaliação no Google

Em `/admin/config`: `google_avaliacao_url` (só links do Google, como
`https://g.page/r/.../review` ou do Google Maps) e
`google_avaliacao_nota_minima` (padrão 5). Depois de uma avaliação com nota a
partir do mínimo, `POST /publico/{qr}/avaliacao` devolve `google_url` e a tela
do cliente mostra o botão "Avaliar no Google".

### Ponto dos funcionários

Cada pessoa logada marca o próprio ponto; a marcação alterna entre entrada e
saída (entrada aberta há mais de 16 h é tratada como esquecida). Toque duplo em
menos de 1 minuto é recusado, e a tela manda o tipo que mostrava para não marcar
o contrário. O gerente lança ajuste (com motivo) ou cancela uma marcação (com
motivo); nada é apagado. As horas contam no dia em que o turno começou.
**Controle interno da loja:** não é o REP-P certificado da Portaria 671/2021 do
MTE, exigido para quem é obrigado a ter controle eletrônico de ponto.

| Método | Rota | |
|---|---|---|
| GET | `/ponto` | situação de hoje (qualquer perfil da loja) |
| POST | `/ponto` | `{tipo?}` marca agora |
| GET | `/admin/ponto?de=&ate=&usuario_id=` | horas por pessoa e dia, pendências e registros |
| GET | `/admin/ponto.csv` | o mesmo em CSV |
| POST | `/admin/ponto/ajustes` | `{usuario_id, tipo, registrado_em, motivo}` |
| POST | `/admin/ponto/{id}/cancelar` | `{motivo}` |

## Operação do dia e cardápio em lote

| Método | Caminho | Quem | |
|---|---|---|---|
| GET | `/api/painel/produtos` | equipe | produtos com `disponivel`, `volta_em`, `por_estoque` |
| PUT | `/api/painel/produtos/{id}/disponibilidade` | equipe | `{disponivel, so_hoje}`; `so_hoje` volta sozinho às 5h (fuso da loja) |
| GET/PUT | `/api/painel/pausa` | equipe | `{minutos}` de 0 a 240; 0 retoma. Segura QR e online (409 `pedidos_pausados`); a equipe continua lançando |
| GET | `/api/admin/hoje` | gerente, dono | vendas do dia, mesmo dia da semana passada até a mesma hora, `meta_dia`, contas abertas, cozinha, esgotados, estoque baixo |
| GET | `/api/admin/historico?de&ate&grupo&usuario_id&pagina` | gerente, dono | ações da auditoria em português, 50 por página (padrão: 7 dias, `grupo=importantes`) |
| GET | `/api/admin/historico.csv` | gerente, dono | o mesmo filtro, até 5000 linhas |
| POST | `/api/admin/produtos/reajuste` | gerente, dono | `{categoria_ids, tipo: pct\|valor, valor, arredondamento, aplicar}`; sem `aplicar` é só a prévia |
| POST | `/api/admin/produtos/{id}/duplicar` | gerente, dono | copia foto, adicionais, sugestões, ficha técnica e combo; nasce esgotado |
| GET | `/api/admin/cardapio.csv` | gerente, dono | cardápio em planilha |
| POST | `/api/admin/cardapio/importar?aplicar=` | gerente, dono | CSV (`arquivo`, até 2 MB e 2000 linhas); sem `aplicar` é só a prévia |

- Planilha: colunas `categoria`, `nome` e `preco` obrigatórias; `descricao`,
  `unidade`, `setor`, `codigo`, `disponivel` e `destaque` opcionais (célula
  vazia mantém o valor). O produto é achado pelo código ou por categoria e
  nome. Nunca apaga produto; com qualquer erro, nada é gravado.
- Tempo de preparo (`mostrar_tempo_preparo`, desligado por padrão): mediana
  dos pedidos prontos nas últimas 3 h (ou 14 dias), em `loja.tempo_preparo_min`
  de `GET /publico/{qr}`. Com menos de 5 pedidos, ou acima de 90 min, vem `null`.
- Mudança de preço (tela, reajuste ou planilha) e produto excluído entram na
  auditoria: `produto.preco`, `produto.excluido`, `cardapio.importado`.

## Horários especiais, limite por dia e resultado

- `PUT /api/admin/config` aceita `horarios_extras` (até 14 janelas
  `{inicio, fim, dias}`, somadas a `horario_funcionamento`) e `dias_especiais`
  (até 100: `{data, fechado, inicio, fim, motivo}`), que valem no lugar do
  horário normal naquela data. Uma janela que passa da meia-noite pertence ao
  dia em que começou. Reservas pelo link seguem as mesmas regras.
- `GET /publico/{qr}`: `loja.abre_em` (próxima abertura, só com a loja fechada)
  e `loja.aviso_dia` (motivo do dia especial de hoje).
- Produto: `limite_dia` (1 a 99999; `null` = sem limite) e
  `observacoes_rapidas` (até 8 textos de 40 caracteres). No cardápio, produto com
  limite traz `restam`; no zero, vem com `disponivel: false`. Passar do limite
  devolve 409 `itens_invalidos` com o item `limite_do_dia`. Vale também para o
  pedido lançado pela equipe. Item cancelado devolve a vaga, e a parte de um
  combo conta.
- `GET /api/admin/relatorios` traz `anterior`: o mesmo resumo do período de
  igual duração que termina na véspera.
- `GET /api/admin/resultado?de&ate` (gerente, dono): contas fechadas menos taxas
  de cartão e apps, CMV, taxa de serviço, comissões, entregadores e contas a
  pagar com vencimento no período. Nota de compra de insumos não entra nas
  contas, porque já está no CMV. É uma estimativa gerencial.

## Pedido agendado, ambientes, reabrir conta, clientes e aparelhos

- `PUT /api/admin/online` aceita `agendamento` e `agendamento_dias` (0 a 14; 0 =
  só hoje). `GET /publico/{qr}/agendamento?modalidade=retirada|entrega` devolve
  `[{data, horarios: [ISO]}]`, de 30 em 30 min, só com a loja aberta na hora
  marcada e na hora de começar o preparo. Em `POST /publico/{qr}/pedidos`,
  `entrega.agendado_para` recebe um desses horários (senão, 409
  `horario_indisponivel`) e vale também com a loja fechada ou pausada. A conta
  guarda `agendado_para` e `preparar_em`; até `preparar_em` o painel mostra o
  pedido em “Agendados” e a impressora térmica não o recebe. O estoque e o
  limite por dia contam no dia em que o pedido foi feito, e o preço é o da hora
  do envio.
- `ambiente` (até 40 caracteres) em `/admin/pontos`, no lote e em
  `GET /atendente/mesas`. Texto vazio tira o ambiente.
- `POST /caixa/sessoes/{id}/reabrir` `{motivo}` (gerente, dono): só conta fechada
  no expediente do caixa aberto agora, com a mesa livre e sem NFC-e enviada.
  Pagamentos ficam; cashback e uso do cupom são desfeitos e voltam no novo
  fechamento. Se o cliente já gastou o cashback, 409 `cashback_usado`. Entra no
  histórico como `sessao.reaberta`.
- `GET /admin/fidelidade/clientes` traz `visitas`, `gasto` e `ultima_visita_em`, e
  aceita `filtro=frequentes` (3 ou mais visitas em 90 dias) ou `sumidos` (2 ou
  mais visitas, nenhuma há 30 dias). `GET .../clientes.csv` exporta a lista.
- `GET /auth/aparelhos` lista os acessos do próprio usuário (navegador e sistema,
  sem IP). `DELETE /auth/aparelhos/{id}` encerra um e
  `POST /auth/aparelhos/encerrar-outros` encerra os demais. O token curto já
  emitido vale até vencer (30 min).

## Passar itens, troco, Wi-Fi, movimento e recado

- `POST /atendente/sessoes/{id}/mover-itens` `{ponto_id, itens: [id]}` (atendente
  ou superior): passa itens para a conta de outra mesa, abrindo a conta se ela
  estiver livre, e devolve a conta de origem. O pedido inteiro muda com o mesmo
  número; só parte dele vira um pedido novo, na mesma etapa, sem imprimir de novo.
  A linha vai inteira, ou só parte dela com `quantidades` (veja abaixo). Recusa item cancelado, do
  rodízio ou de pedido aguardando confirmação, pedido online, e quando o que sobra
  na conta é menor que o já pago (409 `pago_maior_que_total`). Entra no histórico
  como `item.movido`.
- Pedido online com `pagamento: "na_entrega"`: `entrega.pagar_com`
  (`dinheiro`, `cartao` ou `pix`) e `entrega.troco_para` (só em dinheiro), ambos
  opcionais. Troco para menos que o total devolve 422 `troco_insuficiente`. As
  telas de entrega e do entregador trazem `troco`, o valor a levar.
- `PUT /api/admin/config` aceita `wifi_nome` e `wifi_senha`. `GET /publico/{qr}`
  traz `loja.wifi` no QR de mesa, balcão e totem, nunca no link de pedido online.
- `GET /api/admin/relatorios` traz `movimento` (pedidos por dia da semana e hora,
  com `media` pelas vezes que o dia caiu no período; também em CSV) e
  `resumo.tempo_medio_mesa_min` (abertura ao fechamento, só mesas).
- `PUT /api/admin/recado` `{texto, dias}` (gerente, dono; `dias` de 1 a 30, 1 = só
  hoje; texto vazio tira) e `GET /api/painel/recado` (toda a equipe).

## Cortesia, parte do item, contagem de cédulas, checklist e curva ABC

- `POST /api/atendente/itens/{id}/cortesia` `{motivo}` (gerente, dono): o item fica
  na conta a R$ 0,00. `DELETE` na mesma rota volta a cobrar. Recusa quando o
  cliente já pagou mais do que o novo total (409 `pago_maior_que_total`). O item
  traz `cortesia: true` (sem o motivo), fica fora da NFC-e e entra no histórico.
  Cozinha e estoque não mudam.
- `POST /api/atendente/sessoes/{id}/mover-itens` aceita
  `quantidades: {"id do item": "1"}` para passar só parte de um item vendido por
  unidade. Valor e baixa de estoque são repartidos. Item por peso só vai inteiro
  (422 `item_por_peso`).
- `POST /api/caixa/turnos/{id}/fechar` aceita `cedulas: {"50.00": 3, "0.25": 8}`.
  A soma precisa ser igual a `valor_contado` (422 `contagem_nao_bate`); a contagem
  fica em `resumo.cedulas`.
- `GET /api/painel/checklist` e `PUT /api/painel/checklist/{id}` `{feito}` (toda a
  equipe): tarefas de abertura e fechamento do dia, com quem marcou e a hora. O dia
  vira às 5h da manhã. `PUT /api/admin/checklist` `{abertura: [], fechamento: []}`
  (gerente, dono) troca as listas; tarefa com o mesmo texto mantém a marca.
- `GET /api/admin/relatorios` traz `cortesias` e `abc` (também em CSV). Na curva
  ABC, a classe A soma os primeiros 80% das vendas, B os 15% seguintes e C o
  resto, incluindo produto sem venda no período.

## Mais pedidos, recado da mesa, aviso de sangria e tempo sem pedir

- `PUT /api/admin/config` aceita `mostrar_mais_pedidos` e `limite_gaveta` (0 = sem
  aviso). Salvar a configuração limpa o cache do cardápio.
- O cardápio traz `mais_pedidos`: até 6 produtos presentes em mais pedidos nos
  últimos 30 dias (mínimo de 3 pedidos), só os que dá para pedir agora e sem
  repetir os destaques. Vazio com a opção desligada.
- `PATCH /api/atendente/sessoes/{id}` aceita `nota_interna` (até 200 caracteres).
  Só aparece para o atendente e o caixa, nunca nas rotas públicas; juntar mesas
  junta os recados, e ela é apagada com o nome do cliente após 30 dias.
- O turno traz `sangria_sugerida` quando o dinheiro esperado passa do limite: o que
  excede o fundo de troco.
- `GET /api/atendente/mesas` traz `ultimo_pedido_em` em cada conta (sem pedido, a
  hora em que abriu). A tela avisa a partir de 30 minutos.

## Motivo do chamado, limite de desconto, cardápio em PDF e novos relatórios

- `POST /api/publico/{qr}/chamados` aceita `motivo` com `tipo: "garcom"`:
  `talheres`, `copo_gelo`, `limpar` ou `duvida`. `GET /api/atendente/chamados`
  devolve o motivo.
- `PUT /api/admin/config` aceita `desconto_max_gerente_pct` (0 a 100; 100 = sem
  limite). Só o dono muda (403 `somente_dono`). Acima do limite,
  `PUT /api/caixa/sessoes/{id}/desconto` devolve 403 `desconto_acima_do_limite` com
  `detalhes.maximo`. O dono não tem limite, e baixar um desconto é sempre permitido.
  O limite não vale para cortesia nem para cupom.
- `GET /api/admin/cardapio.pdf` (`?descricao=false` tira as descrições): A4 em duas
  colunas, com os produtos disponíveis e o preço normal (sem promoção).
- `GET /api/admin/relatorios` traz `descontos` e `caixas` (também em CSV) e
  `resumo.tempo_medio_chamado_min` (do chamado ao "Atendido").

## Lugares da mesa, preço agendado, máximo por pedido e movimento por mesa

- Ponto: `lugares` (1 a 99; `null` = não informado), também em
  `GET /api/atendente/mesas` e na criação em lote.
- Produto: `serve_pessoas` (1 a 50), mostrado no cardápio e no PDF.
- Produto: `preco_agendado` e `preco_agendado_em` (`AAAA-MM-DD`), sempre juntos e de
  amanhã em diante (422 `agenda_incompleta` ou `agenda_invalida`). O worker troca o
  preço até 5 minutos depois da meia-noite da loja. `null` nos dois cancela. O
  cardápio público não mostra o agendamento.
- `PUT /api/admin/config` aceita `max_unidades_pedido` (0 a 99; 0 = sem limite). Vale
  por produto vendido por unidade, no pedido pelo QR e online; o item volta com o
  erro `acima_do_maximo`. A equipe não tem limite.
- `GET /api/admin/relatorios` traz `mesas` (também em CSV): contas, total, média por
  conta e tempo médio de cada mesa.

## Quem pediu, pedido urgente, produto só da equipe e tempo por produto

- `nome_cliente` de `POST .../pedidos` agora fica também em cada pedido (antes, só o
  primeiro da conta). Volta em `pedidos[].nome_cliente`, no painel e na impressão, e
  é apagado 30 dias depois de fechar a conta.
- `PUT /api/atendente/pedidos/{id}/urgente` `{urgente}` (atendente ou superior): o
  pedido vai para o topo da cozinha. Depois de pronto, 409 `status_invalido`.
- Produto: `so_equipe`. Fica fora do cardápio do cliente e do PDF, e o pedido pelo QR
  ou online é recusado (`produto_indisponivel`). A equipe lança normalmente.
- `GET /api/admin/relatorios` traz `preparo` (também em CSV): tempo médio e maior
  tempo dos pedidos em que cada produto saiu.

## Fiado

O cliente cadastrado leva agora e paga depois. A venda é um pagamento com método
`fiado`: quita a conta e aumenta a dívida, até o limite. Não entra no
`total_recebido` do turno. O recebimento entra no turno de quem recebe
(`resumo.fiado_recebido`, por método); em dinheiro, vira suprimento. Estornar o
pagamento da conta tira o valor da dívida, se o cliente ainda não a pagou.

| Método | Rota | O que faz |
|---|---|---|
| GET | `/caixa/fiado` | clientes, dívida e quanto ainda podem comprar |
| POST | `/caixa/sessoes/{id}/fiado` | `{cliente_id, valor?}` põe a conta no fiado (409 `limite_fiado`, `fiado_bloqueado`) |
| POST | `/caixa/fiado/{id}/receber` | `{valor, metodo, saldo}`; `saldo` é a dívida mostrada na tela (409 `saldo_mudou`) |
| GET/POST | `/admin/fiado` | total a receber e clientes; cadastro `{nome, telefone, limite, observacao, ativo}` (`limite` nulo = sem limite) |
| PUT/DELETE | `/admin/fiado/{id}` | edita; exclui os dados pessoais de quem não deve |
| POST | `/admin/fiado/{id}/ajuste` | `{saldo, motivo}` corrige a dívida sem mexer no caixa |
| GET | `/admin/fiado/{id}/movimentos` | extrato |

## Isolamento entre lojas

1. **Aplicação:** rotas de loja usam a dependência `db_loja`, que pega o
   `loja_id` do token (nunca de parâmetro do cliente).
2. **Banco (RLS):** cada transação dessas rotas roda com `SET LOCAL ROLE
   rgcomanda_rls` e `app.loja_id` definido. As políticas só mostram e só
   aceitam gravar linhas da loja corrente; sem loja definida, nada aparece.
   Toda tabela nova com `loja_id` deve chamar `habilitar_rls()` na migration
   (há um teste que falha se esquecer).
3. **Chaves estrangeiras compostas:** referências entre tabelas de negócio usam
   `(loja_id, id)`, então o banco recusa ligar, por exemplo, um produto da
   loja A a uma categoria da loja B, mesmo que a aplicação erre (a checagem
   de FK não passa pelo RLS).
