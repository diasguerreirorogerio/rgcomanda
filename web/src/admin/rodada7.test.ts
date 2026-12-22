/** Pedido agendado, ambientes, clientes frequentes, aparelhos e contas fechadas. */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import MesasView from '@/atendente/MesasView.vue'
import { useSalao, type Mesa } from '@/atendente/salao'
import ContasFechadas from '@/caixa/ContasFechadas.vue'
import HorarioPedido from '@/cliente/HorarioPedido.vue'
import { alertaDoPedido, esperaHora, naFilaDesde, type PedidoPainel } from '@/painel/painel'
import AparelhosCard from '@/shared/AparelhosCard.vue'
import FidelidadeView from './FidelidadeView.vue'

const json = (corpo: unknown) =>
  new Response(JSON.stringify(corpo), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
const texto = (t: string) => t.replace(/\u00a0/g, ' ')

beforeEach(() => {
  setActivePinia(createPinia())
  localStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())

describe('pedido com hora marcada', () => {
  const H1 = '2026-01-06T22:30:00+00:00'
  const H2 = '2026-01-08T21:30:00+00:00'

  async function montar(soAgendado: boolean, modelValue: string | null = null) {
    const fetch = vi.fn(async (_: string) =>
      json([
        { data: '2026-01-06', horarios: [H1] },
        { data: '2026-01-08', horarios: [H2] },
      ]),
    )
    vi.stubGlobal('fetch', fetch)
    // Dono do v-model, como o carrinho.
    const valor = ref(modelValue)
    const dono = mount(
      defineComponent(
        () => () =>
          h(HorarioPedido, {
            token: 'qr',
            modalidade: 'retirada',
            soAgendado,
            fuso: 'America/Sao_Paulo',
            modelValue: valor.value,
            'onUpdate:modelValue': (v: string | null) => (valor.value = v),
          }),
      ),
    )
    const w = dono.getComponent(HorarioPedido)
    await flushPromises()
    return { w, fetch }
  }

  it('começa em "o quanto antes" e só busca horários ao marcar', async () => {
    const { w, fetch } = await montar(false)
    expect(w.props('modelValue')).toBeNull()
    expect(fetch).not.toHaveBeenCalled()
    await w.findAll('input[type=radio]')[1].setValue(true)
    await flushPromises()
    expect(w.props('modelValue')).toBe('') // falta escolher: o carrinho não envia
    expect(w.get('select[name=hora]').text()).toContain('19:30')
    await w.get('select[name=hora]').setValue(H1)
    expect(w.props('modelValue')).toBe(H1)
    await w.get('select[name=dia]').setValue('2026-01-08')
    expect(w.props('modelValue')).toBe('')
    expect(w.get('select[name=hora]').text()).toContain('18:30')
  })

  it('loja fechada: só com hora marcada', async () => {
    const { w } = await montar(true)
    expect(w.text()).not.toContain('O quanto antes')
    expect(w.props('modelValue')).toBe('')
  })

  it('a cozinha só conta o tempo a partir da hora de preparar', () => {
    const p = {
      status: 'recebido',
      criado_em: '2026-01-06T10:00:00Z',
      entrega: {
        modalidade: 'retirada',
        bairro: null,
        agendado_para: H1,
        preparar_em: '2026-01-06T22:10:00Z',
      },
    } as unknown as PedidoPainel
    const antes = Date.parse('2026-01-06T22:00:00Z')
    const depois = Date.parse('2026-01-06T22:15:00Z')
    expect(esperaHora(p, antes)).toBe(true)
    expect(esperaHora(p, depois)).toBe(false)
    expect(esperaHora({ ...p, status: 'em_preparo' }, antes)).toBe(false)
    expect(naFilaDesde(p)).toBe('2026-01-06T22:10:00Z')
    expect(alertaDoPedido(p, depois, 10, 20)).toBe('normal')
    expect(alertaDoPedido({ ...p, entrega: null }, depois, 10, 20)).toBe('atrasado')
  })
})

describe('ambientes do salão', () => {
  it('filtra as mesas e lembra a escolha no aparelho', async () => {
    const mesa = (id: string, ambiente: string | null): Mesa => ({
      id,
      tipo: 'mesa',
      identificador: id,
      ambiente,
      situacao: 'livre',
      sessoes: [],
    })
    useSalao().mesas = [mesa('Mesa 01', 'Salão'), mesa('Mesa 02', 'Varanda'), mesa('Mesa 03', null)]
    const vazio = { template: '<div />' }
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', component: vazio },
        { path: '/s/:id', name: 'atendente-sessao', component: vazio },
        { path: '/l/:pontoId', name: 'atendente-lancar', component: vazio },
      ],
    })
    const abrir = () => mount(MesasView, { global: { plugins: [router] } })
    const w = abrir()
    expect(w.findAll('.mesa')).toHaveLength(3)
    const varanda = w.findAll('.ambientes button').find((b) => b.text() === 'Varanda')!
    await varanda.trigger('click')
    expect(w.findAll('.mesa').map((m) => m.attributes('data-teste'))).toEqual(['Mesa 02'])
    expect(abrir().findAll('.mesa')).toHaveLength(1)
    // Ambiente que deixou de existir não esconde as mesas.
    useSalao().mesas = [mesa('Mesa 01', null)]
    expect(abrir().findAll('.mesa')).toHaveLength(1)
  })
})

