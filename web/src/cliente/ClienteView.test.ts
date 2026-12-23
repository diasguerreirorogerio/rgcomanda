import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ClienteView from './ClienteView.vue'
import type { Cardapio, InfoQr } from './tipos'

const info = (aberta = true): InfoQr => ({
  loja: {
    nome: 'Pão Quente',
    slug: 'pao-quente',
    logo_url: null,
    cor_primaria: '#1d4ed8',
    mensagem_boas_vindas: null,
    aberta,
    pix: null,
    pagamento_antecipado: false,
    aceita_pagar_no_caixa: true,
  },
  ponto: { tipo: 'mesa', identificador: 'Mesa 07' },
  sessao: null,
})

const cardapio: Cardapio = {
  loja: { nome: 'Pão Quente', fuso: 'America/Sao_Paulo' },
  destaques: [],
  categorias: [
    {
      id: 'c1',
      nome: 'Lanches',
      horario_disponivel: null,
      disponivel_agora: true,
      produtos: [
        {
          id: 'p1',
          nome: 'Misto quente',
          descricao: 'Pão, presunto e queijo',
          preco: '12.00',
          unidade: 'un',
          foto_url: null,
          foto_thumb_url: null,
          disponivel: true,
          destaque: false,
          grupos: [
            {
              id: 'g1',
              nome: 'Pão',
              min_escolhas: 1,
              max_escolhas: 1,
              obrigatorio: true,
              opcoes: [
                { id: 'o1', nome: 'Francês', preco_extra: '0.00' },
                { id: 'o2', nome: 'Integral', preco_extra: '1.50' },
              ],
            },
          ],
          sugestoes: [],
        },
      ],
    },
  ],
}

const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } })

function rotas(post: (init: RequestInit) => Response) {
  return vi.fn(async (url: string, init: RequestInit = {}) => {
    if (init.method === 'POST') return post(init)
    if (url.endsWith('/cardapio')) return json(cardapio)
    return json(info())
  })
}

const texto = (w: { text: () => string }) => w.text().replace(/\u00a0/g, ' ')

async function montar(fetch: ReturnType<typeof vi.fn>) {
  vi.stubGlobal('fetch', fetch)
  const w = mount(ClienteView, { props: { token: 'tok-1234567890abcdefghij' } })
  await flushPromises()
  return w
}

async function escolherEAdicionar(w: Awaited<ReturnType<typeof montar>>) {
  await w.get('.produto').trigger('click')
  await w.get('.adicionar').trigger('click')
  // sem escolher o pão: aponta o grupo obrigatório
  expect(w.get('.grupo').classes()).toContain('com-problema')
  expect(w.text()).toContain('Escolha uma opção')
  await w.findAll('.opcao input')[1].trigger('click')
  expect(w.get('.adicionar').text()).toContain('13,50')
  await w.get('.adicionar').trigger('click')
}

beforeEach(() => {
  sessionStorage.clear()
  localStorage.clear()
  setActivePinia(createPinia())
})
afterEach(() => vi.unstubAllGlobals())

