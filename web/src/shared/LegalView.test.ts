import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { routes } from '../router'
import LegalView from './LegalView.vue'

async function montar(tipo: 'termos' | 'privacidade') {
  const router = createRouter({ history: createMemoryHistory(), routes })
  router.push(`/${tipo}`)
  await router.isReady()
  return mount(LegalView, { props: { tipo }, global: { plugins: [router] } })
}

describe('páginas legais', () => {
  it('privacidade explica dados, prazo do nome e direitos', async () => {
    const t = (await montar('privacidade')).text()
    expect(t).toContain('Política de privacidade')
    expect(t).toContain('apagado automaticamente 30 dias')
    expect(t).toContain('LGPD')
  })

  it('termos avisam que a conferência não é documento fiscal e ligam à privacidade', async () => {
    const w = await montar('termos')
    expect(w.text()).toContain('não é documento fiscal')
    expect(w.find('a[href="/privacidade"]').exists()).toBe(true)
  })

  it('rotas públicas, sem login', () => {
    for (const nome of ['termos', 'privacidade']) {
      const r = routes.find((x) => x.name === nome)!
      expect(r.meta?.perfis).toBeUndefined()
    }
  })
})
