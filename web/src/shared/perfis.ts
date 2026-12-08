/** Perfis e áreas: espelha `api/app/perfis.py`. */

export type Perfil = 'superadmin' | 'dono' | 'gerente' | 'caixa' | 'atendente' | 'cozinha'
export type PerfilLoja = Exclude<Perfil, 'superadmin'>

export const NOME_PERFIL: Record<Perfil, string> = {
  superadmin: 'Superadmin',
  dono: 'Dono',
  gerente: 'Gerente',
  caixa: 'Caixa',
  atendente: 'Atendente',
  cozinha: 'Cozinha',
}

export const AREAS = {
  painel: ['cozinha', 'atendente', 'caixa', 'gerente', 'dono'],
  atendente: ['atendente', 'caixa', 'gerente', 'dono'],
  caixa: ['caixa', 'gerente', 'dono'],
  admin: ['gerente', 'dono'],
  plataforma: ['superadmin'],
} as const satisfies Record<string, readonly Perfil[]>

/** Para onde cada perfil vai depois do login. */
export const ROTA_INICIAL: Record<Perfil, string> = {
  superadmin: '/plataforma',
  dono: '/admin',
  gerente: '/admin',
  caixa: '/caixa',
  atendente: '/atendente',
  cozinha: '/painel',
}

/** Perfis que `ator` pode criar/editar (mesma regra da API). */
export function perfisGerenciaveis(ator: Perfil): PerfilLoja[] {
  if (ator === 'dono') return ['dono', 'gerente', 'caixa', 'atendente', 'cozinha']
  if (ator === 'gerente') return ['caixa', 'atendente', 'cozinha']
  return []
}
