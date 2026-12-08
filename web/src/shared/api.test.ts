import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, ErroApi } from './api'

afterEach(() => vi.unstubAllGlobals())

function respostaFake(status: number, corpo: unknown) {
  return vi.fn().mockResolvedValue(new Response(JSON.stringify(corpo), { status }))
}

describe('api', () => {
  it('devolve o JSON em caso de sucesso', async () => {
    vi.stubGlobal('fetch', respostaFake(200, { status: 'ok' }))
    await expect(api('/health')).resolves.toEqual({ status: 'ok' })
  })

  it('converte o formato de erro padrão em ErroApi', async () => {
    vi.stubGlobal(
      'fetch',
      respostaFake(409, { erro: 'produto_indisponivel', mensagem: 'Indisponível', detalhes: { i: 0 } }),
    )
    const erro = await api('/x').catch((e: unknown) => e)
    expect(erro).toBeInstanceOf(ErroApi)
    expect(erro).toMatchObject({
      status: 409,
      codigo: 'produto_indisponivel',
      message: 'Indisponível',
      detalhes: { i: 0 },
    })
  })

  it('traduz falha de rede em mensagem amigável', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    await expect(api('/x')).rejects.toMatchObject({ codigo: 'sem_conexao', status: 0 })
  })
})
