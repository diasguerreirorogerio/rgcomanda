import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { useAuth } from '@/shared/auth'
import AtendenteView from './AtendenteView.vue'
import AvisosView from './AvisosView.vue'
import LancarView from './LancarView.vue'
import MesasView from './MesasView.vue'
import ReservasView from './ReservasView.vue'
import SessaoView from './SessaoView.vue'
import { avisoChama, ordenarMesas, type Mesa, type SessaoResumo } from './salao'

// --- Funções puras --------------------------------------------------------------------

const resumo = (extra: Partial<SessaoResumo> = {}): SessaoResumo => ({
  id: 's1',
  status: 'aberta',
  aberta_em: new Date().toISOString(),
  nome_cliente: null,
  pessoas: null,
  total: '22.00',
  total_pago: '0.00',
  parada: false,
  chamados: [],
  aguardando: 0,
  prontos: 0,
  ...extra,
})

const mesa = (identificador: string, situacao: Mesa['situacao'], sessoes: SessaoResumo[] = []): Mesa => ({
  id: `m-${identificador}`,
  tipo: 'mesa',
  identificador,
  situacao,
  sessoes,
})

describe('salão: regras de exibição', () => {
  it('ordena: pede ação, chamado, conta, ocupada, livre; depois por número', () => {
    const lista = ordenarMesas([
      mesa('Mesa 10', 'livre'),
      mesa('Mesa 2', 'livre'),
      mesa('Mesa 3', 'ocupada', [resumo()]),
      mesa('Mesa 4', 'conta', [resumo()]),
      mesa('Mesa 5', 'chamado', [resumo()]),
      mesa('Mesa 6', 'ocupada', [resumo({ aguardando: 1 })]),
    ])
    expect(lista.map((m) => m.identificador)).toEqual([
      'Mesa 6',
      'Mesa 5',
      'Mesa 4',
      'Mesa 3',
      'Mesa 2',
      'Mesa 10',
    ])
  })

  it('som e vibração só no que pede alguém no salão', () => {
    expect(avisoChama({ tipo: 'chamado.criado' })).toBe(true)
    expect(avisoChama({ tipo: 'pedido.criado', status: 'aguardando_confirmacao' })).toBe(true)
    expect(avisoChama({ tipo: 'pedido.atualizado', status: 'pronto' })).toBe(true)
    expect(avisoChama({ tipo: 'pedido.criado', status: 'recebido' })).toBe(false)
    expect(avisoChama({ tipo: 'sessao.atualizada' })).toBe(false)
  })
})

// --- Telas --------------------------------------------------------------------------------

class WsFalso {
  static ultimos: WsFalso[] = []
  onmessage: ((e: { data: string }) => void) | null = null
  onclose = null
  constructor() {
    WsFalso.ultimos.push(this)
  }
  close() {}
}

const json = (c: unknown, status = 200) => new Response(JSON.stringify(c), { status })

const item = (id: string, nome: string, total: string, status = 'normal') => ({
  id,
  produto_id: 'p',
  nome,
  quantidade: '1.000',
  unidade: 'un',
  preco_unitario: total,
  adicionais: [],
  total,
  observacao: null,
  status,
  motivo_cancelamento: status === 'cancelado' ? 'Lançado errado' : null,
})

const pedidoAguardando = {
  id: 'pa',
  numero: 7,
  status: 'aguardando_confirmacao',
  origem: 'qr',
  total: '20.00',
  observacao: null,
  criado_em: new Date().toISOString(),
  itens: [item('i1', 'Burger', '20.00')],
}