describe('cardápio do cliente', () => {
  it('mostra loja, mesa e produtos', async () => {
    const w = await montar(rotas(() => json({})))
    expect(w.get('h1').text()).toBe('Pão Quente')
    expect(w.text()).toContain('Mesa 07')
    expect(w.text()).toContain('Misto quente')
    expect(texto(w)).toContain('R$ 12,00')
    expect(w.get('.cliente').attributes('style')).toContain('--cor-primaria: #1d4ed8')
  })

  it('QR inválido mostra tela amigável', async () => {
    const f = vi.fn(async () =>
      json({ erro: 'qr_invalido', mensagem: 'x', detalhes: {} }, 404),
    )
    const w = await montar(f)
    expect(w.text()).toContain('QR Code não reconhecido')
  })

  it('cozinha pausada: mostra o cardápio sem deixar pedir', async () => {
    const i = info()
    i.loja.pausada_ate = new Date(Date.now() + 600_000).toISOString()
    i.loja.tempo_preparo_min = 15
    const w = await montar(
      vi.fn(async (url: string) => json(url.endsWith('/cardapio') ? cardapio : i)),
    )
    expect(w.text()).toContain('A cozinha está com muitos pedidos')
    expect(w.text()).not.toContain('Preparo agora')
    await w.get('.produto').trigger('click')
    expect(w.find('.adicionar').exists()).toBe(false)
  })

  it('pausa vencida libera o pedido e mostra o tempo de preparo', async () => {
    const i = info()
    i.loja.pausada_ate = new Date(Date.now() - 1000).toISOString()
    i.loja.tempo_preparo_min = 15
    const w = await montar(
      vi.fn(async (url: string) => json(url.endsWith('/cardapio') ? cardapio : i)),
    )
    expect(w.text()).toContain('cerca de 15 min')
    await w.get('.produto').trigger('click')
    expect(w.find('.adicionar').exists()).toBe(true)
  })

  it('mostra os mais pedidos e o preço da promoção até o carrinho', async () => {
    const c = structuredClone(cardapio)
    c.mais_pedidos = ['p1', 'sumiu']
    Object.assign(c.categorias[0].produtos[0], { preco_promocional: '9.00', promocao: 'Happy hour' })
    const w = await montar(
      vi.fn(async (url: string) => json(url.endsWith('/cardapio') ? c : info())),
    )
    expect(w.findAll('.cartao-destaque')).toHaveLength(1)
    expect(w.text()).toContain('Mais pedidos')
    expect(texto(w.get('.produto'))).toMatch(/De R\$ 12,00 por\s*R\$ 9,00/)
    expect(w.get('.produto').text()).toContain('Happy hour')
    await w.get('.produto').trigger('click')
    await w.findAll('.opcao input')[1].trigger('click')
    expect(w.get('.adicionar').text()).toContain('10,50')
  })

  it('busca ignora acentos', async () => {
    const w = await montar(rotas(() => json({})))
    await w.get('input[type=search]').setValue('pao')
    expect(w.text()).toContain('Misto quente')
    await w.get('input[type=search]').setValue('pizza')
    expect(w.text()).toContain('Nada encontrado')
  })

  it('envia o pedido com Idempotency-Key e mostra o número', async () => {
    const posts: RequestInit[] = []
    const w = await montar(
      rotas((init) => {
        posts.push(init)
        const pedido = {
          id: 'pd1',
          numero: 42,
          status: 'recebido',
          origem: 'qr',
          total: '13.50',
          observacao: null,
          criado_em: new Date().toISOString(),
          itens: [],
        }
        return json(
          {
            pedido,
            sessao: {
              id: 's1',
              status: 'aberta',
              nome_cliente: null,
              subtotal: '13.50',
              taxa_servico: '1.35',
              desconto: '0.00',
              total: '14.85',
              total_pago: '0.00',
              pedidos: [pedido],
              chamados: [],
            },
            sessao_token: null,
          },
          201,
        )
      }),
    )
    await escolherEAdicionar(w)
    expect(w.get('.barra-carrinho').text()).toContain('13,50')
    await w.get('.barra-carrinho button').trigger('click')
    const botao = w.findAll('.acoes button').find((b) => b.text() === 'Enviar pedido')!
    await botao.trigger('click')
    await flushPromises()

    expect(posts).toHaveLength(1)
    const h = posts[0].headers as Record<string, string>
    expect(h['Idempotency-Key']).toMatch(/.{8,}/)
    expect(JSON.parse(posts[0].body as string)).toEqual({
      itens: [{ produto_id: 'p1', quantidade: '1', opcoes: ['o2'], observacao: null }],
      observacao: null,
      nome_cliente: null,
    })
    expect(w.text()).toContain('Pedido 042 enviado!')
    expect(w.find('.barra-carrinho').exists()).toBe(false)
    expect(texto(w)).toContain('Conta da mesa · R$ 14,85')
  })

  it('erro de rede mantém a mesma chave no reenvio', async () => {
    const chaves: string[] = []
    let tentativas = 0
    const w = await montar(
      rotas((init) => {
        chaves.push((init.headers as Record<string, string>)['Idempotency-Key'])
        tentativas++
        throw new TypeError('rede caiu')
      }),
    )
    await escolherEAdicionar(w)
    await w.get('.barra-carrinho button').trigger('click')
    for (let i = 0; i < 2; i++) {
      await w.findAll('.acoes button').find((b) => b.text() === 'Enviar pedido')!.trigger('click')
      await flushPromises()
    }
    expect(tentativas).toBe(2)
    expect(chaves[0]).toBe(chaves[1])
    expect(w.text()).toContain('não será duplicado')
  })

  it('destaca o item recusado pelo servidor', async () => {
    const w = await montar(
      rotas(() =>
        json(
          {
            erro: 'itens_invalidos',
            mensagem: 'Alguns itens do pedido precisam de ajuste.',
            detalhes: {
              itens: [
                { indice: 0, produto_id: 'p1', erro: 'produto_indisponivel', mensagem: 'Misto quente está esgotado.' },
              ],
            },
          },
          409,
        ),
      ),
    )
    await escolherEAdicionar(w)
    await w.get('.barra-carrinho button').trigger('click')
    await w.findAll('.acoes button').find((b) => b.text() === 'Enviar pedido')!.trigger('click')
    await flushPromises()
    expect(w.get('.item.com-erro').text()).toContain('Misto quente está esgotado.')
  })

  it('mensalidade em atraso: avisa para chamar o atendente', async () => {
    const f = vi.fn(async (url: string) =>
      url.endsWith('/cardapio')
        ? json(cardapio)
        : json({ ...info(false), loja: { ...info(false).loja, indisponivel: true } }),
    )
    const w = await montar(f)
    expect(w.text()).toContain('pedidos pelo QR Code estão indisponíveis')
    expect(w.text()).not.toContain('A loja está fechada agora')
  })

  it('loja fechada: mostra aviso e não deixa pedir', async () => {
    const f = vi.fn(async (url: string) =>
      url.endsWith('/cardapio') ? json(cardapio) : json(info(false)),
    )
    const w = await montar(f)
    expect(w.text()).toContain('A loja está fechada agora')
    await w.get('.produto').trigger('click')
    expect(w.find('.adicionar').exists()).toBe(false)
  })
})

