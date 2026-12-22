# RG Comanda: especificação para o Claude Code

**Produto:** RG Comanda
**Empresa:** RG Connect
**Repositório:** `rgcomanda`

> Coloque este arquivo na raiz do repositório como `CLAUDE.md`.
> Ele descreve o produto, a arquitetura, as regras de negócio e a ordem de construção.
> Trabalhe fase por fase. Ao final de cada fase, rode os testes e pare para revisão.

---

## 1. Visão do produto

O **RG Comanda** é um sistema **independente** de comanda digital e autoatendimento por QR Code para padarias, lanchonetes, bares, cafeterias e restaurantes, desenvolvido e mantido pela **RG Connect**. Não depende de nenhum ERP: tem cadastro próprio de produtos, mesas, usuários, pedidos, pagamentos e caixa.

### Identidade
- Nome exibido: **RG Comanda**. Rodapé das telas e do PDF de QR Codes: "RG Comanda · uma solução RG Connect".
- O cardápio do cliente mostra a marca **da loja** em destaque; a marca RG Comanda aparece só discreta no rodapé.
- Painel, atendente, caixa, admin e plataforma usam a marca RG Comanda no cabeçalho.
- Nome do PWA instalado: "RG Comanda" (atendente, caixa e painel); nome curto "RG Comanda".
- Centralizar nome, cores e logo do produto em `web/src/shared/brand.ts` e `api/app/config.py` (`PRODUCT_NAME`, `COMPANY_NAME`), sem texto fixo espalhado pelo código.
- Layout das áreas internas (admin, caixa, atendente, cozinha, plataforma, entrar e senhas) igual ao painel do RG Connect: moldura em `web/src/shared/components/AreaInterna.vue` (cabeçalho branco, menu lateral agrupado no admin, abas sublinhadas nas outras áreas, conteúdo em cartões brancos sobre fundo cinza) e estilos em `.area-interna` no `web/src/shared/estilo.css`, com tema escuro automático. O cardápio do cliente fica fora desse estilo e segue a cor da loja.

O cliente escaneia um QR Code na mesa ou no balcão, abre o cardápio no navegador **sem instalar nada e sem criar conta**, monta o pedido, envia e, opcionalmente, paga por Pix. O pedido aparece em tempo real no painel da cozinha e na tela do atendente. O caixa fecha a conta com pagamento em Pix, dinheiro ou cartão.

O sistema é **multiloja (multi‑tenant)** desde o início: várias lojas no mesmo servidor, cada uma com seus dados isolados, para que o produto possa ser oferecido a outros estabelecimentos.

### Objetivos
- Reduzir fila e erro de anotação.
- Aumentar ticket médio com sugestões de adicionais.
- Ser simples de implantar: a loja se cadastra, monta o cardápio, imprime os QR Codes e começa a usar no mesmo dia.

### Fora do escopo (versão 1)
- Delivery e entregas.
- Programa de fidelidade.
- Emissão de NFC-e (prevista via adapter, implementada depois).
- Controle de estoque completo (só disponibilidade on/off por produto).
- Cobrança de assinatura das lojas (estrutura de planos prevista, sem gateway).
- App nativo. Tudo é web/PWA.

---

## 2. Princípios obrigatórios

1. **Independência total**: nenhuma integração obrigatória com sistemas externos além do provedor Pix. Todos os dados vivem no banco próprio.
2. **Isolamento por loja**: toda tabela de negócio tem `loja_id`. Toda consulta filtra por `loja_id` vindo do token ou do QR, nunca de parâmetro livre do cliente. Ativar Row Level Security no PostgreSQL como segunda barreira.
3. **Preço e total sempre calculados no servidor.**
4. **Dinheiro em `numeric`/`Decimal`**, nunca float.
5. Credenciais só por variável de ambiente. Nunca commitar `.env`.
6. Interface em **português do Brasil**, valores em R$ com vírgula decimal, datas em `America/Sao_Paulo`.

---

## 3. Arquitetura

```
 Cliente (celular)     Cozinha (TV/tablet)   Atendente (celular)   Caixa / Admin (PC)
 /m/<token>            /painel               /atendente            /caixa  /admin
        \                    |                     |                    /
         \_______________ HTTPS + WebSocket / SSE _____________________/
                                   |
                          API Python (FastAPI)
                           |        |        |
                    PostgreSQL    Redis    Storage de imagens
                    (único)    (pub/sub,   (disco local ou S3
                                cache,      compatível)
                                rate limit)
                                   |
                     Provedor Pix (PSP) ── webhook ──> API
```

