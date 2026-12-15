/** Formatos da API pública (dinheiro sempre como string decimal). */

export interface Opcao {
  id: string
  nome: string
  preco_extra: string
}

export interface Grupo {
  id: string
  nome: string
  min_escolhas: number
  max_escolhas: number
  obrigatorio: boolean
  opcoes: Opcao[]
}

export interface Produto {
  id: string
  nome: string
  descricao: string | null
  preco: string
  unidade: 'un' | 'kg'
  foto_url: string | null
  foto_thumb_url: string | null
  disponivel: boolean
  destaque: boolean
  grupos: Grupo[]
  sugestoes: string[]
}

export interface Categoria {
  id: string
  nome: string
  horario_disponivel: { inicio: string; fim: string; dias?: number[] | null } | null
  disponivel_agora: boolean
  produtos: Produto[]
}

export interface Cardapio {
  loja: { nome: string; fuso: string }
  categorias: Categoria[]
  destaques: string[]
}

export interface ItemPedido {
  id: string
  produto_id: string | null
  nome: string
  quantidade: string
  unidade: 'un' | 'kg'
  preco_unitario: string
  adicionais: { grupo: string; nome: string; preco_extra: string }[]
  total: string
  observacao: string | null
  status: string
  motivo_cancelamento?: string | null
}

export interface Pedido {
  id: string
  numero: number
  status: string
  origem: string
  total: string
  observacao: string | null
  criado_em: string
  itens: ItemPedido[]
}

export interface Sessao {
  id: string
  status: string
  nome_cliente: string | null
  subtotal: string
  taxa_servico: string
  desconto: string
  total: string
  total_pago: string
  pedidos: Pedido[]
  /** Chamados em aberto: 'garcom', 'conta'. */
  chamados: string[]
}

export interface InfoQr {
  loja: {
    nome: string
    slug: string
    logo_url: string | null
    cor_primaria: string | null
    mensagem_boas_vindas: string | null
    aberta: boolean
    /** Mensalidade da loja em atraso: cardápio sem pedidos pelo QR. */
    indisponivel?: boolean
    /** Pix pelo sistema: 'psp' (confirma sozinho), 'estatico' ou null. */
    pix: 'psp' | 'estatico' | null
    pagamento_antecipado: boolean
    aceita_pagar_no_caixa: boolean
  }
  ponto: { tipo: 'mesa' | 'balcao' | 'totem'; identificador: string }
  sessao: Sessao | null
}

export interface PedidoCriado {
  pedido: Pedido
  sessao: Sessao
  sessao_token: string | null
}

export interface ErroItem {
  indice: number
  produto_id: string
  erro: string
  mensagem: string
}

export const STATUS_PEDIDO: Record<string, string> = {
  aguardando_confirmacao: 'Aguardando confirmação',
  aguardando_pagamento: 'Aguardando pagamento',
  recebido: 'Recebido',
  em_preparo: 'Em preparo',
  pronto: 'Pronto',
  entregue: 'Entregue',
  cancelado: 'Cancelado',
}
