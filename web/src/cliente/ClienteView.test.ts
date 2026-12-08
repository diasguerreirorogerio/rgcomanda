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
