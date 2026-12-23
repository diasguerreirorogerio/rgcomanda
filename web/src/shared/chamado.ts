/** Motivos que o cliente pode escolher ao chamar o garçom (os códigos são os da API). */
export const MOTIVOS_CHAMADO = {
  talheres: 'Talheres e guardanapo',
  copo_gelo: 'Copo e gelo',
  limpar: 'Limpar a mesa',
  duvida: 'Dúvida no cardápio',
} as const

export type MotivoChamado = keyof typeof MOTIVOS_CHAMADO

/** "Pediu a conta", "Chamou o garçom" ou "Chamou o garçom: Copo e gelo". */
export function textoChamado(c: { tipo: string; motivo?: string | null }): string {
  if (c.tipo === 'conta') return 'Pediu a conta'
  const m = MOTIVOS_CHAMADO[c.motivo as MotivoChamado]
  return m ? `Chamou o garçom: ${m}` : 'Chamou o garçom'
}