### Stack
| Camada | Tecnologia |
|---|---|
| API | Python 3.12, FastAPI, Uvicorn, Pydantic v2 |
| Dados | PostgreSQL 16, SQLAlchemy 2 (async) + asyncpg, Alembic |
| Tempo real | WebSocket (painel, atendente, caixa) e SSE (cliente) |
| Fila/cache | Redis (pub/sub, cache do cardápio, rate limit, jobs com ARQ) |
| Front | Vite + Vue 3 + TypeScript + Pinia, PWA, um projeto com quatro áreas |
| Imagens | Upload com redimensionamento (Pillow) para WebP 800 px e 200 px |
| PDF | WeasyPrint ou ReportLab para folha de QR Codes |
| Testes | pytest, pytest-asyncio, httpx; Vitest e Playwright no front |
| Deploy | Docker Compose (api, worker, web, postgres, redis) atrás de Caddy ou Nginx com HTTPS automático |

O cardápio do cliente deve ter bundle inicial abaixo de 150 KB gzip, carregando painel, caixa e admin sob demanda (code splitting por rota).

---

## 4. Estrutura do repositório

```
rgcomanda/
├── CLAUDE.md
├── docker-compose.yml
├── .env.example
├── docs/
│   ├── api.md
│   └── deploy.md
├── api/
│   ├── pyproject.toml
│   ├── alembic/
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── db.py
│   │   ├── tenancy.py          # resolve loja_id e aplica RLS por sessão
│   │   ├── security.py
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── routers/
│   │   │   ├── publico.py      # cliente via qr_token
│   │   │   ├── auth.py
│   │   │   ├── painel.py
│   │   │   ├── atendente.py
│   │   │   ├── caixa.py
│   │   │   ├── admin.py
│   │   │   ├── plataforma.py   # superadmin: lojas e planos
│   │   │   └── webhooks.py
│   │   ├── services/
│   │   │   ├── cardapio.py
│   │   │   ├── sessao.py
│   │   │   ├── pedido.py
│   │   │   ├── caixa.py
│   │   │   ├── relatorios.py
│   │   │   ├── imagens.py
│   │   │   ├── qrcodes.py
│   │   │   ├── eventos.py
│   │   │   ├── pagamento/
│   │   │   │   ├── base.py
│   │   │   │   ├── fake.py
│   │   │   │   └── <psp>.py
│   │   │   └── fiscal/
│   │   │       └── base.py     # interface vazia, para o futuro
│   │   └── worker.py           # jobs: conciliação Pix, expiração de sessões
│   └── tests/
└── web/
    └── src/
        ├── cliente/
        ├── painel/
        ├── atendente/
        ├── caixa/
        ├── admin/
        └── shared/
```

---

## 5. Modelo de dados

Todas as tabelas com `id` UUID, `criado_em`, `atualizado_em` (timestamptz). Todas as tabelas de negócio com `loja_id` e índice começando por ele.

**Plataforma**
- **loja**: `nome`, `slug` (único), `cnpj` (opcional), `telefone`, `endereco`, `logo_url`, `cor_primaria`, `fuso`, `ativo`, `plano` (free | basico | pro), `config` jsonb (exigir pagamento antecipado, aceitar pagar no caixa, taxa de serviço %, exigir confirmação do primeiro pedido, tempos de alerta da cozinha, horário de funcionamento, mensagem de boas‑vindas, chave Pix e credenciais do PSP cifradas).
- **usuario**: `loja_id` (nulo para superadmin), `nome`, `email` (único por loja), `senha_hash` (argon2), `perfil` (superadmin | dono | gerente | caixa | atendente | cozinha), `ativo`, `ultimo_login`.

**Cardápio**
- **categoria**: `nome`, `ordem`, `ativo`, `horario_disponivel` (jsonb opcional, ex.: café da manhã até 11h).
- **produto**: `categoria_id`, `nome`, `descricao`, `preco` numeric(12,2), `unidade` (un | kg), `foto_url`, `foto_thumb_url`, `setor_preparo` (cozinha | chapa | bar | balcao | nenhum), `disponivel` (bool), `destaque` (bool), `ordem`, `codigo` (opcional, código interno da loja).
- **grupo_adicional**: `nome` (ex.: "Ponto da carne", "Extras"), `min_escolhas`, `max_escolhas`, `obrigatorio`.
- **opcao_adicional**: `grupo_id`, `nome`, `preco_extra` numeric(12,2), `disponivel`, `ordem`.
- **produto_grupo_adicional**: liga produto a grupos, com `ordem`.
- **sugestao**: `produto_id`, `produto_sugerido_id` (para "leve também").

