import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import SenhasView from './SenhasView.vue'
import { frase, novosProntos, numeroSenha } from './senhas'

const json = (c: unknown, status = 200) => new Response(JSON.stringify(c), { status })

describe('painel de senhas: regras', () => {
  it('só chama o que ficou pronto depois da primeira leitura', () => {
    expect(novosProntos(null, [{ numero: 1, nome: null }])).toEqual([])
    expect(
      novosProntos([{ numero: 1, nome: null }], [{ numero: 2, nome: 'Ana' }, { numero: 1, nome: null }]),
    ).toEqual([{ numero: 2, nome: 'Ana' }])
    expect(numeroSenha(7)).toBe('007')
    expect(frase({ numero: 42, nome: 'Ana' })).toBe('Pedido 42, Ana, pronto para retirar.')
  })
})

describe('painel de senhas: tela', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.useRealTimers()
  })

  it('mostra preparando e prontos e destaca o novo pronto', async () => {
    vi.useFakeTimers()
    let leitura = 0
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        leitura += 1
        return json({
          loja: { nome: 'Padaria', logo_url: null, cor_primaria: null },
          falar: false,
          preparando: leitura === 1 ? [{ numero: 12, nome: null }] : [],
          prontos: leitura === 1 ? [] : [{ numero: 12, nome: null, pronto_em: new Date().toISOString() }],
          agora: new Date().toISOString(),
        })
      }),
    )
    const w = mount(SenhasView, { props: { token: 'abc' } })
    await flushPromises()
    expect(w.get('.preparando').text()).toContain('012')
    await vi.advanceTimersByTimeAsync(4000)
    await flushPromises()
    expect(w.get('.prontos').text()).toContain('012')
    expect(w.find('.prontos li.destaque').exists()).toBe(true)
    w.unmount()
  })

  it('link desligado mostra aviso e para de ler', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ erro: 'nao_encontrado', mensagem: 'x' }, 404)))
    const w = mount(SenhasView, { props: { token: 'velho' } })
    await flushPromises()
    expect(w.text()).toContain('não existe ou foi desligado')
    w.unmount()
  })
})
