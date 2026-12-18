/** Cartão online do cliente: tipos e regras puras (testadas em cartao.test.ts). */

export interface CartaoInfo {
  id: string
  metodo: 'cartao_online'
  valor: string
  status: 'pendente' | 'pago' | 'expirado' | 'estornado' | 'falhou'
  checkout_url: string | null
  expira_em: string | null
  pago_em: string | null
  pedido_id: string | null
  simulavel: boolean
}

/** Só segue para o checkout se o link for https (ou http em localhost, para testes). */
export function checkoutSeguro(url: string | null, origem = window.location.origin): string | null {
  if (!url) return null
  try {
    const u = new URL(url, origem)
    if (u.protocol === 'https:') return u.href
    if (u.protocol === 'http:' && (u.origin === origem || ['localhost', '127.0.0.1'].includes(u.hostname)))
      return u.href
  } catch {
    // link quebrado
  }
  return null
}

/** Idioma inicial: o salvo, senão o do celular, senão português. */
export function idiomaInicial(disponiveis: string[], salvo: string | null, navegador: readonly string[]): string {
  if (salvo && disponiveis.includes(salvo)) return salvo
  for (const n of navegador) {
    const base = n.slice(0, 2).toLowerCase()
    if (disponiveis.includes(base)) return base
  }
  return 'pt'
}

export const NOME_IDIOMA: Record<string, string> = { pt: 'Português', en: 'English', es: 'Español' }