**Atendimento**
- **ponto_atendimento**: `tipo` (mesa | balcao | totem), `identificador` ("Mesa 07"), `qr_token` (22+ chars aleatórios, único global), `ativo`.
- **sessao**: uma ocupação da mesa do início ao fechamento. `ponto_id`, `status` (aberta | conta_solicitada | fechada | cancelada), `aberta_em`, `fechada_em`, `nome_cliente` (opcional), `pessoas` (opcional), `subtotal`, `taxa_servico`, `desconto`, `total`, `total_pago`.
- **pedido**: cada envio (do cliente pelo QR ou do atendente). `sessao_id`, `numero` (sequencial por loja e dia), `origem` (qr | atendente | balcao), `status` (aguardando_confirmacao | recebido | em_preparo | pronto | entregue | cancelado), `observacao`, `total`, `idempotency_key` (única por loja), `criado_por` (usuario_id nulo quando veio do QR), `dispositivo_hash`.
- **pedido_item**: `pedido_id`, `produto_id`, `nome_snapshot`, `quantidade` numeric(12,3), `preco_unitario_snapshot`, `adicionais_snapshot` jsonb (nome e preço de cada opção), `observacao`, `setor_preparo`, `status` (normal | cancelado), `motivo_cancelamento`, `cancelado_por`.
- **chamado**: `sessao_id`, `tipo` (garcom | conta), `status` (aberto | atendido), `atendido_por`, `atendido_em`.

**Financeiro**
- **caixa_turno**: `aberto_por`, `aberto_em`, `valor_abertura`, `fechado_por`, `fechado_em`, `valor_contado`, `diferenca`, `status` (aberto | fechado).
- **movimento_caixa**: `turno_id`, `tipo` (sangria | suprimento), `valor`, `motivo`, `usuario_id`.
- **pagamento**: `sessao_id`, `turno_id` (nulo para Pix online feito pelo cliente), `metodo` (pix_online | pix_balcao | dinheiro | credito | debito | voucher | outro), `valor`, `troco`, `status` (pendente | pago | expirado | estornado | falhou), `psp`, `txid`, `copia_cola`, `qr_base64`, `expira_em`, `pago_em`, `payload_webhook` jsonb, `registrado_por`.

**Auditoria**
- **evento**: log append‑only. `tipo`, `ref_tabela`, `ref_id`, `usuario_id`, `dados` jsonb. Usado para auditoria, reenvio de tempo real e relatórios.

Índices mínimos: `ponto_atendimento(qr_token)`, `sessao(loja_id, ponto_id, status)`, `pedido(loja_id, status, criado_em)`, `pedido(loja_id, idempotency_key)` único, `pagamento(txid)` único, `produto(loja_id, categoria_id, ordem)`.

---

## 6. Regras de negócio

### 6.1 Sessão de mesa
- Ao abrir o QR, se existe sessão `aberta` ou `conta_solicitada` naquele ponto, reaproveita; senão cria.
- Balcão e totem: cada acesso cria sessão nova de pedido único, identificada pelo número do pedido para chamada ("Pedido 042 pronto").
- Sessão sem movimento por X horas (config, padrão 6) é cancelada se não tiver pedidos, ou sinalizada ao caixa se tiver valor em aberto.
- Só o caixa (ou gerente) fecha sessão com valor pendente. Fechamento exige `total_pago >= total`.

### 6.2 Pedido
- Total recalculado no servidor a partir de `produto.preco` + `opcao_adicional.preco_extra` vigentes. Produto indisponível ou fora do horário retorna erro claro por item.
- Validar `min_escolhas`/`max_escolhas` de cada grupo de adicional.
- `Idempotency-Key` obrigatório: reenvio com a mesma chave devolve o pedido já criado.
- Se a loja exige confirmação do primeiro pedido, ele nasce `aguardando_confirmacao` e só vai para a cozinha após aceite do atendente.
- Se a loja exige pagamento antecipado, o pedido só vai para a cozinha após Pix pago.
- Cancelamento de item exige motivo e perfil atendente ou superior; gera evento.