const sessaoDetalhe = () => ({
  id: 's1',
  status: 'aberta',
  nome_cliente: null,
  pessoas: 2,
  aberta_em: new Date().toISOString(),
  subtotal: '26.00',
  taxa_servico: '2.60',
  desconto: '0.00',
  total: '28.60',
  total_pago: '0.00',
  chamados: [],
  ponto: { id: 'm-Mesa 01', tipo: 'mesa', identificador: 'Mesa 01' },
  pedidos: [
    pedidoAguardando,
    {
      ...pedidoAguardando,
      id: 'pb',
      numero: 8,
      status: 'pronto',
      origem: 'atendente',
      total: '6.00',
      itens: [item('i2', 'Refri', '6.00'), item('i3', 'Batata', '9.00', 'cancelado')],
    },
    {
      ...pedidoAguardando,
      id: 'pc',
      numero: 9,
      status: 'recebido',
      origem: 'qr',
      total: '0.00',
      itens: [item('i4', 'Pão', '0.00')],
    },
  ],
})

const mesas = (): Mesa[] => [
  mesa('Mesa 01', 'ocupada', [resumo({ aguardando: 1, prontos: 1, pessoas: 2, total: '28.60' })]),
  mesa('Mesa 02', 'livre'),
  mesa('Mesa 03', 'conta', [resumo({ id: 's3', total: '50.00', nome_cliente: 'Bia' })]),
  { id: 'b1', tipo: 'balcao', identificador: 'Balcão', situacao: 'ocupada', sessoes: [resumo({ id: 'sb' })] },
]

const avisos = () => [
  { ...pedidoAguardando, sessao_id: 's1', pronto_em: null, ponto: { id: 'm-Mesa 01', tipo: 'mesa', identificador: 'Mesa 01' } },
  {
    ...pedidoAguardando,
    id: 'pb',
    numero: 8,
    status: 'pronto',
    sessao_id: 's1',
    pronto_em: new Date().toISOString(),
    ponto: { id: 'm-Mesa 01', tipo: 'mesa', identificador: 'Mesa 01' },
  },
]

const cardapio = {
  loja: { nome: 'Loja', fuso: 'America/Sao_Paulo' },
  destaques: [],
  categorias: [
    {
      id: 'c1',
      nome: 'Bebidas',
      horario_disponivel: null,
      disponivel_agora: true,
      produtos: [
        {
          id: 'refri',
          nome: 'Refri',
          descricao: null,
          preco: '6.00',
          unidade: 'un',
          foto_url: null,
          foto_thumb_url: null,
          disponivel: true,
          destaque: false,
          grupos: [],
          sugestoes: [],
        },
        {
          id: 'suco',
          nome: 'Suco',
          descricao: null,
          preco: '8.00',
          unidade: 'un',
          foto_url: null,
          foto_thumb_url: null,
          disponivel: false,
          destaque: false,
          grupos: [],
          sugestoes: [],
        },
      ],
    },
  ],
}

let chamadas: { url: string; init: RequestInit }[] = []

beforeEach(() => {
  setActivePinia(createPinia())
  const auth = useAuth()
  auth.token = 't'
  auth.usuario = { id: 'u', nome: 'Ana', email: 'a@t.br', perfil: 'atendente', loja: null }
  chamadas = []
  WsFalso.ultimos = []
  sessionStorage.clear()
  localStorage.clear()
  vi.stubGlobal('WebSocket', WsFalso)
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit = {}) => {
      chamadas.push({ url, init })
      if (url === '/api/atendente/mesas') return json(mesas())
      if (url === '/api/atendente/chamados')
        return json([
          { id: 'c1', tipo: 'garcom', sessao_id: 's1', ponto: { tipo: 'mesa', identificador: 'Mesa 01' }, criado_em: new Date().toISOString() },
        ])
      if (url === '/api/atendente/pedidos') return json(avisos())
      if (url === '/api/atendente/cardapio') return json(cardapio)
      if (url.startsWith('/api/atendente/reservas?'))
        return json({
          dia: '2026-12-18',
          ativo: true,
          reservas: [
            {
              id: 'r1',
              nome: 'Carla',
              telefone: '62999990000',
              pessoas: 4,
              inicio: '2026-12-18T23:00:00Z',
              status: 'pendente',
              observacao: 'Aniversário',
              ponto_id: null,
              mesa: null,
            },
          ],
        })
      if (url.endsWith('/pedidos') && init.method === 'POST')
        return json(
          { pedido: { ...pedidoAguardando, numero: 9, status: 'pronto' }, sessao: sessaoDetalhe() },
          201,
        )
      if (url.startsWith('/api/atendente/sessoes/s1') || url.startsWith('/api/atendente/itens') || url.startsWith('/api/atendente/pedidos'))
        return json(sessaoDetalhe())
      return json({})
    }),
  )
})
afterEach(() => vi.unstubAllGlobals())

