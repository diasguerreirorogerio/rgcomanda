import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import EstoqueView from './EstoqueView.vue'
import OnlineView from './OnlineView.vue'

const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } })

const pao = {
  id: 'i1',
  nome: 'Pão',
  unidade: 'un',
  saldo: '3',
  estoque_minimo: '5',
  baixo: true,
  ativo: true,
  em_uso: true,
}

afterEach(() => vi.unstubAllGlobals())

describe('estoque', () => {
  it('lista insumos, avisa estoque baixo e registra entrada', async () => {
    const chamadas: { url: string; init: RequestInit }[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit = {}) => {
        chamadas.push({ url, init })
        if (url.endsWith('/movimentos') && init.method === 'POST')
          return json({ ...pao, saldo: '13', baixo: false }, 201)
        if (url.includes('/admin/estoque/insumos')) return json([pao])
        if (url.includes('/admin/estoque/fichas')) return json({ produtos: [], opcoes: [] })
        if (url.includes('/admin/produtos') || url.includes('/admin/adicionais')) return json([])
        return json({}, 503)
      }),
    )
    const w = mount(EstoqueView)
    await flushPromises()
    expect(w.text()).toContain('Estoque baixo: Pão (3)')
    await w
      .findAll('button')
      .find((b) => b.text() === '+ Entrada')!
      .trigger('click')
    await w.get('.dialogo input').setValue('10')
    await w.get('.dialogo').trigger('submit')
    await flushPromises()
    const post = chamadas.find((c) => c.init.method === 'POST')!
    expect(post.url).toContain('/admin/estoque/insumos/i1/movimentos')
    expect(JSON.parse(post.init.body as string)).toEqual({
      tipo: 'entrada',
      quantidade: '10',
      motivo: null,
    })
    expect(w.text()).toContain('Pão agora com 13')
  })

  it('entrada com validade cria lote e a aba Validades lista e descarta', async () => {
    const chamadas: { url: string; init: RequestInit }[] = []
    const lote = {
      id: 'l1',
      insumo_id: 'i1',
      insumo: 'Pão',
      unidade: 'un',
      codigo: 'A7',
      validade: '2026-12-22',
      saldo: '10',
      dias_para_vencer: 2,
      vencido: false,
    }
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit = {}) => {
        chamadas.push({ url, init })
        if (url.endsWith('/movimentos') && init.method === 'POST')
          return json({ ...pao, saldo: '13', baixo: false }, 201)
        if (url.endsWith('/descartar')) return json({ ok: true })
        if (url.includes('/admin/estoque/validades')) return json({ aviso_validade_dias: 3, lotes: [lote] })
        if (url.includes('/admin/estoque/insumos')) return json([pao])
        if (url.includes('/admin/estoque/fichas')) return json({ produtos: [], opcoes: [] })
        if (url.includes('/admin/produtos') || url.includes('/admin/adicionais')) return json([])
        return json({}, 503)
      }),
    )
    vi.stubGlobal('confirm', () => true)
    const w = mount(EstoqueView)
    await flushPromises()
    await w
      .findAll('button')
      .find((b) => b.text() === '+ Entrada')!
      .trigger('click')
    const campos = w.findAll('.dialogo input')
    await campos[0]!.setValue('10')
    await w.get('.dialogo input[type=date]').setValue('2026-12-22')
    await campos[campos.length - 1]!.setValue(' A7 ')
    await w.get('.dialogo').trigger('submit')
    await flushPromises()
    const post = chamadas.find((c) => c.init.method === 'POST')!
    expect(JSON.parse(post.init.body as string)).toMatchObject({ validade: '2026-12-22', lote: 'A7' })

    await w
      .findAll('button')
      .find((b) => b.text().includes('Validades'))!
      .trigger('click')
    await flushPromises()
    expect(w.text()).toContain('22/12/2026')
    expect(w.text()).toContain('A7')
    await w
      .findAll('button')
      .find((b) => b.text().includes('Descartar'))!
      .trigger('click')
    await flushPromises()
    expect(chamadas.some((c) => c.url.endsWith('/admin/estoque/lotes/l1/descartar'))).toBe(true)
  })
})

describe('pedido online (admin)', () => {
  it('adiciona bairro e salva com valores normalizados', async () => {
    const cfg = {
      ativo: true,
      retirada: true,
      entrega: true,
      bairros: [],
      pedido_minimo: '0.00',
      tempo_retirada_min: 20,
      tempo_entrega_min: 50,
      pagamento: 'na_entrega',
      link: 'https://x/p/loja',
      pix_ativo: false,
    }
    let corpo: Record<string, unknown> | null = null
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url: string, init: RequestInit = {}) => {
        if (init.method === 'PUT') {
          corpo = JSON.parse(init.body as string)
          return json({ ...cfg, ...corpo })
        }
        return json(cfg)
      }),
    )
    const w = mount(OnlineView)
    await flushPromises()
    expect(w.text()).toContain('https://x/p/loja')
    const novo = w.findAll('.novo input')
    await novo[0].setValue('Centro')
    await novo[1].setValue('5,5')
    await w
      .findAll('button')
      .find((b) => b.text() === 'Adicionar bairro')!
      .trigger('click')
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(corpo!.bairros).toEqual([{ nome: 'Centro', taxa: '5.50' }])
    expect(corpo!.pedido_minimo).toBe('0.00')
    expect(corpo).not.toHaveProperty('link')
    expect(w.text()).toContain('Pedido online salvo')
  })
})