describe('acompanhamento ao vivo e chamados', () => {
  class FonteFalsa {
    static ultima: FonteFalsa | null = null
    ouvintes: Record<string, ((e: { data: string }) => void)[]> = {}
    fechada = false
    constructor(public url: string) {
      FonteFalsa.ultima = this
    }
    addEventListener(tipo: string, fn: (e: { data: string }) => void) {
      ;(this.ouvintes[tipo] ??= []).push(fn)
    }
    emitir(tipo: string, dados: unknown) {
      for (const fn of this.ouvintes[tipo] ?? []) fn({ data: JSON.stringify(dados) })
    }
    close() {
      this.fechada = true
    }
  }

  const umPedido = {
    id: 'pd1',
    numero: 7,
    status: 'recebido',
    origem: 'qr',
    total: '12.00',
    observacao: null,
    criado_em: new Date().toISOString(),
    itens: [],
  }
  const sessao = (extra = {}) => ({
    id: 's1',
    status: 'aberta',
    nome_cliente: null,
    subtotal: '12.00',
    taxa_servico: '1.20',
    desconto: '0.00',
    total: '13.20',
    total_pago: '0.00',
    pedidos: [umPedido],
    chamados: [],
    ...extra,
  })

  it('pedido pronto avisa o cliente e recarrega a conta', async () => {
    vi.stubGlobal('EventSource', FonteFalsa)
    const f = rotas(() => json({}))
    const w = await montar(f)
    expect(FonteFalsa.ultima!.url).toBe('/api/publico/tok-1234567890abcdefghij/eventos')
    f.mockImplementation(async (url: string) =>
      url.endsWith('/sessao') ? json(sessao()) : json(info()),
    )
    FonteFalsa.ultima!.emitir('pedido', { tipo: 'pedido.atualizado', numero: 7, status: 'pronto' })
    await new Promise((r) => setTimeout(r, 250))
    await flushPromises()
    expect(w.text()).toContain('Pedido 007 pronto! Já vai para a sua mesa.')
    expect(f).toHaveBeenCalledWith('/api/publico/tok-1234567890abcdefghij/sessao', expect.anything())
    expect(texto(w)).toContain('Conta da mesa · R$ 13,20')
    w.unmount()
    expect(FonteFalsa.ultima!.fechada).toBe(true)
  })

  it('chamar garçom e pedir a conta', async () => {
    vi.stubGlobal('EventSource', FonteFalsa)
    const posts: unknown[] = []
    let chamados: string[] = []
    const f = vi.fn(async (url: string, init: RequestInit = {}) => {
      if (init.method === 'POST') {
        const corpo = JSON.parse(init.body as string)
        posts.push(corpo)
        chamados = [...chamados, corpo.tipo].sort()
        const s = sessao({ chamados, status: corpo.tipo === 'conta' ? 'conta_solicitada' : 'aberta' })
        return json({ chamado: { id: 'c', tipo: corpo.tipo, status: 'aberto' }, sessao: s }, 201)
      }
      if (url.endsWith('/cardapio')) return json(cardapio)
      if (url.endsWith('/sessao')) return json(sessao({ chamados }))
      return json({ ...info(), sessao: sessao() })
    })
    const w = await montar(f)

    await w.get('button.chamar').trigger('click')
    await w.findAll('.motivos button').find((b) => b.text() === 'Copo e gelo')!.trigger('click')
    await flushPromises()
    expect(posts).toEqual([{ tipo: 'garcom', motivo: 'copo_gelo' }])
    expect(w.find('.motivos').exists()).toBe(false)
    expect(w.get('button.chamar').text()).toContain('Garçom chamado')
    expect(w.get('button.chamar').attributes('disabled')).toBeDefined()

    await w.findAll('.abas button').find((b) => b.text().startsWith('Conta da mesa'))!.trigger('click')
    const pedir = w.findAll('.acoes-conta button').find((b) => b.text().includes('Pedir a conta'))!
    await pedir.trigger('click')
    expect(texto(w.get('[aria-labelledby=t-conta]'))).toContain('R$ 13,20')
    expect(texto(w.get('[aria-labelledby=t-conta]'))).toContain('taxa de serviço de R$ 1,20')
    await w.get('[aria-labelledby=t-conta] button.primario').trigger('click')
    await flushPromises()
    expect(posts).toEqual([{ tipo: 'garcom', motivo: 'copo_gelo' }, { tipo: 'conta' }])
    expect(w.find('[aria-labelledby=t-conta]').exists()).toBe(false)
    expect(w.get('.acoes-conta').text()).toContain('✓ Conta pedida')
  })

  it('pagar parte da conta com Pix e ver a confirmação ao vivo', async () => {
    vi.stubGlobal('EventSource', FonteFalsa)
    const pixPendente = {
      id: 'pg1',
      metodo: 'pix_online',
      valor: '5.00',
      status: 'pendente',
      modo: 'psp',
      copia_cola: '00020101021226...6304ABCD',
      qr_base64: 'iVBORw0KGgo=',
      expira_em: new Date(Date.now() + 600_000).toISOString(),
      pago_em: null,
      pedido_id: null,
      descricao: 'Parte da conta',
      simulavel: false,
    }
    let statusPix = 'pendente'
    const posts: [string, unknown][] = []
    const f = vi.fn(async (url: string, init: RequestInit = {}) => {
      if (init.method === 'POST') {
        posts.push([url, JSON.parse(init.body as string)])
        return json(pixPendente, 201)
      }
      if (url.endsWith('/pagamentos/pg1')) return json({ ...pixPendente, status: statusPix })
      if (url.endsWith('/cardapio')) return json(cardapio)
      if (url.endsWith('/sessao')) return json(sessao())
      return json({ ...info(), loja: { ...info().loja, pix: 'psp' }, sessao: sessao() })
    })
    const w = await montar(f)
    await w.findAll('.abas button').find((b) => b.text().startsWith('Conta da mesa'))!.trigger('click')
    await w.findAll('.acoes-conta button').find((b) => b.text().includes('Pedir a conta'))!.trigger('click')
    const dialogo = w.get('[aria-labelledby=t-conta]')
    expect(dialogo.text()).toContain('Pagar tudo com Pix')
    expect(dialogo.text()).toContain('Vou pagar no caixa')

    await w.get('#valor-parte').setValue('99,00')
    await w.get('form.parte').trigger('submit')
    expect(texto(w)).toContain('O máximo é R$ 13,20')
    expect(posts).toEqual([])

    await w.get('#valor-parte').setValue('5')
    await w.get('form.parte').trigger('submit')
    await flushPromises()
    expect(posts).toEqual([['/api/publico/tok-1234567890abcdefghij/pagamentos/pix', { valor: '5.00' }]])
    // A folha do Pix é carregada sob demanda.
    const folha = await vi.waitFor(() => w.get('[aria-labelledby=t-pix]'))
    expect(folha.text()).toContain('Aguardando a confirmação do banco')
    expect(folha.find('img').attributes('src')).toContain('data:image/png;base64,')
    expect(folha.text()).not.toContain('Simular')

    statusPix = 'pago'
    FonteFalsa.ultima!.emitir('pagamento', { tipo: 'pagamento.atualizado', pagamento_id: 'pg1' })
    await flushPromises()
    expect(w.get('[aria-labelledby=t-pix]').text()).toContain('Pagamento confirmado!')
  })

  it('conta toda paga: mostra "Conta paga" e não deixa pedir a conta de novo', async () => {
    vi.stubGlobal('EventSource', FonteFalsa)
    let pago = '0.00'
    const f = vi.fn(async (url: string) => {
      if (url.endsWith('/cardapio')) return json(cardapio)
      if (url.endsWith('/sessao')) return json(sessao({ total_pago: pago }))
      return json({ ...info(), loja: { ...info().loja, pix: 'psp' }, sessao: sessao({ total_pago: pago }) })
    })
    const w = await montar(f)
    await w.findAll('.abas button').find((b) => b.text().startsWith('Conta da mesa'))!.trigger('click')
    await w.findAll('.acoes-conta button').find((b) => b.text().includes('Pedir a conta'))!.trigger('click')
    expect(w.find('[aria-labelledby=t-conta]').exists()).toBe(true)

    // Pix confirmado: a conta recarrega já paga.
    pago = '13.20'
    FonteFalsa.ultima!.emitir('sessao', { tipo: 'sessao.atualizada' })
    await vi.waitFor(() => expect(texto(w)).toContain('Conta paga'))
    expect(w.find('[aria-labelledby=t-conta]').exists()).toBe(false)
    const botao = w.findAll('.acoes-conta button').find((b) => b.text().includes('Conta paga'))!
    expect(botao.attributes('disabled')).toBeDefined()
  })

  it('pagamento parcial: mostra quanto já foi pago e quanto falta', async () => {
    vi.stubGlobal('EventSource', FonteFalsa)
    const f = vi.fn(async (url: string) => {
      if (url.endsWith('/cardapio')) return json(cardapio)
      if (url.endsWith('/sessao')) return json(sessao({ total_pago: '10.00' }))
      return json({ ...info(), sessao: sessao({ total_pago: '10.00' }) })
    })
    const w = await montar(f)
    await w.findAll('.abas button').find((b) => b.text().startsWith('Conta da mesa'))!.trigger('click')
    await flushPromises()
    expect(texto(w)).toContain('Já pago')
    expect(texto(w)).toMatch(/Falta pagar\s*R\$\s*3,20/)
    const botao = w.findAll('.acoes-conta button').find((b) => b.text().includes('restante'))!
    expect(botao.text()).toContain('3,20')
    expect(botao.attributes('disabled')).toBeUndefined()
  })

  it('conta paga fechada sozinha: avisa que foi encerrada', async () => {
    vi.stubGlobal('EventSource', FonteFalsa)
    let fechada = false
    const f = vi.fn(async (url: string) => {
      if (url.endsWith('/cardapio')) return json(cardapio)
      if (url.endsWith('/sessao'))
        return fechada
          ? json({ erro: 'sessao_nao_encontrada', mensagem: 'x' }, 404)
          : json(sessao())
      return json({ ...info(), sessao: sessao() })
    })
    const w = await montar(f)
    await w.findAll('.abas button').find((b) => b.text().startsWith('Conta da mesa'))!.trigger('click')
    // A última conta vista ainda não estava paga: o Pix confirmou e fechou junto.
    fechada = true
    FonteFalsa.ultima!.emitir('sessao', { tipo: 'sessao.atualizada' })
    await vi.waitFor(() => expect(texto(w)).toContain('Conta paga e encerrada'))
    // Só o agradecimento e a avaliação: sem cardápio e sem outros botões.
    expect(w.find('main.cardapio').exists()).toBe(false)
    expect(w.find('.avaliacao').exists()).toBe(true)
    expect(w.findAll('button:not(.avaliacao button)').length).toBe(0)
  })
})

