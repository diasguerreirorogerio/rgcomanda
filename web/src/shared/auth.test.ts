import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, configurarAuth } from './api'
import { useAuth } from './auth'

const usuario = { id: 'u1', nome: 'A', email: 'a@t.com.br', perfil: 'dono', loja: null }

function resposta(status: number, corpo: unknown) {
  return new Response(JSON.stringify(corpo), { status })
}

beforeEach(() => {
  setActivePinia(createPinia())
  const auth = useAuth()
  configurarAuth({ token: () => auth.token, renovar: () => auth.renovar() })
})
afterEach(() => {
  vi.unstubAllGlobals()
  configurarAuth(null)
})

describe('auth', () => {
  it('login guarda token só em memória e envia Authorization depois', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(resposta(200, { access_token: 'tk1', expira_em: '', usuario }))
      .mockResolvedValueOnce(resposta(200, { ok: true }))
    vi.stubGlobal('fetch', fetch)

    const auth = useAuth()
    await auth.entrar('pao-quente', 'a@t.com.br', 'segredo123')
    expect(auth.autenticado).toBe(true)
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({
      loja: 'pao-quente',
      email: 'a@t.com.br',
      senha: 'segredo123',
    })

    await api('/admin/usuarios')
    expect(fetch.mock.calls[1][1].headers.Authorization).toBe('Bearer tk1')
  })

  it('com duas etapas ligada, só entra depois do código', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(
        resposta(200, { precisa_2fa: true, desafio: 'd'.repeat(30), expira_em: '' }),
      )
      .mockResolvedValueOnce(resposta(200, { access_token: 'tk2', expira_em: '', usuario }))
    vi.stubGlobal('fetch', fetch)

    const auth = useAuth()
    const desafio = await auth.entrar(null, 'a@t.com.br', 'segredo123')
    expect(desafio?.desafio).toBe('d'.repeat(30))
    expect(auth.autenticado).toBe(false)

    await auth.confirmar2fa(desafio!.desafio, '123456')
    expect(fetch.mock.calls[1][0]).toBe('/api/auth/login/2fa')
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ desafio: 'd'.repeat(30), codigo: '123456' })
    expect(auth.autenticado).toBe(true)
  })

  it('renova o token num 401 e repete a requisição uma vez', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(resposta(401, { erro: 'nao_autenticado', mensagem: 'x' }))
      .mockResolvedValueOnce(resposta(200, { access_token: 'tk2', expira_em: '', usuario }))
      .mockResolvedValueOnce(resposta(200, [1, 2]))
    vi.stubGlobal('fetch', fetch)
    const auth = useAuth()
    auth.token = 'vencido'
    auth.usuario = usuario as never

    await expect(api('/admin/usuarios')).resolves.toEqual([1, 2])
    expect(fetch.mock.calls.map((c) => c[0])).toEqual([
      '/api/admin/usuarios',
      '/api/auth/refresh',
      '/api/admin/usuarios',
    ])
    expect(fetch.mock.calls[2][1].headers.Authorization).toBe('Bearer tk2')
  })

  it('refresh falho encerra a sessão local', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(resposta(401, { erro: 'sessao_expirada' })))
    const auth = useAuth()
    auth.token = 'x'
    auth.usuario = usuario as never
    expect(await auth.renovar()).toBe(false)
    expect(auth.autenticado).toBe(false)
  })

  it('renovações simultâneas fazem uma única requisição', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValue(resposta(200, { access_token: 'tk', expira_em: '', usuario }))
    vi.stubGlobal('fetch', fetch)
    const auth = useAuth()
    await Promise.all([auth.renovar(), auth.renovar(), auth.renovar()])
    expect(fetch).toHaveBeenCalledTimes(1)
  })

  it('sair limpa a sessão mesmo sem conexão', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')))
    const auth = useAuth()
    auth.token = 'x'
    auth.usuario = usuario as never
    await auth.sair()
    expect(auth.autenticado).toBe(false)
  })
})
