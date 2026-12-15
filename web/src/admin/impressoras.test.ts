import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ImpressorasView from './ImpressorasView.vue'

const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } })

afterEach(() => vi.unstubAllGlobals())

describe('impressoras térmicas', () => {
  it('cria a impressora e mostra o token uma vez, com o comando', async () => {
    const criada = {
      id: 'i1',
      nome: 'Cozinha',
      setores: ['cozinha'],
      colunas: 48,
      ativo: true,
      ultimo_contato_em: null,
      agente: null,
    }
    let lista: unknown[] = []
    let corpo: unknown = null
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url: string, init: RequestInit = {}) => {
        if (init.method === 'POST') {
          corpo = JSON.parse(init.body as string)
          lista = [criada]
          return json({ ...criada, token: 'rgci_segredo' }, 201)
        }
        return json(lista)
      }),
    )
    const w = mount(ImpressorasView)
    await flushPromises()
    expect(w.text()).toContain('Nenhuma impressora')
    await w.get('.nova input[maxlength="60"]').setValue('Cozinha')
    await w.get('.nova input[value="cozinha"]').setValue(true)
    await w.get('.nova').trigger('submit')
    await flushPromises()
    expect(corpo).toEqual({ nome: 'Cozinha', setores: ['cozinha'], colunas: 48 })
    expect(w.text()).toContain('rgci_segredo')
    expect(w.text()).toContain('--token rgci_segredo --tcp')
    expect(w.text()).toContain('Aguardando o programa')
    await w
      .findAll('button')
      .find((b) => b.text() === 'Já copiei')!
      .trigger('click')
    expect(w.text()).not.toContain('rgci_segredo')
  })
})
