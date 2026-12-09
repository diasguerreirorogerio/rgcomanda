import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import RelatoriosView from './RelatoriosView.vue'

const json = (corpo: unknown) =>
  new Response(JSON.stringify(corpo), { status: 200, headers: { 'Content-Type': 'application/json' } })

const dados = {
  resumo: {
    de: '2026-12-01',
    ate: '2026-12-02',
    pedidos: 3,
    vendas: '53.00',
    contas_fechadas: 2,
    ticket_medio: '26.50',
    tempo_medio_preparo_min: 12.5,
    itens_cancelados: 1,
    valor_cancelado: '6.50',
  },
  dias: [
    { dia: '2026-12-01', pedidos: 1, total: '13.00' },
    { dia: '2026-12-02', pedidos: 2, total: '40.00' },
  ],
  horas: Array.from({ length: 24 }, (_, h) => ({ hora: h, pedidos: h === 12 ? 3 : 0, total: h === 12 ? '53.00' : '0.00' })),
  produtos: [{ produto: 'Burger', quantidade: '2', total: '40.00', vezes: 1 }],
  origem: [{ origem: 'qr', nome: 'QR Code', pedidos: 3, total: '53.00' }],
  pagamentos: [],
  cancelamentos: [{ quando: '2026-12-02T12:30-03:00', pedido: 7, item: 'Refri', quantidade: '1', valor: '6.50', motivo: 'Desistiu', por: 'Ana' }],
}

afterEach(() => vi.unstubAllGlobals())

describe('relatórios', () => {
  it('mostra resumo, gráficos e tabelas; troca o período', async () => {
    const f = vi.fn(async () => json(dados))
    vi.stubGlobal('fetch', f)
    const w = mount(RelatoriosView)
    await flushPromises()
    const t = w.text().replace(/ /g, ' ')
    expect(t).toContain('R$ 53,00')
    expect(t).toContain('R$ 26,50')
    expect(t).toContain('12,5 min')
    expect(t).toContain('Burger')
    expect(t).toContain('Desistiu')
    expect(w.findAll('.barras')[0].findAll('.barra')).toHaveLength(2)
    expect(w.findAll('.barras')[1].findAll('.barra')).toHaveLength(1) // só as horas com movimento

    await w.get('input[name=de]').setValue('2026-11-01')
    await w.get('input[name=ate]').setValue('2026-11-30')
    await w.get('form.filtro').trigger('submit')
    await flushPromises()
    expect(f).toHaveBeenLastCalledWith('/api/admin/relatorios?de=2026-11-01&ate=2026-11-30', expect.anything())
  })
})