### 6.3 Conta e caixa
- Subtotal = soma dos itens não cancelados. Taxa de serviço opcional (% configurável, o cliente pode recusar no caixa). Desconto só com perfil gerente.
- Pagamento parcial e misto: vários pagamentos por sessão.
- Divisão de conta: por número de pessoas (valor igual) ou por itens selecionados. Cada parte vira um pagamento.
- Dinheiro calcula troco.
- Cartão é **apenas registrado** (a maquininha é externa); integração TEF fica fora.
- Turno de caixa: abrir com fundo de troco, sangria, suprimento, fechar com valor contado e diferença por método.

### 6.4 Cozinha
- Itens são agrupados por setor de preparo. Um pedido com itens de cozinha e bar aparece nos dois filtros.
- Alerta visual amarelo após X min e vermelho após Y min (config).
- Produto marcado `nenhum` em setor de preparo (ex.: refrigerante) não aparece no painel e vai direto para `pronto`.

---

## 7. Telas e fluxos

### 7.1 Cliente (`/m/<qr_token>`)
1. Cabeçalho com logo, nome da loja e mesa.
2. Categorias em abas fixas, busca, destaques no topo.
3. Produto: foto, descrição, preço, grupos de adicionais, observação, quantidade, sugestões "leve também".
4. Carrinho em memória e `sessionStorage` (com try/catch).
5. Enviar pedido; se exigido, tela de Pix com QR, copia‑e‑cola e contagem regressiva, aguardando confirmação via SSE.
6. Acompanhamento: pedidos da mesa com status ao vivo, total, botões **Chamar garçom** e **Pedir a conta**.
7. Pedir a conta: resumo, pagar total ou parte por Pix, ou "vou pagar no caixa".
8. Loja fechada ou QR inválido: tela amigável.

### 7.2 Cozinha (`/painel`)
- Kanban: Recebido, Em preparo, Pronto. Filtro por setor.
- Cartão com mesa, número, tempo decorrido, itens, adicionais e observações em destaque.
- Toque avança status. Som em pedido novo. Modo tela cheia.
- Reconexão automática e recarga do estado.
- Impressão do pedido em layout 80 mm via `window.print`.

### 7.3 Atendente (`/atendente`, PWA mobile)
- Mapa/lista de mesas com status (livre, ocupada, conta pedida, chamado aberto) e valor.
- Notificações de pedido QR aguardando confirmação, chamado e pedido pronto.
- Lançar pedido pela mesa (mesmo cardápio do cliente, com origem `atendente`).
- Aceitar pedido, cancelar item com motivo, marcar entregue, atender chamado, transferir mesa, juntar mesas.

### 7.4 Caixa (`/caixa`)
- Abrir/fechar turno, sangria e suprimento.
- Lista de sessões abertas; abrir uma mostra itens, taxa, desconto e pagamentos.
- Registrar pagamentos (Pix no balcão gera QR na tela, dinheiro com troco, cartão), dividir conta, fechar sessão.
- Imprimir conferência de conta (80 mm), marcada como **"Não é documento fiscal"**.
- Relatório de fechamento do turno por forma de pagamento.

### 7.5 Admin da loja (`/admin`)
- Dados da loja, logo, cor, horários, configurações.
- Categorias, produtos (upload de foto), adicionais, sugestões, ordenação por arrastar.
- Pontos de atendimento e QR Codes: PNG individual, PDF A4 com vários (nome da mesa, logo e instrução "Aponte a câmera"), regenerar token.
- Usuários e perfis.
- Pix: chave e credenciais do PSP (gravadas cifradas), botão de teste.
- Relatórios: vendas por dia e hora, produtos mais vendidos, ticket médio, tempo médio de preparo, cancelamentos com motivo, vendas por origem (QR × atendente), exportação CSV.

### 7.6 Plataforma (`/plataforma`, superadmin)
- Criar, suspender e editar lojas, definir plano, ver uso (pedidos por mês).
- Onboarding: criar loja com usuário dono e cardápio de exemplo.

---

## 8. API (resumo)

Prefixo `/api`. OpenAPI automático e `docs/api.md`.

**Público (via `qr_token`)**
- `GET  /publico/{qr_token}` loja, ponto e sessão
- `GET  /publico/{qr_token}/cardapio`
- `POST /publico/{qr_token}/pedidos` (header `Idempotency-Key`)
- `GET  /publico/{qr_token}/sessao`
- `GET  /publico/{qr_token}/eventos` (SSE)
- `POST /publico/{qr_token}/chamados`
- `POST /publico/{qr_token}/pagamentos/pix`
- `GET  /publico/{qr_token}/pagamentos/{id}`

