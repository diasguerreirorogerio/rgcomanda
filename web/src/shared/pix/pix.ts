/** Pix: formato da API e contagem regressiva (cliente e caixa). */

export interface PixInfo {
  id: string
  metodo: 'pix_online' | 'pix_balcao'
  valor: string
  status: 'pendente' | 'pago' | 'expirado' | 'estornado' | 'falhou'
  /** psp: confirma sozinho; estatico: o caixa confirma à mão. */
  modo: 'psp' | 'estatico'
  copia_cola: string | null
  qr_base64: string | null
  expira_em: string | null
  pago_em: string | null
  pedido_id: string | null
  descricao: string | null
  /** Só em desenvolvimento, com o PSP de teste. */
  simulavel: boolean
}

/** Segundos até expirar (nunca negativo). */
export function segundosRestantes(expiraEm: string | null, agora: number = Date.now()): number {
  if (!expiraEm) return 0
  return Math.max(0, Math.floor((new Date(expiraEm).getTime() - agora) / 1000))
}

/** 605 → "10:05". */
export function formatarContagem(segundos: number): string {
  const s = Math.max(0, Math.floor(segundos))
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}

export async function copiarTexto(texto: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(texto)
    return true
  } catch {
    // Sem permissão ou sem HTTPS: seleciona para o usuário copiar.
    return false
  }
}
