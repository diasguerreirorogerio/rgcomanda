import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import FidelidadeCartao from './FidelidadeCartao.vue'
import type { Sessao } from './tipos'

const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } })

const sessao: Sessao = {
  id: 's1',
  status: 'aberta',
  nome_cliente: null,
  subtotal: '50.00',
  taxa_servico: '0.00',
  desconto: '0.00',
  total: '50.00',
  total_pago: '0.00',
  pedidos: [],
  chamados: [],
  fidelidade: null,
}
const config = { pct: '10.00', validade_dias: 90, resgate_minimo: '5.00' }

function montar(s: Sessao = sessao) {
  return mount(FidelidadeCartao, {
    props: {
      token: 'tok-1234567890abcdefgh',
      config,
      sessao: s,
      cabecalhos: { 'X-Sessao': 'abc' },
    },
    global: { stubs: { RouterLink: RouterLinkStub } },
  })
}

afterEach(() => vi.unstubAllGlobals())

describe('cartão de fidelidade', () => {
  it('exige aceite e envia o celular com o token da sessão', async () => {
    const f = vi.fn(async () =>
      json({
        ...sessao,
        fidelidade: {
          telefone: '(62) •••••-1234',
          nome: null,
          saldo: '7.50',
          previsto: '5.00',
          pode_usar: true,
        },
      }),
    )
    vi.stubGlobal('fetch', f)
    const w = montar()
    expect(w.text()).toContain('Ganhe 10% de cashback')
    await w.get('input[type=tel]').setValue('62999991234')
    await w.get('form').trigger('submit')
    expect(w.text()).toContain('Marque que concorda')
    expect(f).not.toHaveBeenCalled()
    await w.get('input[type=checkbox]').setValue(true)
    await w.get('form').trigger('submit')
    await flushPromises()
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toContain('/publico/tok-1234567890abcdefgh/fidelidade')
    expect(JSON.parse(init.body as string)).toEqual({ telefone: '62999991234', aceite: true })
    expect((init.headers as Record<string, string>)['X-Sessao']).toBe('abc')
    expect(w.emitted('atualizada')).toHaveLength(1)
  })

  it('mostra saldo e quanto vai ganhar', () => {
    const w = montar({
      ...sessao,
      fidelidade: {
        telefone: '(62) •••••-1234',
        nome: null,
        saldo: '7.50',
        previsto: '5.00',
        pode_usar: true,
      },
    })
    const t = w.text().replace(/ /g, ' ')
    expect(t).toContain('saldo R$ 7,50')
    expect(t).toContain('Você ganha R$ 5,00')
    expect(t).toContain('peça no caixa')
  })
})
