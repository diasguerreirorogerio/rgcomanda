export type Setor = 'cozinha' | 'chapa' | 'bar' | 'balcao' | 'nenhum'
export type Unidade = 'un' | 'kg'

export const NOME_SETOR: Record<Setor, string> = {
  cozinha: 'Cozinha',
  chapa: 'Chapa',
  bar: 'Bar',
  balcao: 'Balcão',
  nenhum: 'Nenhum (sai pronto)',
}

export interface Horario {
  inicio: string
  fim: string
  dias: number[] | null
}

export interface Categoria {
  id: string
  nome: string
  ordem: number
  ativo: boolean
  horario_disponivel: Horario | null
  total_produtos: number
}

export interface Produto {
  id: string
  categoria_id: string
  nome: string
  descricao: string | null
  preco: string
  unidade: Unidade
  foto_url: string | null
  foto_thumb_url: string | null
  setor_preparo: Setor
  disponivel: boolean
  destaque: boolean
  so_equipe?: boolean
  ordem: number
  codigo: string | null
  alergenos?: string[]
  validade_horas?: number | null
  limite_dia?: number | null
  serve_pessoas?: number | null
  preco_agendado?: string | null
  /** Dia (AAAA-MM-DD) em que o preço agendado começa. */
  preco_agendado_em?: string | null
  observacoes_rapidas?: string[]
  /** Esgotado só por hoje: volta sozinho nesta hora. */
  volta_em?: string | null
}

export interface ProdutoDetalhe extends Produto {
  grupo_ids: string[]
  sugestao_ids: string[]
}

export interface Opcao {
  id: string
  grupo_id: string
  nome: string
  preco_extra: string
  disponivel: boolean
  ordem: number
}

export interface Grupo {
  id: string
  nome: string
  min_escolhas: number
  max_escolhas: number
  obrigatorio: boolean
  opcoes: Opcao[]
  total_produtos: number
}

export function descreverEscolhas(g: Pick<Grupo, 'min_escolhas' | 'max_escolhas'>): string {
  const { min_escolhas: min, max_escolhas: max } = g
  if (min === 0) return max === 1 ? 'Opcional, até 1' : `Opcional, até ${max}`
  if (min === max) return `Obrigatório, escolher ${min}`
  return `Obrigatório, de ${min} a ${max}`
}