async function montar(caminho: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      {
        path: '/atendente',
        component: AtendenteView,
        children: [
          { path: '', name: 'atendente', component: MesasView },
          { path: 'avisos', name: 'atendente-avisos', component: AvisosView },
          { path: 'reservas', name: 'atendente-reservas', component: ReservasView },
          { path: 'fila', name: 'atendente-fila', component: ReservasView },
          { path: 'esgotados', name: 'atendente-esgotados', component: ReservasView },
          { path: 'conta/:id', name: 'atendente-sessao', component: SessaoView, props: true },
          { path: 'lancar/:pontoId', name: 'atendente-lancar', component: LancarView, props: true },
        ],
      },
    ],
  })
  router.push(caminho)
  await router.isReady()
  const w = mount({ template: '<RouterView />' }, { global: { plugins: [router] }, attachTo: document.body })
  await flushPromises()
  return { w, router }
}

const corpo = (c: { init: RequestInit }) => JSON.parse(c.init.body as string)

describe('mesas', () => {
  it('mostra situação em texto, valor e o que pede ação', async () => {
    const { w } = await montar('/atendente')
    const cartoes = w.findAll('.mesa')
    expect(cartoes.map((c) => c.attributes('data-teste'))).toEqual(['Mesa 01', 'Mesa 03', 'Mesa 02'])
    expect(cartoes[0].text()).toContain('Ocupada')
    expect(cartoes[0].text()).toContain('1 a confirmar')
    expect(cartoes[0].text()).toContain('2 pessoas')
    expect(cartoes[1].text()).toContain('Conta pedida')
    expect(cartoes[2].text()).toContain('Livre')
    expect(cartoes[2].attributes('href')).toBe('/atendente/lancar/m-Mesa%2002')
    expect(cartoes[0].attributes('href')).toBe('/atendente/conta/s1')
    expect(w.text()).toContain('Balcão')
    // Selo de avisos: 1 a confirmar + 1 chamado + 1 pronto
    expect(w.get('.selo').text()).toBe('3')
    w.unmount()
  })

  it('filtra só livres', async () => {
    const { w } = await montar('/atendente')
    await w.findAll('.filtros button').find((b) => b.text() === 'Livres')!.trigger('click')
    expect(w.findAll('.mesa').map((c) => c.attributes('data-teste'))).toEqual(['Mesa 02'])
    w.unmount()
  })
})

describe('avisos', () => {
  it('confirma pedido do QR e atende chamado', async () => {
    const { w } = await montar('/atendente/avisos')
    expect(w.text()).toContain('Mesa 01 · #007')
    await w.findAll('button').find((b) => b.text() === 'Confirmar')!.trigger('click')
    await flushPromises()
    expect(chamadas.some((c) => c.url === '/api/atendente/pedidos/pa/confirmar' && c.init.method === 'POST')).toBe(true)
    await w.findAll('button').find((b) => b.text() === 'Atendido')!.trigger('click')
    await flushPromises()
    const patch = chamadas.find((c) => c.url === '/api/atendente/chamados/c1')!
    expect(corpo(patch)).toEqual({ status: 'atendido' })
    w.unmount()
  })

  it('recusar exige motivo', async () => {
    const { w } = await montar('/atendente/avisos')
    await w.findAll('button').find((b) => b.text() === 'Recusar')!.trigger('click')
    const enviar = w.get('form[role="dialog"] button[type="submit"]')
    expect(enviar.attributes('disabled')).toBeDefined()
    await w.get('textarea').setValue('Pedido falso')
    expect(enviar.attributes('disabled')).toBeUndefined()
    await w.get('form[role="dialog"]').trigger('submit')
    await flushPromises()
    const post = chamadas.find((c) => c.url === '/api/atendente/pedidos/pa/cancelar')!
    expect(corpo(post)).toEqual({ motivo: 'Pedido falso' })
    expect(w.find('form[role="dialog"]').exists()).toBe(false)
    w.unmount()
  })
})

