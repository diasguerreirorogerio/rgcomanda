import { describe, expect, it } from 'vitest'
import { AREAS, perfisGerenciaveis, ROTA_INICIAL } from './perfis'

describe('perfis', () => {
  it('cada perfil cai numa área a que tem acesso', () => {
    for (const [perfil, rota] of Object.entries(ROTA_INICIAL)) {
      const area = rota.slice(1) as keyof typeof AREAS
      expect(AREAS[area] as readonly string[]).toContain(perfil)
    }
  })

  it('gerente só gerencia perfis operacionais', () => {
    expect(perfisGerenciaveis('gerente')).toEqual(['caixa', 'atendente', 'cozinha'])
    expect(perfisGerenciaveis('dono')).toContain('gerente')
    expect(perfisGerenciaveis('caixa')).toEqual([])
  })
})