describe('idioma e cartão', () => {
  it('troca o idioma do cardápio no celular', async () => {
    const urls: string[] = []
    const f = vi.fn(async (url: string) => {
      urls.push(url)
      if (url.includes('/cardapio?idioma=en'))
        return json({
          ...cardapio,
          categorias: [{ ...cardapio.categorias[0], produtos: [{ ...cardapio.categorias[0].produtos[0], nome: 'Ham and cheese toast' }] }],
        })
      if (url.endsWith('/cardapio')) return json(cardapio)
      return json({ ...info(), loja: { ...info().loja, idiomas: ['pt', 'en'], boas_vindas_idiomas: { en: 'Welcome!' }, mensagem_boas_vindas: 'Bem-vindo!' } })
    })
    vi.stubGlobal('navigator', { ...navigator, languages: ['pt-BR'] })
    const w = await montar(f)
    expect(w.text()).toContain('Bem-vindo!')
    const seletor = w.get('select[aria-label^="Idioma"]')
    await seletor.setValue('en')
    await flushPromises()
    expect(urls.some((u) => u.endsWith('/cardapio?idioma=en'))).toBe(true)
    expect(w.text()).toContain('Ham and cheese toast')
    expect(w.text()).toContain('Welcome!')
    expect(localStorage.getItem('rgc:idioma')).toBe('en')
  })

  it('sem idiomas extras não mostra o seletor', async () => {
    const w = await montar(rotas(() => json({})))
    expect(w.find('select[aria-label^="Idioma"]').exists()).toBe(false)
  })

  it('na volta do checkout acompanha o cartão e permite simular em teste', async () => {
    window.history.replaceState(null, '', '/m/tok?pagamento=pag-1')
    let pago = false
    const f = vi.fn(async (url: string, init: RequestInit = {}) => {
      if (url.endsWith('/pagamentos/pag-1/simular') && init.method === 'POST') {
        pago = true
        return json({ id: 'pag-1', metodo: 'cartao_online', valor: '20.00', status: 'pago', checkout_url: null, simulavel: true })
      }
      if (url.endsWith('/pagamentos/pag-1'))
        return json({
          id: 'pag-1',
          metodo: 'cartao_online',
          valor: '20.00',
          status: pago ? 'pago' : 'pendente',
          checkout_url: pago ? null : 'http://localhost/m/tok?pagamento=pag-1',
          simulavel: true,
        })
      if (url.endsWith('/cardapio')) return json(cardapio)
      return json({ ...info(), loja: { ...info().loja, cartao_online: true } })
    })
    const w = await montar(f)
    expect(texto(w)).toContain('Aguardando a confirmação do cartão')
    expect(window.location.search).toBe('')
    await w.findAll('button').find((b) => b.text().startsWith('Simular aprovação'))!.trigger('click')
    await flushPromises()
    expect(texto(w)).toContain('no cartão confirmado')
  })
})
