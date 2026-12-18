/** Regras puras do painel de senhas da TV. */

export interface Senha {
  numero: number
  nome: string | null
  pronto_em?: string | null
}

export interface PainelSenhas {
  loja: { nome: string; logo_url: string | null; cor_primaria: string | null }
  falar: boolean
  preparando: Senha[]
  prontos: Senha[]
  agora: string
}

export const numeroSenha = (n: number): string => String(n).padStart(3, '0')

/** Números que ficaram prontos desde a última leitura (para chamar em voz alta). */
export function novosProntos(antes: Senha[] | null, agora: Senha[]): Senha[] {
  if (!antes) return [] // primeira leitura: não chama o que já estava na tela
  const vistos = new Set(antes.map((s) => s.numero))
  return agora.filter((s) => !vistos.has(s.numero))
}

export function frase(s: Senha): string {
  const nome = s.nome ? `, ${s.nome}` : ''
  return `Pedido ${s.numero}${nome}, pronto para retirar.`
}