describe('conta da mesa', () => {
  it('mostra pedidos, itens cancelados com motivo e totais', async () => {
    const { w } = await montar('/atendente/conta/s1')
    expect(w.text()).toContain('Mesa 01')
    expect(w.text()).toContain('Aguardando confirmação')
    expect(w.text()).toContain('Cancelado: Lançado errado')
    expect(w.get('.totais').text()).toContain('28,60')
    // Chamado aberto desta mesa aparece com botão
    expect(w.text()).toContain('Chamou o garçom')
    w.unmount()
  })

  it('entrega direto, sem a cozinha passar por pronto', async () => {
    const { w } = await montar('/atendente/conta/s1')
    const pc = w.findAll('article').find((a) => a.text().includes('#009'))!
    await pc.findAll('button').find((b) => b.text() === 'Entregue')!.trigger('click')
    await flushPromises()
    const patch = chamadas.find((c) => c.url === '/api/painel/pedidos/pc')!
    expect(corpo(patch)).toEqual({ status: 'entregue' })
    // Aguardando confirmação não tem "Entregue".
    const pa = w.findAll('article').find((a) => a.text().includes('#007'))!
    expect(pa.findAll('button').some((b) => b.text() === 'Entregue')).toBe(false)
    w.unmount()
  })

  it('cancela item com motivo', async () => {
    const { w } = await montar('/atendente/conta/s1')
    await w.get('button[aria-label="Cancelar Refri"]').trigger('click')
    await w.findAll('.sugestoes button').find((b) => b.text() === 'Cliente desistiu')!.trigger('click')
    await w.get('form[role="dialog"]').trigger('submit')
    await flushPromises()
    const post = chamadas.find((c) => c.url === '/api/atendente/itens/i2/cancelar')!
    expect(corpo(post)).toEqual({ motivo: 'Cliente desistiu' })
    w.unmount()
  })

  it('transfere só para mesa livre ou balcão', async () => {
    const { w } = await montar('/atendente/conta/s1')
    await w.findAll('.acoes button').find((b) => b.text() === 'Transferir')!.trigger('click')
    const opcoes = w.findAll('.opcoes button').map((b) => b.text())
    expect(opcoes).toEqual(['Mesa 02', 'Balcão'])
    await w.findAll('.opcoes button')[0].trigger('click')
    await flushPromises()
    const post = chamadas.find((c) => c.url === '/api/atendente/sessoes/s1/transferir')!
    expect(corpo(post)).toEqual({ ponto_id: 'm-Mesa 02' })
    w.unmount()
  })

  it('junta outras contas nesta', async () => {
    const { w } = await montar('/atendente/conta/s1')
    await w.findAll('.acoes button').find((b) => b.text() === 'Juntar mesas')!.trigger('click')
    const marcar = w.findAll('.marcar')
    expect(marcar.map((m) => m.text())).toEqual([
      expect.stringContaining('Mesa 03 (Bia)'),
      expect.stringContaining('Balcão'),
    ])
    await marcar[0].get('input').setValue(true)
    await w.findAll('.painel button').find((b) => b.text().startsWith('Juntar'))!.trigger('click')
    await flushPromises()
    const post = chamadas.find((c) => c.url === '/api/atendente/sessoes/juntar')!
    expect(corpo(post)).toEqual({ destino_id: 's1', origens: ['s3'] })
    w.unmount()
  })
})

