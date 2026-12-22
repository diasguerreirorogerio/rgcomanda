import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory } from 'vue-router'
import App from '@/App.vue'
import { criarRouter } from '@/router'
import { useAuth } from '@/shared/auth'

function resposta(corpo: unknown, status = 200) {
  return new Response(status === 204 ? null : JSON.stringify(corpo), {
    status,
  })
}

async function abrir(caminho: string) {
  const router = criarRouter(createMemoryHistory())
  router.push(caminho)
  await router.isReady()
  const w = mount(App, { global: { plugins: [router] } })
  await flushPromises()
  return { w, router }
}

beforeEach(() => setActivePinia(createPinia()))
afterEach(() => vi.unstubAllGlobals())

describe('telas de senha', () => {
  it('login tem o link "Esqueci minha senha"', async () => {
    const { w } = await abrir('/entrar')
    expect(w.get('a.esqueci').attributes('href')).toBe('/esqueci-senha')
  })

  it('esqueci envia loja e e-mail e mostra a mesma mensagem sempre', async () => {
    const fetch = vi.fn().mockResolvedValue(resposta(null, 204))
    vi.stubGlobal('fetch', fetch)
    const { w } = await abrir('/esqueci-senha')
    await w.get('input[name=loja]').setValue('Pao-Quente')
    await w.get('input[name=email]').setValue(' ana@t.com.br ')
    await w.get('form').trigger('submit')
    await flushPromises()
    const [url, init] = fetch.mock.calls[0]
    expect(url).toBe('/api/auth/esqueci')
    expect(JSON.parse(init.body)).toEqual({
      loja: 'pao-quente',
      email: 'ana@t.com.br',
    })
    expect(w.text()).toContain('Se existir uma conta com esse e-mail')
  })

  it('redefinir confere a repetição e envia o token do link', async () => {
    const fetch = vi.fn().mockResolvedValue(resposta(null, 204))
    vi.stubGlobal('fetch', fetch)
    const { w } = await abrir('/redefinir-senha?token=abc123')
    await w.get('input[name=nova]').setValue('nova-senha-1')
    await w.get('input[name=confirmar]').setValue('outra-coisa')
    await w.get('form').trigger('submit')
    expect(w.text()).toContain('não são iguais')
    expect(fetch).not.toHaveBeenCalled()

    await w.get('input[name=confirmar]').setValue('nova-senha-1')
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({
      token: 'abc123',
      nova_senha: 'nova-senha-1',
    })
    expect(w.text()).toContain('Senha alterada')
  })

  it('redefinir mostra o erro do link vencido', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        resposta(
          {
            erro: 'link_invalido',
            mensagem: 'Este link de redefinição não vale mais.',
          },
          400,
        ),
      ),
    )
    const { w } = await abrir('/redefinir-senha?token=velho')
    await w.get('input[name=nova]').setValue('nova-senha-1')
    await w.get('input[name=confirmar]').setValue('nova-senha-1')
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(w.get('[role=alert]').text()).toContain('não vale mais')
  })

  it('usuário logado troca a própria senha pelo cabeçalho', async () => {
    const usuario = {
      id: 'u',
      nome: 'Ana',
      email: 'a@t.com.br',
      perfil: 'caixa',
      loja: null,
    }
    const fetch = vi.fn(async (url: string, _init?: RequestInit) =>
      resposta(
        url === '/api/auth/aparelhos' ? [] : { access_token: 'novo', expira_em: '', usuario },
      ),
    )
    vi.stubGlobal('fetch', fetch)
    const auth = useAuth()
    auth.token = 'velho'
    auth.usuario = usuario as never
    const { w } = await abrir('/minha-senha')
    await w.get('input[name=atual]').setValue('senha-velha')
    await w.get('input[name=nova]').setValue('senha-nova-1')
    await w.get('input[name=confirmar]').setValue('senha-nova-1')
    await w.get('form').trigger('submit')
    await flushPromises()
    const [, init] = fetch.mock.calls.find(([url]) => url === '/api/auth/senha')!
    expect(JSON.parse(init!.body as string)).toEqual({
      senha_atual: 'senha-velha',
      nova_senha: 'senha-nova-1',
    })
    expect(auth.token).toBe('novo')
    expect(w.text()).toContain('outros aparelhos')
  })
})