**Autenticado (JWT, perfil verificado por rota)**
- `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`
- `GET /painel/pedidos`, `PATCH /painel/pedidos/{id}`
- `GET /atendente/mesas`, `POST /atendente/sessoes/{id}/pedidos`, `POST /atendente/pedidos/{id}/confirmar`, `POST /atendente/itens/{id}/cancelar`, `PATCH /atendente/chamados/{id}`, `POST /atendente/sessoes/{id}/transferir`, `POST /atendente/sessoes/juntar`
- `POST /caixa/turnos`, `POST /caixa/turnos/{id}/fechar`, `POST /caixa/movimentos`, `GET /caixa/sessoes`, `POST /caixa/sessoes/{id}/pagamentos`, `POST /caixa/sessoes/{id}/fechar`
- CRUD `/admin/categorias`, `/admin/produtos`, `/admin/adicionais`, `/admin/pontos`, `/admin/usuarios`; `POST /admin/produtos/{id}/foto`; `GET /admin/pontos/qrcodes.pdf`; `GET/PUT /admin/config`; `GET /admin/relatorios/*`
- CRUD `/plataforma/lojas`
- `WS /ws?token=` canal por loja, filtrado por perfil

**Webhooks**
- `POST /webhooks/pix/{psp}/{loja_slug}` com validação conforme o PSP.

Erros: `{ "erro": "codigo", "mensagem": "texto legível", "detalhes": {...} }`.

---

## 9. Pagamento Pix

- Interface `PixProvider`: `criar_cobranca(valor, txid, expira_s, descricao)`, `consultar(txid)`, `validar_webhook(request)`, `estornar(txid, valor)`.
- `FakePixProvider` para desenvolvimento, com rota de simulação de pagamento visível só em `APP_ENV=dev`.
- Um provedor real na versão 1 (escolher um com API Pix Cob e webhook; deixar o nome em `.env`). Outros entram depois pelo mesmo adapter.
- Credenciais por loja, cifradas no banco com chave mestra do `.env` (Fernet).
- `txid` gerado pela API, 26 a 35 caracteres alfanuméricos.
- Expiração padrão de 10 minutos.
- Confirmação **somente** por webhook ou consulta ao PSP, nunca pelo navegador.
- Webhook idempotente por `txid`.
- Job de conciliação a cada 2 minutos para cobranças pendentes.
- Alternativa sem PSP: Pix estático (BR Code com chave e valor) com confirmação **manual** pelo caixa. Útil para lojas pequenas no plano free.

---

## 10. Segurança

- `qr_token` aleatório e longo; nunca número sequencial na URL.
- Rate limit via Redis: por IP, por token e por sessão (ex.: 10 pedidos/min por sessão, 5 logins/min por IP).
- Confirmação do primeiro pedido configurável, contra pedido falso por foto do QR.
- RLS no PostgreSQL com `SET app.loja_id` por transação, além do filtro na aplicação. Testes automatizados tentando acessar dados de outra loja.
- Senhas argon2; JWT de acesso de 30 min com refresh rotativo em cookie httpOnly.
- CORS restrito ao domínio do front. Headers de segurança (CSP, HSTS).
- Upload de imagem: só JPEG/PNG/WebP, até 5 MB, reprocessado no servidor.
- LGPD: nenhum dado pessoal obrigatório para o cliente; nome opcional apagado 30 dias após fechar a sessão. Termos e política de privacidade simples na tela do cliente.
- Backup diário do PostgreSQL com retenção de 14 dias (script em `docs/deploy.md`).

---

## 11. Requisitos não funcionais

- Cardápio abre em menos de 2 s em 4G.
- Pedido aparece no painel em menos de 1 s.
- Chrome e Safari mobile dos últimos 3 anos.
- Acessibilidade: contraste AA, alvos de toque de 44 px, sem depender só de cor nos status.
- Suportar 50 mesas simultâneas por loja e 20 lojas num servidor de 2 vCPU e 4 GB.
- Logs estruturados em JSON com `loja_id`, `sessao_id`, `pedido_id`.
- Healthcheck `/api/health` verificando banco e Redis.

---

## 12. Fases de construção

Uma fase por vez. Ao final de cada uma: testes passando, `docker compose up` funcionando e um resumo do que foi feito.

