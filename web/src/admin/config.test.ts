import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ConfigView from './ConfigView.vue'

const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } })

const config = {
  exigir_pagamento_antecipado: false,
  aceitar_pagar_no_caixa: true,
  taxa_servico_pct: '10.00',
  exigir_confirmacao_primeiro_pedido: false,
  fechar_conta_paga_auto: true,
  sem_preparo_ja_entregue: false,
  cozinha_alerta_amarelo_min: 10,
  cozinha_alerta_vermelho_min: 20,
  sessao_inatividade_horas: 6,
  horario_funcionamento: null,
  mensagem_boas_vindas: '',
  pix_ativo: false,
}
const pix = {
  modo: 'desligado',
  psp: 'fake',
  chave: '',
  nome_recebedor: '',
  cidade: '',
  credenciais: {},
  url_webhook: null,
  psps: [
    { id: 'fake', nome: 'PSP de teste' },
    { id: 'efi', nome: 'Efí' },
  ],
  ativo: false,
}

afterEach(() => vi.unstubAllGlobals())

describe('configurações da loja', () => {
  it('salva taxa e horário e configura o Pix da Efí sem devolver segredos', async () => {
    const enviados: [string, unknown][] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit = {}) => {
        const corpo = init.body ? JSON.parse(init.body as string) : null
        if (init.method === 'PUT') enviados.push([url, corpo])
        if (url === '/api/admin/config') return json(init.method === 'PUT' ? { ...corpo, pix_ativo: false } : config)
        if (url === '/api/admin/pix' && init.method === 'PUT')
          return json({
            ...pix,
            ...corpo,
            credenciais: { client_id: true, client_secret: true, certificado: false, senha_certificado: false, sandbox: true },
            url_webhook: 'https://app/api/webhooks/pix/efi/loja',
            ativo: true,
          })
        return json(pix)
      }),
    )
    const pinia = createPinia()
    setActivePinia(pinia)
    const w = mount(ConfigView, { global: { plugins: [pinia] } })
    await flushPromises()
    expect((w.get('input[name=taxa]').element as HTMLInputElement).value).toBe('10,00')

    await w.get('input[name=taxa]').setValue('12,5')
    await w.findAll('.marca input')[5].setValue(true) // horário de funcionamento
    await w.findAll('form')[0].trigger('submit')
    await flushPromises()
    const [, geral] = enviados[0] as [string, Record<string, unknown>]
    expect(geral.taxa_servico_pct).toBe('12.50')
    expect(geral.horario_funcionamento).toEqual({ inicio: '07:00', fim: '22:00', dias: null })
    expect(geral).not.toHaveProperty('pix_ativo')
    expect(w.text()).toContain('Configurações salvas')

    await w.get('input[value=psp]').setValue(true)
    await w.get('select').setValue('efi')
    await w.get('input[name=chave]').setValue('pix@loja.com')
    const campos = w.findAll('.grade input')
    await campos.find((c) => c.attributes('type') === 'password')!.setValue('meu-segredo')
    await w.findAll('form')[1].trigger('submit')
    await flushPromises()
    const [url, corpoPix] = enviados[1] as [string, Record<string, unknown>]
    expect(url).toBe('/api/admin/pix')
    expect(corpoPix).toMatchObject({
      modo: 'psp',
      psp: 'efi',
      chave: 'pix@loja.com',
      credenciais: { client_secret: 'meu-segredo', sandbox: false },
    })
    // Depois de salvo, o segredo some da tela: só "gravado".
    const senha = w.findAll('input[type=password]')[0]
    expect((senha.element as HTMLInputElement).value).toBe('')
    expect(senha.attributes('placeholder')).toContain('gravado')
    expect(w.text()).toContain('/api/webhooks/pix/efi/loja')
  })
})