describe('clientes da fidelidade', () => {
  it('filtra os sumidos', async () => {
    const urls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        urls.push(url)
        if (url.includes('/clientes'))
          return json([
            {
              id: 'c',
              telefone: '62911110000',
              nome: 'Bia',
              saldo: '0.00',
              visitas: 2,
              gasto: '100.00',
              ultima_visita_em: '2026-01-06T22:30:00Z',
            },
          ])
        return json({ ativo: true, pct: '5', validade_dias: 90, resgate_minimo: '0.00' })
      }),
    )
    const w = mount(FidelidadeView, { global: { stubs: { AniversarioCard: true } } })
    await flushPromises()
    await w
      .findAll('.filtros button')
      .find((b) => b.text() === 'Sumidos')!
      .trigger('click')
    await flushPromises()
    expect(urls.at(-1)).toBe('/api/admin/fidelidade/clientes?filtro=sumidos')
    expect(texto(w.get('tbody').text())).toContain('R$ 100,00')
  })
})

describe('aparelhos conectados', () => {
  it('não oferece encerrar o próprio e encerra o outro', async () => {
    const a = (id: string, atual: boolean) => ({
      id,
      aparelho: atual ? 'Chrome · Windows' : 'Chrome · Android',
      entrou_em: '2026-01-06T22:30:00Z',
      ultimo_uso_em: '2026-01-06T22:30:00Z',
      atual,
    })
    let lista = [a('a1', true), a('a2', false)]
    const fetch = vi.fn(async (url: string, init: RequestInit = {}) => {
      if (init.method === 'DELETE') {
        lista = lista.filter((x) => !url.endsWith(x.id))
        return new Response(null, { status: 204 })
      }
      return json(lista)
    })
    vi.stubGlobal('fetch', fetch)
    const w = mount(AparelhosCard)
    await flushPromises()
    expect(w.findAll('li button')).toHaveLength(1)
    await w.get('li button').trigger('click')
    await flushPromises()
    expect(fetch.mock.calls.some(([u]) => u === '/api/auth/aparelhos/a2')).toBe(true)
    expect(w.findAll('li')).toHaveLength(1)
  })
})

describe('contas fechadas no caixa', () => {
  it('lista ao abrir e pede para ver a conta', async () => {
    const conta = {
      id: 's9',
      identificador: 'Mesa 09',
      nome_cliente: null,
      total: '30.00',
      fechada_em: '2026-01-06T22:30:00Z',
    }
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => json([conta])),
    )
    const w = mount(ContasFechadas)
    await w.get('button').trigger('click')
    await flushPromises()
    await w.get('.linha').trigger('click')
    expect(w.emitted('abrir')).toEqual([['s9']])
  })
})
