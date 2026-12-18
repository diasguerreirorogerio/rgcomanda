import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AvaliacaoCartao from './AvaliacaoCartao.vue'
import ContaSessao from './ContaSessao.vue'
import CupomCampo from './CupomCampo.vue'
import type { Sessao } from './tipos'

const json = (c: unknown, status = 200) => new Response(JSON.stringify(c), { status })

const sessao = (extra: Partial<Sessao> = {}): Sessao => ({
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
  ...extra,
})

afterEach(() => vi.unstubAllGlobals())

describe('cupom do cliente', () => {
  it('envia o código e mostra o desconto que o servidor calculou', async () => {
    const chamadas: { url: string; init: RequestInit }[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit) => {
        chamadas.push({ url, init })
        return json(sessao({ cupom_codigo: 'BEMVINDO', cupom_desconto: '5.00', total: '45.00' }))
      }),
    )
    const w = mount(CupomCampo, { props: { token: 'tok', sessao: sessao(), cabecalhos: { 'X-Sessao': 'x' } } })
    await w.get('button.link').trigger('click')
    await w.get('input').setValue('bemvindo')
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(chamadas[0].url).toBe('/api/publico/tok/cupom')
    expect(JSON.parse(chamadas[0].init.body as string)).toEqual({ codigo: 'bemvindo' })
    const atualizada = w.emitted('atualizada')![0][0] as Sessao
    const conta = mount(ContaSessao, { props: { sessao: atualizada, atualizando: false } })
    expect(conta.text()).toContain('Cupom BEMVINDO')
  })

  it('mostra o motivo quando o cupom não vale', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ erro: 'cupom_vencido', mensagem: 'Este cupom venceu.' }, 422)))
    const w = mount(CupomCampo, { props: { token: 'tok', sessao: sessao(), cabecalhos: {} } })
    await w.get('button.link').trigger('click')
    await w.get('input').setValue('VELHO')
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(w.text()).toContain('Este cupom venceu.')
  })
})

describe('avaliação depois da conta', () => {
  it('manda a nota com a sessão e agradece', async () => {
    let corpo: unknown = null
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url: string, init: RequestInit) => {
        corpo = JSON.parse(init.body as string)
        return json({ id: 'a1', nota: 4 }, 201)
      }),
    )
    const w = mount(AvaliacaoCartao, { props: { token: 'tok', sessaoId: 's1', cabecalhos: {} } })
    expect(w.get('button.primario').attributes('disabled')).toBeDefined()
    await w.findAll('.estrelas button')[3].trigger('click')
    await w.get('textarea').setValue('Muito bom')
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(corpo).toEqual({ sessao_id: 's1', nota: 4, comentario: 'Muito bom' })
    expect(w.text()).toContain('Obrigado pela avaliação')
  })
})
