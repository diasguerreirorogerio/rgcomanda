import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory } from 'vue-router'
import App from '@/App.vue'
import { criarRouter } from '@/router'

function loginOk(perfil: string) {
  const usuario = { id: 'u', nome: 'N', email: 'e@t.com.br', perfil, loja: null }
  return new Response(JSON.stringify({ access_token: 't', expira_em: '', usuario }), { status: 200 })
}

async function entrarComo(perfil: string, redirect?: string) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) =>
      url === '/api/auth/login' ? loginOk(perfil) : new Response('{}', { status: 503 }),
    ),
  )
  const router = criarRouter(createMemoryHistory())
  router.push({ name: 'entrar', query: redirect ? { redirect } : {} })
  await router.isReady()
  const w = mount(App, { global: { plugins: [router] } })
  await w.get('input[name=loja]').setValue('loja')
  await w.get('input[name=email]').setValue('e@t.com.br')
  await w.get('input[name=senha]').setValue('12345678')
  await w.get('form').trigger('submit')
  await flushPromises()
  await vi.waitFor(() => expect(router.currentRoute.value.name).not.toBe('entrar'))
  return router.currentRoute.value.fullPath
}

beforeEach(() => setActivePinia(createPinia()))
afterEach(() => vi.unstubAllGlobals())

describe('tela de login', () => {
  it('volta para a página pedida quando o perfil pode abri-la', async () => {
    expect(await entrarComo('dono', '/admin/usuarios')).toBe('/admin/usuarios')
  })

  it('vai para a área do perfil quando a página pedida não é permitida', async () => {
    expect(await entrarComo('cozinha', '/admin')).toBe('/painel')
  })

  it('ignora redirecionamento para outro site', async () => {
    expect(await entrarComo('caixa', '//malicioso.com')).toBe('/caixa')
  })

  it('sem destino, usa a área inicial do perfil', async () => {
    expect(await entrarComo('atendente')).toBe('/atendente')
  })
})
