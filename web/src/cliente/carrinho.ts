/**
 * Carrinho do cliente, um por QR. Fica em memória e no sessionStorage (com
 * try/catch), para sobreviver a um recarregamento da página.
 *
 * A chave de idempotência do envio é criada na primeira tentativa e reusada
 * até o servidor confirmar: duplo toque ou rede instável não duplicam pedido.
 */
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { gravar, ler } from '@/shared/armazenamento'
import { deCentavos, multiplicar, paraCentavos, paraMilesimos } from './centavos'
import { precoAtual, type Produto } from './tipos'

export interface ItemCarrinho {
  /** Identifica a linha (o mesmo produto com adicionais diferentes vira outra linha). */
  chave: string
  produto_id: string
  nome: string
  unidade: 'un' | 'kg'
  /** Preço do produto + adicionais, como string decimal (prévia). */
  preco_unitario: string
  quantidade: string
  opcoes: string[]
  opcoes_nomes: string[]
  observacao: string
}

interface Estado {
  itens: ItemCarrinho[]
  observacao: string
  nome_cliente: string
  chave_envio: string | null
}

function novaChave(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID()
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}-${Math.random()
    .toString(36)
    .slice(2)}`
}

export const useCarrinho = defineStore('carrinho', () => {
  const token = ref<string | null>(null)
  const itens = ref<ItemCarrinho[]>([])
  const observacao = ref('')
  const nomeCliente = ref('')
  const chaveEnvio = ref<string | null>(null)

  const armazenamento = () => `rgc:carrinho:${token.value}`

  function salvar(): void {
    if (!token.value) return
    const e: Estado = {
      itens: itens.value,
      observacao: observacao.value,
      nome_cliente: nomeCliente.value,
      chave_envio: chaveEnvio.value,
    }
    gravar(armazenamento(), JSON.stringify(e), 'sessao')
  }

  /** Carrega o carrinho deste QR (cada mesa tem o seu). */
  function iniciar(t: string): void {
    if (token.value === t) return
    token.value = t
    itens.value = []
    observacao.value = ''
    nomeCliente.value = ''
    chaveEnvio.value = null
    const bruto = ler(armazenamento(), 'sessao')
    if (!bruto) return
    try {
      const e = JSON.parse(bruto) as Partial<Estado>
      itens.value = Array.isArray(e.itens) ? e.itens : []
      observacao.value = e.observacao ?? ''
      nomeCliente.value = e.nome_cliente ?? ''
      chaveEnvio.value = e.chave_envio ?? null
    } catch {
      // conteúdo corrompido: começa vazio
    }
  }

  function mudou(): void {
    // Carrinho mudou: um envio novo precisa de chave nova.
    chaveEnvio.value = null
    salvar()
  }

  function adicionar(
    produto: Produto,
    quantidade: string,
    opcoes: { id: string; nome: string; preco_extra: string }[],
    obs: string,
  ): void {
    const ids = opcoes.map((o) => o.id)
    const chave = `${produto.id}|${[...ids].sort().join(',')}|${obs.trim()}`
    const unitario =
      paraCentavos(precoAtual(produto)) + opcoes.reduce((s, o) => s + paraCentavos(o.preco_extra), 0)
    const existente = produto.unidade === 'un' ? itens.value.find((i) => i.chave === chave) : null
    if (existente) {
      const q = Math.min(99, Number(existente.quantidade) + Number(quantidade))
      existente.quantidade = String(q)
    } else {
      itens.value.push({
        chave: produto.unidade === 'un' ? chave : `${chave}|${novaChave()}`,
        produto_id: produto.id,
        nome: produto.nome,
        unidade: produto.unidade,
        preco_unitario: deCentavos(unitario),
        quantidade,
        opcoes: ids,
        opcoes_nomes: opcoes.map((o) => o.nome),
        observacao: obs.trim(),
      })
    }
    mudou()
  }

  function alterarQuantidade(chave: string, delta: number): void {
    const item = itens.value.find((i) => i.chave === chave)
    if (!item) return
    if (item.unidade === 'kg') {
      if (delta < 0) remover(chave)
      return
    }
    const q = Number(item.quantidade) + delta
    if (q <= 0) return remover(chave)
    item.quantidade = String(Math.min(99, q))
    mudou()
  }

  function remover(chave: string): void {
    itens.value = itens.value.filter((i) => i.chave !== chave)
    mudou()
  }

  function definirObservacao(v: string): void {
    observacao.value = v
    mudou()
  }

  function definirNome(v: string): void {
    nomeCliente.value = v
    mudou()
  }

  /** Chave do envio atual, criada uma vez e guardada até o sucesso. */
  function chaveDoEnvio(): string {
    if (!chaveEnvio.value) {
      chaveEnvio.value = novaChave()
      salvar()
    }
    return chaveEnvio.value
  }

  function limpar(): void {
    itens.value = []
    observacao.value = ''
    chaveEnvio.value = null
    salvar()
  }

  const totalCentavos = computed(() =>
    itens.value.reduce(
      (s, i) => s + multiplicar(paraCentavos(i.preco_unitario), paraMilesimos(i.quantidade)),
      0,
    ),
  )
  const total = computed(() => deCentavos(totalCentavos.value))
  const quantidadeItens = computed(() =>
    itens.value.reduce((s, i) => s + (i.unidade === 'un' ? Number(i.quantidade) : 1), 0),
  )

  function corpoDoPedido() {
    return {
      itens: itens.value.map((i) => ({
        produto_id: i.produto_id,
        quantidade: i.quantidade,
        opcoes: i.opcoes,
        observacao: i.observacao || null,
      })),
      observacao: observacao.value.trim() || null,
      nome_cliente: nomeCliente.value.trim() || null,
    }
  }

  return {
    token,
    itens,
    observacao,
    nomeCliente,
    total,
    quantidadeItens,
    iniciar,
    adicionar,
    alterarQuantidade,
    remover,
    definirObservacao,
    definirNome,
    chaveDoEnvio,
    limpar,
    corpoDoPedido,
  }
})
