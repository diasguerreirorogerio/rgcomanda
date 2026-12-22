import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import EsgotadosLista from './EsgotadosLista.vue'
import PausaPedidos from './PausaPedidos.vue'
import { aPreparar, type ItemPainel, type PedidoPainel } from './painel'

const json = (c: unknown) => new Response(JSON.stringify(c), { status: 200 })
afterEach(() => vi.unstubAllGlobals())

const item = (nome: string, quantidade: string, extra: Partial<ItemPainel> = {}): ItemPainel => ({
  id: `${nome}${quantidade}`,
  nome,
  quantidade,
  unidade: 'un',
  adicionais: [],
  observacao: null,
  setor_preparo: 'chapa',
  ...extra,
})
const pedido = (status: PedidoPainel['status'], itens: ItemPainel[]) =>
  ({ id: status, status, itens }) as PedidoPainel

describe('a preparar', () => {
  it('soma iguais, separa por adicional e observação e ignora prontos', () => {
    const r = aPreparar([
      pedido('recebido', [
        item('Burger', '2.000', { adicionais: ['Bacon', 'Ovo'] }),
        item('Suco', '1.000'),
      ]),
      pedido('em_preparo', [
        item('Burger', '1.000', { adicionais: ['Ovo', 'Bacon'] }),
        item('Burger', '1.000', { observacao: 'sem cebola' }),
      ]),
      pedido('pronto', [item('Suco', '9.000')]),
    ])
    expect(r.map((l) => [l.nome, l.quantidade, l.observacao])).toEqual([
      ['Burger', 3, null],
      ['Burger', 1, 'sem cebola'],
      ['Suco', 1, null],
    ])
  })
})

describe('pausa', () => {
  it('pausa pelo tempo escolhido e retoma', async () => {
    const corpos: unknown[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_: string, init: RequestInit) => {
        const corpo = JSON.parse(init.body as string)
        corpos.push(corpo)
        const ate = corpo.minutos ? new Date(Date.now() + 60_000).toISOString() : null
        return json({ pausada_ate: ate })
      }),
    )
    const w = mount(PausaPedidos, { props: { ate: null } })
    await w.get('select').setValue('30')
    await w.get('button').trigger('click')
    await flushPromises()
    await w.setProps({ ate: w.emitted('mudou')![0][0] as string })
    expect(w.text()).toContain('pausados até')
    await w.get('button').trigger('click')
    await flushPromises()
    expect(corpos).toEqual([{ minutos: 30 }, { minutos: 0 }])
    expect(w.emitted('mudou')![1]).toEqual([null])
    w.unmount()
  })
})

describe('esgotados', () => {
  it('marca que acabou hoje e devolve ao cardápio', async () => {
    const puts: [string, unknown][] = []
    const burger = {
      id: 'b',
      nome: 'Pão de queijo',
      categoria: 'Salgados',
      disponivel: true,
      volta_em: null as string | null,
      por_estoque: false,
    }
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit = {}) => {
        if (init.method === 'PUT') {
          const c = JSON.parse(init.body as string)
          puts.push([url, c])
          return json({
            ...burger,
            categoria: null,
            disponivel: c.disponivel,
            volta_em: c.disponivel ? null : '2026-05-11T08:00:00Z',
          })
        }
        return json(url.endsWith('/pausa') ? { pausada_ate: null } : [burger])
      }),
    )
    const w = mount(EsgotadosLista)
    await flushPromises()
    await w.get('input[type=search]').setValue('pao')
    const botao = (t: string) => w.findAll('button').find((b) => b.text() === t)!
    await botao('Acabou hoje').trigger('click')
    await flushPromises()
    expect(puts[0]).toEqual([
      '/api/painel/produtos/b/disponibilidade',
      { disponivel: false, so_hoje: true },
    ])
    expect(w.text()).toContain('Esgotados (1)')
    expect(w.text()).toContain('Volta sozinho em')
    await botao('Voltou').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('Esgotados (0)')
    expect(w.text()).toContain('Salgados')
    w.unmount()
  })
})
