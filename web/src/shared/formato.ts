/** Formatação pt-BR: dinheiro em R$ e datas no fuso da loja. */

export const FUSO_PADRAO = 'America/Sao_Paulo'

const reais = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })

/**
 * Formata um valor monetário. A API envia dinheiro como string decimal
 * ("12.50") para não perder precisão; aqui só exibimos, nunca calculamos total.
 */
export function formatarReais(valor: string | number): string {
  const n = typeof valor === 'string' ? Number(valor) : valor
  if (!Number.isFinite(n)) return reais.format(0)
  return reais.format(n)
}

export function formatarDataHora(iso: string | Date, fuso: string = FUSO_PADRAO): string {
  const d = typeof iso === 'string' ? new Date(iso) : iso
  return new Intl.DateTimeFormat('pt-BR', {
    timeZone: fuso,
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(d)
}

export function formatarHora(iso: string | Date, fuso: string = FUSO_PADRAO): string {
  const d = typeof iso === 'string' ? new Date(iso) : iso
  return new Intl.DateTimeFormat('pt-BR', {
    timeZone: fuso,
    hour: '2-digit',
    minute: '2-digit',
  }).format(d)
}

/** "hoje às 18:00", "amanhã às 07:00" ou "sex., 26/12, às 07:00". */
export function quandoAbre(
  iso: string,
  fuso: string = FUSO_PADRAO,
  agora: Date = new Date(),
): string {
  const dia = (d: Date) =>
    new Intl.DateTimeFormat('en-CA', {
      timeZone: fuso,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(d)
  const abre = new Date(iso)
  const dias = Math.round((Date.parse(dia(abre)) - Date.parse(dia(agora))) / 86_400_000)
  const hora = formatarHora(abre, fuso)
  if (dias === 0) return `hoje às ${hora}`
  if (dias === 1) return `amanhã às ${hora}`
  const data = new Intl.DateTimeFormat('pt-BR', {
    timeZone: fuso,
    weekday: 'short',
    day: '2-digit',
    month: '2-digit',
  }).format(abre)
  return `${data}, às ${hora}`
}
