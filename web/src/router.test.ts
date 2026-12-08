import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory } from 'vue-router'
import App from './App.vue'
import { criarRouter, routes } from './router'
import { useAuth, type UsuarioSessao } from './shared/auth'
import type { Perfil } from './shared/perfis'

function logarComo(perfil: Perfil) {
  const auth = useAuth()
  auth.token = 'token-de-teste'
  auth.usuario = {
    id: 'u1',
    nome: 'Fulana',
    email: 'f@t.com.br',
    perfil,
    loja:
      perfil === 'superadmin'
        ? null
        : { id: 'l1', nome: 'Padaria Teste', slug: 'teste', cor_primaria: '#C2410C', logo_url: null },
  } satisfies UsuarioSessao
}

function novaPinia() {
  const pinia = createPinia()
  setActivePinia(pinia)
  return pinia
}

async function navegar(caminho: string) {
  const router = criarRouter(createMemoryHistory())
  router.push(caminho)
  await router.isReady()
  const wrapper = mount(App, { global: { plugins: [router] } })
  return { router, wrapper }
}

beforeEach(() => {
  novaPinia()
})
afterEach(() => vi.unstubAllGlobals())

describe('rotas', () => {
  it('carrega todas as áreas sob demanda', () => {
    const verificar = (rs: typeof routes) => {
      for (const r of rs) {
        if (r.component) expect(typeof r.component, `rota ${r.path}`).toBe('function')
        if (r.children) verificar(r.children)
      }
    }
    verificar(routes)
  })

  it.each([
    ['/painel', 'cozinha', 'Cozinha'],
    ['/atendente', 'atendente', 'Atendente'],
    ['/caixa', 'caixa', 'Caixa'],
    ['/admin', 'gerente', 'Administração'],
    ['/plataforma', 'superadmin', 'Plataforma'],
  ] as const)('%s mostra a marca RG Comanda no cabeçalho', async (caminho, perfil, titulo) => {
    logarComo(perfil)
    const { wrapper } = await navegar(caminho)
    const cabecalho = wrapper.get('header')
    expect(cabecalho.text()).toContain('RG Comanda')
    expect(cabecalho.text()).toContain(titulo)
    expect(cabecalho.text()).toContain('Fulana')
  })

  it('cliente não exige login e mostra a marca só no rodapé', async () => {
    const fetch = vi.fn(() => new Promise(() => {}))
    vi.stubGlobal('fetch', fetch)
    const { router, wrapper } = await navegar('/m/abc123TOKENxyz456qwe789')
    expect(router.currentRoute.value.params.token).toBe('abc123TOKENxyz456qwe789')
    expect(wrapper.find('header').exists()).toBe(false)
    expect(wrapper.get('footer.rodape').text()).toBe('RG Comanda · uma solução RG Connect')
    // Busca os dados da mesa pela API pública, sem token de login.
    expect(fetch).toHaveBeenCalledWith(
      '/api/publico/abc123TOKENxyz456qwe789',
      expect.objectContaining({ headers: expect.not.objectContaining({ Authorization: expect.anything() }) }),
    )
  })

  it('rota desconhecida mostra página amigável', async () => {
    const { wrapper } = await navegar('/nao/existe')
    expect(wrapper.text()).toContain('Página não encontrada')
  })
})

describe('guarda de rotas', () => {
  it('sem sessão manda para o login guardando o destino', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', { status: 401 })))
    const { router } = await navegar('/caixa')
    expect(router.currentRoute.value.name).toBe('entrar')
    expect(router.currentRoute.value.query.redirect).toBe('/caixa')
  })

  it('login da plataforma esconde o campo de loja', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', { status: 401 })))
    const { router, wrapper } = await navegar('/plataforma')
    expect(router.currentRoute.value.query.plataforma).toBe('1')
    expect(wrapper.find('input[name="loja"]').exists()).toBe(false)
  })

  it('recupera a sessão pelo cookie de refresh ao recarregar', async () => {
    const usuario = {
      id: 'u1',
      nome: 'Caio',
      email: 'c@t.com.br',
      perfil: 'caixa',
      loja: { id: 'l1', nome: 'L', slug: 'l', cor_primaria: '#000000', logo_url: null },
    }
    const fetch = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ access_token: 'novo', expira_em: '', usuario }), {
        status: 200,
      }),
    )
    vi.stubGlobal('fetch', fetch)
    const { router } = await navegar('/caixa')
    expect(router.currentRoute.value.name).toBe('caixa')
    expect(fetch.mock.calls[0][0]).toBe('/api/auth/refresh')
    expect(useAuth().token).toBe('novo')
  })

  it.each([
    ['/admin', 'caixa'],
    ['/caixa', 'cozinha'],
    ['/atendente', 'cozinha'],
    ['/plataforma', 'dono'],
    ['/painel', 'superadmin'],
  ] as const)('%s bloqueia o perfil %s', async (caminho, perfil) => {
    logarComo(perfil)
    const { router, wrapper } = await navegar(caminho)
    expect(router.currentRoute.value.name).toBe('sem-acesso')
    expect(wrapper.text()).toContain('Sem acesso')
  })

  it('perfil permitido entra em rota filha', async () => {
    logarComo('dono')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('[]', { status: 200 })))
    const { router } = await navegar('/admin/usuarios')
    expect(router.currentRoute.value.name).toBe('admin-usuarios')
  })
})
