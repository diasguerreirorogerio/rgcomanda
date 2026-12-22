/** Horários extras e dias especiais da loja: formatos da tela e da API. */
export const DIAS = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom']

export interface Horario {
  inicio: string
  fim: string
  dias: number[]
}
export interface HorarioApi {
  inicio: string
  fim: string
  dias?: number[] | null
}
export interface DiaEspecial {
  data: string
  fechado: boolean
  inicio: string
  fim: string
  motivo: string
}
export interface DiaEspecialApi {
  data: string
  fechado: boolean
  inicio?: string | null
  fim?: string | null
  motivo?: string
}

export function lerExtras(lista: HorarioApi[] | undefined): Horario[] {
  return (lista ?? []).map((h) => ({
    inicio: h.inicio,
    fim: h.fim,
    dias: h.dias ? [...h.dias] : [0, 1, 2, 3, 4, 5, 6],
  }))
}

/** Datas que já passaram não voltam para a tela (somem ao salvar). */
export function lerEspeciais(lista: DiaEspecialApi[] | undefined, hoje: string): DiaEspecial[] {
  return (lista ?? [])
    .filter((d) => d.data >= hoje)
    .map((d) => ({
      data: d.data,
      fechado: d.fechado,
      inicio: d.inicio ?? '08:00',
      fim: d.fim ?? '14:00',
      motivo: d.motivo ?? '',
    }))
}

export function gravarExtras(lista: Horario[]): HorarioApi[] {
  return lista.map((h) => ({
    inicio: h.inicio,
    fim: h.fim,
    dias: h.dias.length === 7 ? null : [...h.dias].sort(),
  }))
}

export function gravarEspeciais(lista: DiaEspecial[]): DiaEspecialApi[] {
  return lista.map((d) =>
    d.fechado ? { data: d.data, fechado: true, motivo: d.motivo } : { ...d },
  )
}