**Fase 1: Fundação**
Docker Compose, FastAPI, PostgreSQL, Alembic, Redis, worker ARQ, projeto Vite com as rotas vazias, healthcheck, pytest e Vitest configurados, seed com uma loja de exemplo.

**Fase 2: Multiloja e autenticação**
Tabelas `loja` e `usuario`, login, refresh, perfis, middleware de tenancy, RLS e testes de isolamento entre lojas.

**Fase 3: Cardápio**
Categorias, produtos, adicionais, sugestões, upload de foto, telas de admin do cardápio, endpoint público com cache.

**Fase 4: QR, sessão e pedido**
Pontos de atendimento, geração de QR (PNG e PDF), sessão, envio de pedido com idempotência e validação de adicionais, tela do cliente completa até o envio.

**Fase 5: Tempo real**
Pub/sub, WebSocket e SSE, painel da cozinha, acompanhamento do cliente, chamados.

**Fase 6: Atendente**
PWA do atendente: mesas, lançar pedido, confirmar, cancelar item, transferir e juntar mesas.

**Fase 7: Caixa**
Turnos, sangria/suprimento, pagamentos mistos, divisão de conta, taxa de serviço, desconto, fechamento de sessão, impressão de conferência.

**Fase 8: Pix**
Adapter, FakePixProvider, provedor real, webhook, conciliação, Pix estático com confirmação manual, telas de pagamento do cliente e do caixa.

**Fase 9: Relatórios e plataforma**
Relatórios da loja com CSV, área de superadmin, onboarding com cardápio de exemplo.

**Fase 10: Endurecimento e deploy**
Rate limit, headers de segurança, testes de carga (Locust: 50 mesas enviando pedidos), Playwright do fluxo cliente → cozinha → caixa, backups, `docs/deploy.md` para VPS Linux.

---

## 13. Critérios de aceite da versão 1

- [ ] Uma loja nova é criada, monta o cardápio, imprime os QR e recebe o primeiro pedido sem ajuda técnica.
- [ ] Escanear o QR abre o cardápio sem login em menos de 2 s.
- [ ] Pedido enviado aparece na cozinha e no atendente em menos de 1 s.
- [ ] Duplo clique ou rede instável não duplica pedido.
- [ ] Preço alterado no navegador é ignorado; vale o preço do servidor.
- [ ] Pix pago confirma automaticamente e libera o pedido ou abate da conta.
- [ ] Caixa fecha conta com pagamento misto e divisão por pessoas, e o fechamento de turno bate por método.
- [ ] Um usuário de uma loja não consegue ver nem alterar nada de outra loja (teste automatizado).
- [ ] PDF de QR Codes imprime corretamente em A4.

---

## 14. Evoluções futuras (não implementar agora)

- Emissão de NFC-e pelo `FiscalAdapter` (por exemplo, chamando uma API própria de emissão).
- Impressão térmica direta (agente local ESC/POS).
- Delivery e retirada com horário.
- Fidelidade e cashback.
- Estoque com ficha técnica.
- Cobrança de assinatura das lojas.
- TEF integrado.

---

## 15. Variáveis de ambiente (`.env.example`)

```
APP_ENV=dev
PRODUCT_NAME=RG Comanda
COMPANY_NAME=RG Connect
PUBLIC_BASE_URL=https://app.rgcomanda.com.br
DATABASE_URL=postgresql+asyncpg://rgcomanda:senha@postgres:5432/rgcomanda
REDIS_URL=redis://redis:6379/0
JWT_SECRET=trocar
JWT_ACCESS_MIN=30
JWT_REFRESH_DIAS=14
FERNET_KEY=gerar_com_cryptography
STORAGE_BACKEND=local
STORAGE_PATH=/data/uploads
S3_ENDPOINT=
S3_BUCKET=
S3_ACCESS_KEY=
S3_SECRET_KEY=
PIX_PROVIDER_PADRAO=fake
SUPERADMIN_EMAIL=
SUPERADMIN_SENHA=
```

---

## 16. Convenções

- Código, tabelas e colunas em português sem acento (`sessao`, `pedido_item`).
- Valores monetários `Decimal`/`numeric`. Arredondamento half‑up em 2 casas.
- Datas em UTC no banco; exibição no fuso da loja.
- Commits pequenos por funcionalidade, mensagens em português.
- Toda regra de negócio da seção 6 tem teste automatizado.
