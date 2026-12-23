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
  /** Alérgenos e restrições (ver `shared/alergenos.ts`). */
  alergenos?: string[]
  /** Quantidade limitada por dia: quanto ainda dá para pedir hoje. */
  restam?: string
  serve_pessoas?: number | null
  /** Botões de observação ("sem cebola"). */
  observacoes_rapidas?: string[]
  /** Em promoção agora: o preço que vale e o nome da promoção. */
  preco_promocional?: string
  promocao?: string
}

/** "Serve 2 pessoas", ou vazio. */
export const textoServe = (p: Produto): string =>
  p.serve_pessoas ? `Serve ${p.serve_pessoas} ${p.serve_pessoas === 1 ? 'pessoa' : 'pessoas'}` : ''

/** O preço cobrado agora (o servidor confere no envio). */
export const precoAtual = (p: Produto): string => p.preco_promocional ?? p.preco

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
  mais_pedidos?: string[]
}

export interface ItemPedido {
  id: string
  produto_id: string | null
  nome: string
  quantidade: string
  unidade: 'un' | 'kg'
  preco_unitario: string
  adicionais: { grupo: string; nome: string; preco_extra: string; opcao_id?: string | null }[]
  total: string
  observacao: string | null
  status: string
  motivo_cancelamento?: string | null
  /** Incluso no rodízio da mesa (sai a R$ 0). */
  rodizio?: boolean
  /** Cortesia da casa (sai a R$ 0). */
  cortesia?: boolean
}

export interface Pedido {
  id: string
  numero: number
  status: string
  origem: string
  total: string
  observacao: string | null
  /** Quem pediu (opcional). */
  nome_cliente?: string | null
  urgente?: boolean
  criado_em: string
  itens: ItemPedido[]
}

export interface Sessao {
  id: string
  status: string
  nome_cliente: string | null
  subtotal: string
  taxa_servico: string
  couvert?: string
  cobrar_couvert?: boolean
  consumacao_complemento?: string
  rodizio?: {
    id: string
    nome: string
    adultos: number
    criancas: number
    valor: string
    categorias: string[]
  } | null
  /** Pedido online: taxa de entrega (vem da tabela de bairros da loja). */
  taxa_entrega?: string
  entrega?: DadosEntrega | null
  cashback_usado?: string
  fidelidade?: {
    telefone: string
    nome: string | null
    saldo: string
    previsto: string
    pode_usar: boolean
    codigo_indicacao?: string | null
    indicacao_bonus?: string
  } | null
  desconto: string
  /** Cupom aplicado na conta (o desconto é calculado no servidor). */
  cupom_codigo?: string | null
  cupom_desconto?: string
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
    /** Wi-Fi da loja (só no QR da mesa/balcão). */
    wifi?: { nome: string; senha: string | null }
    aberta: boolean
    /** Fechada: quando abre de novo. */
    abre_em?: string | null
    /** Feriado ou dia especial de hoje (ex.: "Natal"). */
    aviso_dia?: string | null
    /** Cozinha cheia: pedidos do cliente pausados até esta hora. */
    pausada_ate?: string | null
    /** Preparo estimado pelos últimos pedidos (null: não mostrar). */
    tempo_preparo_min?: number | null
    /** Mensalidade da loja em atraso: cardápio sem pedidos pelo QR. */
    indisponivel?: boolean
    /** Pix pelo sistema: 'psp' (confirma sozinho), 'estatico' ou null. */
    pix: 'psp' | 'estatico' | null
    /** Cartão online (checkout do provedor) para este ponto. */
    cartao_online?: boolean
    pagamento_antecipado: boolean
    aceita_pagar_no_caixa: boolean
    /** 'pt' e os idiomas que a loja ligou para o cardápio. */
    idiomas?: string[]
    boas_vindas_idiomas?: Record<string, string>
    /** Só no link de pedido online (`/p/<slug>`). */
    online?: ConfigOnline
    fidelidade?: ConfigFidelidade | null
  }
  ponto: { tipo: 'mesa' | 'balcao' | 'totem' | 'online'; identificador: string }
  sessao: Sessao | null
}

export interface ConfigFidelidade {
  pct: string
  validade_dias: number
  resgate_minimo: string
  aniversario?: boolean
  /** Indique um amigo: bônus para quem indicou ("0.00" = desligado). */
  indicacao_bonus?: string
}

export interface ConfigOnline {
  retirada: boolean
  entrega: boolean
  bairros: { nome: string; taxa: string }[]
  pedido_minimo: string
  tempo_retirada_min: number
  tempo_entrega_min: number
  /** 'pix': paga ao pedir; 'na_entrega': paga ao retirar ou receber. */
  pagamento: 'pix' | 'na_entrega'
  /** Aceita pedido com dia e hora marcados. */
  agendamento?: boolean
  aceita_pix?: boolean
  aceita_cartao?: boolean
}

export interface DadosEntrega {
  modalidade: 'retirada' | 'entrega'
  nome: string
  telefone: string
  endereco?: string | null
  complemento?: string | null
  bairro?: string | null
  referencia?: string | null
  /** Dia e hora marcados (ISO); vazio = o quanto antes. */
  agendado_para?: string | null
  /** Só quando paga na retirada/entrega. */
  pagar_com?: 'dinheiro' | 'cartao' | 'pix' | null
  troco_para?: string | null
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