describe('lançar pedido', () => {
  it('envia pela sessão com chave de idempotência e mostra o número', async () => {
    const { w } = await montar('/atendente/lancar/m-Mesa%2001?sessao=s1')
    expect(w.text()).toContain('Lançar pedido · Mesa 01')
    const botoes = w.findAll('.produto')
    expect(botoes[1].attributes('disabled')).toBeDefined() // suco indisponível
    await botoes[0].trigger('click')
    await w.findAll('button').find((b) => b.text().startsWith('Adicionar'))!.trigger('click')
    await w.get('.barra button').trigger('click')
    await w.findAll('button').find((b) => b.text().includes('Enviar pedido'))!.trigger('click')
    await flushPromises()
    const post = chamadas.find((c) => c.url === '/api/atendente/sessoes/s1/pedidos')!
    expect(corpo(post).itens).toEqual([
      { produto_id: 'refri', quantidade: '1', opcoes: [], observacao: null },
    ])
    expect((post.init.headers as Record<string, string>)['Idempotency-Key']).toBeTruthy()
    expect(w.text()).toContain('Pedido 009 lançado')
    w.unmount()
  })

  it('sem internet guarda o pedido no aparelho e reenvia com a mesma chave', async () => {
    const fetchNormal = globalThis.fetch as unknown as (u: string, i?: RequestInit) => Promise<Response>
    const { w } = await montar('/atendente/lancar/m-Mesa%2001?sessao=s1')
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit = {}) => {
        if (init.method === 'POST') {
          chamadas.push({ url, init })
          throw new TypeError('offline')
        }
        return fetchNormal(url, init)
      }),
    )
    await w.findAll('.produto')[0].trigger('click')
    await w.findAll('button').find((b) => b.text().startsWith('Adicionar'))!.trigger('click')
    await w.get('.barra button').trigger('click')
    await w.findAll('button').find((b) => b.text().includes('Enviar pedido'))!.trigger('click')
    await flushPromises()
    expect(w.text()).toContain('Pedido guardado no aparelho')
    expect(w.text()).toContain('1 pedido guardado')
    const chave = (chamadas.at(-1)!.init.headers as Record<string, string>)['Idempotency-Key']

    vi.stubGlobal('fetch', fetchNormal)
    await w.findAll('button').find((b) => b.text() === 'Enviar agora')!.trigger('click')
    await flushPromises()
    const reenvio = chamadas.at(-1)!
    expect(reenvio.url).toBe('/api/atendente/sessoes/s1/pedidos')
    expect((reenvio.init.headers as Record<string, string>)['Idempotency-Key']).toBe(chave)
    expect(w.text()).not.toContain('pedido guardado')
    w.unmount()
  })
})

describe('reservas', () => {
  it('lista as do dia e confirma', async () => {
    const { w } = await montar('/atendente/reservas')
    expect(w.text()).toContain('Carla')
    expect(w.text()).toContain('4 pessoas')
    expect(w.text()).toContain('A confirmar')
    const confirmar = w.findAll('button').find((b) => b.text() === 'Confirmar')!
    await confirmar.trigger('click')
    await flushPromises()
    const patch = chamadas.find((c) => c.url === '/api/atendente/reservas/r1' && c.init.method === 'PATCH')!
    expect(corpo(patch)).toEqual({ status: 'confirmada' })
  })
})

describe('garçom da mesa', () => {
  it('assume a mesa para si', async () => {
    const { w } = await montar('/atendente/conta/s1')
    const assumir = w.findAll('button').find((b) => b.text() === 'Assumir mesa')
    expect(assumir).toBeTruthy()
    await assumir!.trigger('click')
    await flushPromises()
    const put = chamadas.find((c) => c.url === '/api/atendente/sessoes/s1/garcom')!
    expect(put.init.method).toBe('PUT')
    expect(corpo(put)).toEqual({ usuario_id: 'u' })
  })
})
