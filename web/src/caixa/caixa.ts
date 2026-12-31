/** Tipos e regras de exibição do caixa. Valores sempre como string decimal. */
import type { Sessao } from '@/cliente/tipos'
import type { PixInfo } from '@/shared/pix/pix'
import { deCentavos, paraCentavos } from '@/cliente/centavos'

export type Metodo = 'pix_balcao' | 'dinheiro' | 'credito' | 'debito' | 'voucher' | 'outro'

export const METODOS: { id: Metodo; nome: string; icone: string }[] = [
  { id: 'dinheiro', nome: 'Dinheiro', icone: '💵' },
  { id: 'credito', nome: 'Crédito', icone: '💳' },
  { id: 'debito', nome: 'Débito', icone: '💳' },
  { id: 'pix_balcao', nome: 'Pix', icone: '⚡' },
  { id: 'voucher', nome: 'Voucher', icone: '🎟' },
  { id: 'outro', nome: 'Outro', icone: '•' },
]

export interface ClienteFiado {
  id: string
  nome: string
  /** Quanto deve. */
  saldo: string
  limite: string | null
  /** Quanto ainda pode comprar; nulo = sem limite. */
  disponivel: string | null
  ativo: boolean
}

export interface ResumoTurno {
  valor_abertura: string
  por_metodo: { metodo: string; nome: string; total: string; quantidade: number }[]
  total_recebido: string
  sangrias: string
  suprimentos: string
  /** Dinheiro devolvido da gaveta por estorno de pagamento de turno anterior. */
  estornos_dinheiro?: string
  dinheiro_esperado: string
  estornados: number
  /** Dívida de fiado paga neste turno (dinheiro já conta como suprimento). */
  fiado_recebido?: { metodo: string; nome: string; total: string; quantidade: number }[]
  /** Contagem por nota e moeda, se o operador contou assim. */
  cedulas?: { valor: string; quantidade: number }[]
}

export interface Turno {
  id: string
  status: 'aberto' | 'fechado'
  aberto_em: string
  aberto_por: string | null
  fechado_em: string | null
  fechado_por: string | null
  valor_abertura: string
  valor_contado: string | null
  diferenca: string | null
  resumo: ResumoTurno
  /** Gaveta acima do limite da loja: quanto retirar. */
  sangria_sugerida?: string | null
  movimentos: {
    id: string
    tipo: 'sangria' | 'suprimento' | 'estorno'
    valor: string
    motivo: string
    usuario: string | null
    criado_em: string
  }[]
}

export interface ContaResumo {
  id: string
  status: string
  ponto: { id: string; tipo: string; identificador: string }
  nome_cliente: string | null
  pessoas: number | null
  aberta_em: string
  total: string
  total_pago: string
  pendente: string
  parada: boolean
}

export interface PagamentoConta {
  id: string
  metodo: string
  metodo_nome: string
  valor: string
  recebido: string | null
  troco: string
  status: string
  descricao: string | null
  registrado_por: string | null
  pago_em: string | null
  motivo_estorno: string | null
  pix: PixInfo | null
}

export interface Conta extends Sessao {
  nota_interna?: string | null
  pessoas: number | null
  aberta_em: string
  fechada_em: string | null
  fechada_por: string | null
  pendente: string
  cobrar_taxa: boolean
  ponto: { id: string; tipo: string; identificador: string }
  pagamentos: PagamentoConta[]
  /** Pix com QR na tela: 'psp' confirma sozinho; 'estatico', o caixa confirma. */
  pix_modo: 'psp' | 'estatico' | null
  fidelidade_ativa?: boolean
  /** Maquininha integrada: 'desligado', 'fake' (teste) ou 'agente' (programa na loja). */
  tef_modo?: 'desligado' | 'fake' | 'agente'
  tef_parcelas_max?: number
  nfce_ativa?: boolean
  nfce?: NotaFiscal | null
}

export interface NotaFiscal {
  id: string
  status: 'pendente' | 'autorizada' | 'rejeitada' | 'erro' | 'cancelada' | string
  ambiente: string
  valor: string
  numero: number | null
  serie: number | null
  chave: string | null
  url_danfe: string | null
  mensagem: string | null
}

export interface TransacaoTef {
  id: string
  metodo: 'credito' | 'debito'
  valor: string
  parcelas: number
  status: 'pendente' | 'processando' | 'aprovada' | 'negada' | 'cancelada' | string
  nsu: string | null
  autorizacao: string | null
  bandeira: string | null
  mensagem: string | null
}

export const STATUS_NFCE: Record<string, string> = {
  pendente: 'Emitindo…',
  autorizada: 'Autorizada',
  rejeitada: 'Rejeitada pela SEFAZ',
  erro: 'Erro ao emitir',
  cancelada: 'Cancelada',
}

/** A cobrança na maquininha terminou (não precisa mais consultar). */
export const tefTerminou = (status: string): boolean => ['aprovada', 'negada', 'cancelada'].includes(status)

export interface Parte {
  valor: string
  descricao: string
}

/** Troco em dinheiro: recebido − valor (null se o recebido não cobre). */
export function troco(valor: string | null, recebido: string | null): string | null {
  if (!valor || !recebido) return null
  const t = paraCentavos(recebido) - paraCentavos(valor)
  return t >= 0 ? deCentavos(t) : null
}

/** Diferença do fechamento: contado − esperado. */
export function diferenca(contado: string | null, esperado: string): string | null {
  if (!contado) return null
  return deCentavos(paraCentavos(contado) - paraCentavos(esperado))
}

/** Valores de nota para "recebido": o próprio valor e as próximas notas redondas. */
export function sugestoesRecebido(valor: string | null): string[] {
  if (!valor) return []
  const c = paraCentavos(valor)
  if (c <= 0) return []
  const notas = [500, 1000, 2000, 5000, 10000, 20000]
  const saida = new Set<number>([c])
  for (const n of notas) {
    const arred = Math.ceil(c / n) * n
    if (arred > c) saida.add(arred)
    if (saida.size >= 4) break
  }
  return [...saida].sort((a, b) => a - b).map(deCentavos)
}

/** Itens não cancelados da conta (para dividir por itens). */
export function itensAtivos(conta: Conta) {
  return conta.pedidos
    .filter((p) => p.status !== 'cancelado')
    .flatMap((p) => p.itens.filter((i) => i.status !== 'cancelado').map((i) => ({ ...i, pedido: p.numero })))
}
