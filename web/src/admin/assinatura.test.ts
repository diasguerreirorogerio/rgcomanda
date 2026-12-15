import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AssinaturaView from './AssinaturaView.vue'

const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } })

const fatura = {
  id: 'f1',
  competencia: '2026-12-01',
  plano: 'basico',
  valor: '49.90',
  vencimento: '2026-12-10',
  status: 'aberta',
  vencida: true,
  modo: null,
  copia_cola: null,
  qr_base64: null,
  pix_expira_em: null,
  pago_em: null,
  simulavel: false,
}
const assinatura = {
  plano: 'basico',
  valor_mensal: '49.90',
  dia_vencimento: 10,
  tolerancia_dias: 7,
  bloqueada: true,
  pix_disponivel: true,
  faturas: [fatura],
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('assinatura da loja', () => {
  it('mostra o bloqueio, gera o Pix e atualiza quando o banco confirma', async () => {
    vi.useFakeTimers()
    let pago = false
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit = {}) => {
        if (url === '/api/admin/assinatura')
          return json(
            pago
              ? { ...assinatura, bloqueada: false, faturas: [{ ...fatura, status: 'paga' }] }
              : assinatura,
          )
        if (url === '/api/admin/assinatura/faturas/f1/pix' && init.method === 'POST')
          return json({ ...fatura, modo: 'psp', copia_cola: '000201pix', qr_base64: 'AAAA' })
        if (url === '/api/admin/assinatura/faturas/f1')
          return json({ ...fatura, status: pago ? 'paga' : 'aberta', modo: 'psp' })
        return json({}, 404)
      }),
    )
    const w = mount(AssinaturaView)
    await flushPromises()
    expect(w.text()).toContain('Mensalidade em atraso')
    expect(w.text()).toContain('Vencida')

    await w.get('button.primario').trigger('click')
    await flushPromises()
    expect((w.get('textarea').element as HTMLTextAreaElement).value).toBe('000201pix')
    expect(w.text()).toContain('Aguardando a confirmação do banco')

    pago = true
    await vi.advanceTimersByTimeAsync(5000)
    await flushPromises()
    expect(w.text()).toContain('Fatura de dez/2026 paga')
    expect(w.text()).not.toContain('Mensalidade em atraso')
  })

  it('sem Pix da plataforma, não oferece pagar', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => json({ ...assinatura, bloqueada: false, pix_disponivel: false })),
    )
    const w = mount(AssinaturaView)
    await flushPromises()
    expect(w.find('button.primario').exists()).toBe(false)
    expect(w.text()).toContain('ainda não está disponível')
  })
})
