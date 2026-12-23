import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { useAuth } from '@/shared/auth'
import PainelView from './PainelView.vue'
import type { PedidoPainel } from './painel'

const sockets: { onmessage: ((e: { data: string }) => void) | null }[] = []
class WsFalso {
  onmessage: ((e: { data: string }) => void) | null = null
  onclose = null
  constructor() {
    sockets.push(this)
  }
  close() {}
}

const pedido = (id: string, status: PedidoPainel['status'], min = 1): PedidoPainel => ({
  id,
  numero: Number(id.slice(1)),
  status,
  origem: 'qr',
  ponto: { tipo: 'mesa', identificador: `Mesa 0${id.slice(1)}` },
  nome_cliente: null,
  observacao: id === 'p1' ? 'sem pressa' : null,
  criado_em: new Date(Date.now() - min * 60_000).toISOString(),
  preparo_em: null,
  pronto_em: null,
  setores: ['chapa'],
  itens: [
    {
      id: `i${id}`,
      nome: 'Burger',
      quantidade: '2.000',
      unidade: 'un',
      adicionais: ['Bacon'],
      observacao: 'sem cebola',
      setor_preparo: 'chapa',
    },
  ],
})

const json = (c: unknown) => new Response(JSON.stringify(c), { status: 200 })

let lista: PedidoPainel[] = []
const chamadas: { url: string; init: RequestInit }[] = []

beforeEach(() => {
  setActivePinia(createPinia())
  const auth = useAuth()
  auth.token = 't'
  auth.usuario = { id: 'u', nome: 'Zé', email: 'z@t.br', perfil: 'cozinha', loja: null }
  sockets.length = 0
  chamadas.length = 0
  localStorage.clear()
  lista = [pedido('p1', 'recebido', 25), pedido('p2', 'em_preparo', 12), pedido('p3', 'pronto')]
  vi.stubGlobal('WebSocket', WsFalso)
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit = {}) => {
      chamadas.push({ url, init })
      if (init.method === 'PATCH') {
        const corpo = JSON.parse(init.body as string)
        return json({ ...lista[0], status: corpo.status })
      }
      return json({
        pedidos: lista,
        alerta_amarelo_min: 10,
        alerta_vermelho_min: 20,
        setores: ['cozinha', 'chapa', 'bar', 'balcao'],
        agora: new Date().toISOString(),
      })
    }),
  )
})
afterEach(() => vi.unstubAllGlobals())

async function montar() {
  const router = createRouter({ history: createMemoryHistory(), routes: [
      { path: '/', component: PainelView },
      { path: '/esgotados', name: 'esgotados', component: PainelView },
      { path: '/etiquetas', name: 'etiquetas', component: PainelView },
    ] })
  router.push('/')
  await router.isReady()
  const w = mount(PainelView, { global: { plugins: [router] } })
  await flushPromises()
  return w
}

