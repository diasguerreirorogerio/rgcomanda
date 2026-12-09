/** Regras de escolha de adicionais na tela (o servidor valida de novo). */
import type { Grupo } from './tipos'

/** Mensagem do que falta escolher no grupo, ou null se está ok. */
export function problemaNoGrupo(g: Grupo, escolhidas: number): string | null {
  if (escolhidas < g.min_escolhas) {
    return g.min_escolhas === 1 ? 'Escolha uma opção' : `Escolha pelo menos ${g.min_escolhas}`
  }
  if (escolhidas > g.max_escolhas) return `Escolha no máximo ${g.max_escolhas}`
  return null
}

/** Texto curto da regra do grupo: "Obrigatório · escolha 1", "Opcional · até 3". */
export function regraDoGrupo(g: Grupo): string {
  const tipo = g.min_escolhas > 0 ? 'Obrigatório' : 'Opcional'
  let regra: string
  if (g.min_escolhas === g.max_escolhas) regra = `escolha ${g.max_escolhas}`
  else if (g.min_escolhas === 0) regra = `até ${g.max_escolhas}`
  else regra = `de ${g.min_escolhas} a ${g.max_escolhas}`
  return `${tipo} · ${regra}`
}

/** Grupo de escolha única vira rádio (tocar em outra opção troca). */
export function escolhaUnica(g: Grupo): boolean {
  return g.max_escolhas === 1
}

/**
 * Alterna uma opção respeitando o máximo. Em grupo de escolha única, troca.
 * Devolve a nova lista (ou a mesma se o máximo já foi atingido).
 */
export function alternar(g: Grupo, atuais: string[], opcaoId: string): string[] {
  if (atuais.includes(opcaoId)) return atuais.filter((o) => o !== opcaoId)
  if (escolhaUnica(g)) return [opcaoId]
  if (atuais.length >= g.max_escolhas) return atuais
  return [...atuais, opcaoId]
}

/** Contraste: texto branco ou escuro sobre a cor da loja (WCAG). */
export function corDoTexto(hex: string): '#ffffff' | '#1c1917' {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex)
  if (!m) return '#ffffff'
  const n = parseInt(m[1], 16)
  const canal = (v: number) => {
    const c = v / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }
  const l = 0.2126 * canal((n >> 16) & 255) + 0.7152 * canal((n >> 8) & 255) + 0.0722 * canal(n & 255)
  // contraste com branco = 1.05 / (l + 0.05); com escuro ≈ (l + 0.05) / 0.06
  return 1.05 / (l + 0.05) >= (l + 0.05) / 0.0588 ? '#ffffff' : '#1c1917'
}
