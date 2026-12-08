import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { createMemoryHistory } from 'vue-router'
import App from './App.vue'
import { criarRouter, routes } from './router'

async function montarEm(caminho: string) {
  const router = criarRouter(createMemoryHistory())
  router.push(caminho)
  await router.isReady()
  const wrapper = mount(App, { global: { plugins: [router] } })
  return { router, wrapper }
}

describe('rotas', () => {
  it('carrega todas as áreas sob demanda', () => {
    for (const r of routes) {
      expect(typeof r.component, `rota ${r.path}`).toBe('function')
    }
  })

  it.each([
    ['/painel', 'Cozinha'],
    ['/atendente', 'Atendente'],
    ['/caixa', 'Caixa'],
    ['/admin', 'Administração'],
    ['/plataforma', 'Plataforma'],
  ])('%s mostra a marca RG Comanda no cabeçalho', async (caminho, titulo) => {
    const { wrapper } = await montarEm(caminho)
    const cabecalho = wrapper.get('header')
    expect(cabecalho.text()).toContain('RG Comanda')
    expect(cabecalho.text()).toContain(titulo)
  })

  it('cliente recebe o token e mostra a marca só no rodapé', async () => {
    const { router, wrapper } = await montarEm('/m/abc123TOKENxyz456qwe789')
    expect(router.currentRoute.value.params.token).toBe('abc123TOKENxyz456qwe789')
    expect(wrapper.find('header').exists()).toBe(false)
    expect(wrapper.get('footer').text()).toBe('RG Comanda · uma solução RG Connect')
  })

  it('rota desconhecida mostra página amigável', async () => {
    const { wrapper } = await montarEm('/nao/existe')
    expect(wrapper.text()).toContain('Página não encontrada')
  })
})