describe('painel da cozinha', () => {
  it('mostra o kanban com alerta por tempo e observações', async () => {
    const w = await montar()
    const colunas = w.findAll('.coluna')
    expect(colunas.map((c) => c.find('h2').text())).toEqual(['Recebido 1', 'Em preparo 1', 'Pronto 1'])
    const atrasado = colunas[0].get('.cartao')
    expect(atrasado.classes()).toContain('atrasado')
    expect(atrasado.text()).toContain('Atrasado') // não depende só da cor
    expect(colunas[1].get('.cartao').classes()).toContain('atencao')
    expect(atrasado.text()).toContain('2×')
    expect(atrasado.text()).toContain('⚠ sem cebola')
    expect(atrasado.text()).toContain('⚠ sem pressa')
    // cozinha não vê "Entregue"
    expect(colunas[2].text()).not.toContain('Entregue')
  })

  it('risca o item feito e aumenta a letra, guardando no aparelho', async () => {
    const w = await montar()
    const item = w.get('.item')
    await item.trigger('click')
    expect(item.attributes('aria-pressed')).toBe('true')
    expect(item.text()).toContain('✓')
    expect(chamadas.some((c) => c.init.method === 'PATCH')).toBe(false)
    await w.findAll('button').find((b) => b.text() === 'Letra maior')!.trigger('click')
    const outra = await montar()
    expect(outra.get('.item').classes()).toContain('feito')
    expect(outra.get('.colunas').classes()).toContain('grande')
    await outra.get('.item').trigger('click')
    expect(outra.get('.item').classes()).not.toContain('feito')
  })

  it('repete o som só enquanto houver pedido em Recebido', async () => {
    const tocou = vi.fn()
    const param = { setValueAtTime() {}, exponentialRampToValueAtTime() {}, linearRampToValueAtTime() {} }
    const no = { gain: param, frequency: param, connect: () => no, start: tocou, stop() {} }
    class AudioFalso {
      currentTime = 0
      destination = {}
      async resume() {}
      async close() {}
      createGain = () => no
      createOscillator = () => no
    }
    vi.stubGlobal('AudioContext', AudioFalso)
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    const w = await montar()
    expect(w.find('.insistir').exists()).toBe(false)
    await w.findAll('button').find((b) => b.text().includes('Ativar som'))!.trigger('click')
    await flushPromises()
    tocou.mockClear()
    vi.advanceTimersByTime(60_000)
    expect(tocou).not.toHaveBeenCalled() // desligado por padrão
    await w.get('.insistir').trigger('click')
    vi.advanceTimersByTime(60_000)
    expect(tocou).toHaveBeenCalled()
    await w.get('.coluna .avancar').trigger('click')
    await flushPromises()
    tocou.mockClear()
    vi.advanceTimersByTime(60_000)
    expect(tocou).not.toHaveBeenCalled()
    w.unmount()
    vi.useRealTimers()
  })

  it('toque avança o status', async () => {
    const w = await montar()
    await w.get('.coluna .avancar').trigger('click')
    await flushPromises()
    const patch = chamadas.find((c) => c.init.method === 'PATCH')!
    expect(patch.url).toBe('/api/painel/pedidos/p1')
    expect(JSON.parse(patch.init.body as string)).toEqual({ status: 'em_preparo' })
    expect(w.findAll('.coluna')[1].text()).toContain('Mesa 01')
  })

  it('filtro de setor é lembrado e vai na consulta', async () => {
    const w = await montar()
    const bar = w.findAll('.setores button').find((b) => b.text() === 'Bar')!
    await bar.trigger('click')
    await flushPromises()
    expect(chamadas.at(-1)!.url).toBe('/api/painel/pedidos?setor=bar')
    expect(localStorage.getItem('rgc:painel:setor')).toBe('bar')
  })

  it('aviso em tempo real recarrega a lista', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout'] })
    const w = await montar()
    const antes = chamadas.length
    lista = [...lista, pedido('p4', 'recebido')]
    sockets[0].onmessage!({ data: JSON.stringify({ tipo: 'conectado', perfil: 'cozinha' }) })
    sockets[0].onmessage!({ data: JSON.stringify({ tipo: 'pedido.criado', status: 'recebido' }) })
    await vi.advanceTimersByTimeAsync(200)
    vi.useRealTimers()
    await flushPromises()
    expect(chamadas.length).toBe(antes + 1) // os dois avisos viram uma recarga só
    expect(w.findAll('.coluna')[0].text()).toContain('Mesa 04')
    expect(w.get('.conexao').text()).toContain('Ao vivo')
  })

  it('impressão automática imprime só os pedidos novos', async () => {
    const print = vi.fn()
    vi.stubGlobal('print', print)
    vi.useFakeTimers({ toFake: ['setTimeout'] })
    const w = await montar()
    const botao = w.findAll('button').find((b) => b.text().includes('Imprimir sozinho'))!
    await botao.trigger('click')
    expect(localStorage.getItem('rgc:painel:impressao-auto')).toBeTruthy()
    lista = [...lista, pedido('p4', 'recebido')]
    sockets[0].onmessage!({ data: JSON.stringify({ tipo: 'pedido.criado', status: 'recebido' }) })
    await vi.advanceTimersByTimeAsync(200)
    vi.useRealTimers()
    await flushPromises()
    expect(print).toHaveBeenCalledTimes(1) // p4 só; os que já estavam na tela não
  })
})
