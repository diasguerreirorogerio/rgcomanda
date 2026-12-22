import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'
import { createMemoryHistory } from 'vue-router'
import App from '@/App.vue'
import { criarRouter } from '@/router'
import { useAuth } from '@/shared/auth'

/** Layout das áreas internas no desenho do painel do RG Connect. */
async function abrir(caminho: string, perfil: 'dono' | 'atendente' | 'cozinha') {
  setActivePinia(createPinia())
  const auth = useAuth()
  auth.token = 'token-de-teste'
  auth.usuario = {
    id: 'u1',
    nome: 'Fulana',
    email: 'f@t.com.br',
    perfil,
    loja: { id: 'l1', nome: 'Padaria Teste', slug: 'teste', cor_primaria: '#C2410C', logo_url: null },
  }
  const router = criarRouter(createMemoryHistory())
  router.push(caminho)
  await router.isReady()
  const wrapper = mount(App, { global: { plugins: [router] } })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  globalThis.fetch = (() => new Promise(() => {})) as typeof fetch
})

describe('moldura das áreas internas', () => {
  it('cabeçalho com a marca em duas cores, quem está logado e as ações da conta', async () => {
    const w = await abrir('/admin', 'dono')
    expect(w.find('.area-interna').exists()).toBe(true)
    expect(w.get('header .logo').text()).toBe('RG Comanda')
    expect(w.get('header .logo span').text()).toBe('Comanda')
    expect(w.get('header .quem').text()).toContain('Padaria Teste')
    const acoes = w.findAll('header .btn-topo').map((b) => b.text())
    expect(acoes).toEqual(['Checklist', 'Ponto', 'Minha senha', 'Duas etapas', 'Sair'])
  })

  it('admin usa o menu lateral agrupado e o conteúdo num cartão', async () => {
    const w = await abrir('/admin/cardapio', 'dono')
    const lateral = w.get('aside.lateral')
    expect(lateral.findAll('.grupo-menu').map((g) => g.text())).toEqual([
      'Loja',
      'Gestão',
      'Clientes e vendas',
      'Sistema',
    ])
    expect(lateral.get('.ativa').text()).toBe('Cardápio')
    expect(w.find('nav.abas').exists()).toBe(false)
    expect(w.get('main.conteudo').classes()).toContain('em-cartao')
  })

  it('atendente usa abas no topo, sem menu lateral', async () => {
    const w = await abrir('/atendente', 'atendente')
    expect(w.find('aside.lateral').exists()).toBe(false)
    expect(w.get('nav.abas .ativa').text()).toBe('Mesas')
    expect(w.findAll('header .btn-topo').map((b) => b.text())).not.toContain('Duas etapas')
  })

  it('cozinha ocupa a largura toda da tela', async () => {
    const w = await abrir('/painel', 'cozinha')
    expect(w.get('.corpo').classes()).toContain('largo')
  })
})
