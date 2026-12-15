import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory } from 'vue-router'
import App from '@/App.vue'
import { criarRouter } from '@/router'
import { useAuth } from '@/shared/auth'

const json = (corpo: unknown, status = 200) => new Response(JSON.stringify(corpo), { status })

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

describe('cadastro de loja', () => {
  it('fechado: não mostra o formulário', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => json({ aberto: false, precos: {} })),
    )
    const { w } = await abrir('/cadastro')
    expect(w.find('form').exists()).toBe(false)
    expect(w.text()).toContain('não está aberto')
  })

  it('cria a loja, entra e vai para o admin', async () => {
    const usuario = {
      id: 'u',
      nome: 'Rita',
      email: 'rita@cafe.com.br',
      perfil: 'dono',
      loja: {
        id: 'l',
        nome: 'Café',
        slug: 'cafe-da-esquina',
        cor_primaria: '#C2410C',
        logo_url: null,
      },
    }
    const fetch = vi.fn(async (url: string, init: RequestInit = {}) => {
      if (url === '/api/cadastro' && init.method === 'POST')
        return json({ access_token: 't', expira_em: '', usuario }, 201)
      if (url === '/api/cadastro') return json({ aberto: true, precos: {} })
      return new Response('{}', { status: 503 })
    })
    vi.stubGlobal('fetch', fetch)
    const { w, router } = await abrir('/cadastro')
    await w.get('input[name=loja_nome]').setValue('Café da Esquina')
    expect((w.get('input[name=slug]').element as HTMLInputElement).value).toBe('cafe-da-esquina')
    await w.get('input[name=dono_nome]').setValue('Rita')
    await w.get('input[name=email]').setValue('rita@cafe.com.br')
    await w.get('input[name=senha]').setValue('senha-da-rita')
    await w.get('input[name=confirmar]').setValue('senha-da-rita')

    await w.get('form').trigger('submit')
    expect(w.text()).toContain('aceite os termos')

    await w.get('input[name=aceite]').setValue(true)
    await w.get('form').trigger('submit')
    await flushPromises()
    const post = fetch.mock.calls.find(([, i]) => i?.method === 'POST')!
    expect(JSON.parse(post[1]!.body as string)).toMatchObject({
      loja_nome: 'Café da Esquina',
      slug: 'cafe-da-esquina',
      aceite_termos: true,
    })
    expect(useAuth().usuario?.perfil).toBe('dono')
    await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('admin'))
  })

  it('login mostra o link de cadastro só quando aberto', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => json({ aberto: true, precos: {} })),
    )
    const { w } = await abrir('/entrar')
    expect(w.text()).toContain('Cadastre sua loja')
  })
})
