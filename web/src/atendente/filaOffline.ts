/**
 * Fila de pedidos do atendente sem internet. Quando o envio falha por falta
 * de conexão, o pedido fica guardado no aparelho (localStorage) com a mesma
 * Idempotency-Key e é reenviado quando a internet volta. Como a chave é a
 * mesma, um reenvio nunca duplica o pedido na API.
 */
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { gravar, ler } from '@/shared/armazenamento'

export interface PedidoNaFila {
  /** Idempotency-Key do envio (também é o id na fila). */
  id: string
  url: string
  corpo: unknown
  /** Texto curto para a tela, ex.: "Mesa 07 · 3 itens". */
  rotulo: string
  criadoEm: string
  tentativas: number
  /** Erro definitivo da API (pedido recusado); null enquanto só falta conexão. */
  erro: string | null
}

const CHAVE = 'rgcomanda:atendente:fila'
const CHAVE_CARDAPIO = 'rgcomanda:atendente:cardapio'

function carregar(): PedidoNaFila[] {
  const bruto = ler(CHAVE)
  if (!bruto) return []
  try {
    const lista = JSON.parse(bruto)
    return Array.isArray(lista) ? (lista as PedidoNaFila[]) : []
  } catch {
    return []
  }
}

/** Guarda a última cópia do cardápio para lançar pedidos sem internet. */
export function guardarCardapio(cardapio: unknown): void {
  gravar(CHAVE_CARDAPIO, JSON.stringify(cardapio))
}

export function cardapioGuardado<T>(): T | null {
  const bruto = ler(CHAVE_CARDAPIO)
  if (!bruto) return null
  try {
    return JSON.parse(bruto) as T
  } catch {
    return null
  }
}

export const useFilaOffline = defineStore('filaOffline', () => {
  const itens = ref<PedidoNaFila[]>(carregar())
  const enviando = ref(false)
  let timer: ReturnType<typeof setInterval> | null = null

  const pendentes = computed(() => itens.value.filter((i) => !i.erro))
  const recusados = computed(() => itens.value.filter((i) => i.erro))

  function salvar(): void {
    gravar(CHAVE, JSON.stringify(itens.value))
  }

  function guardar(p: { id: string; url: string; corpo: unknown; rotulo: string }): void {
    if (itens.value.some((i) => i.id === p.id)) return
    itens.value.push({ ...p, criadoEm: new Date().toISOString(), tentativas: 0, erro: null })
    salvar()
  }

  function descartar(id: string): void {
    itens.value = itens.value.filter((i) => i.id !== id)
    salvar()
  }

  /**
   * Tenta enviar tudo o que está pendente, em ordem. Para na primeira falta
   * de conexão; um erro da API marca só aquele pedido como recusado.
   * Devolve quantos foram enviados.
   */
  async function enviarPendentes(): Promise<number> {
    if (enviando.value) return 0
    enviando.value = true
    let enviados = 0
    try {
      for (const item of [...pendentes.value]) {
        item.tentativas += 1
        try {
          await api(item.url, {
            method: 'POST',
            json: item.corpo,
            headers: { 'Idempotency-Key': item.id },
          })
          itens.value = itens.value.filter((i) => i.id !== item.id)
          enviados += 1
        } catch (e) {
          if (e instanceof ErroApi && e.status === 0) break
          item.erro = e instanceof Error && e.message ? e.message : 'Pedido recusado.'
        } finally {
          salvar()
        }
      }
    } finally {
      enviando.value = false
    }
    return enviados
  }

  const aoVoltar = () => void enviarPendentes()

  /** Reenvia quando a internet volta e a cada 30 s enquanto houver pendentes. */
  function iniciar(): void {
    if (timer) return
    window.addEventListener('online', aoVoltar)
    timer = setInterval(() => {
      if (pendentes.value.length) void enviarPendentes()
    }, 30000)
    if (pendentes.value.length) void enviarPendentes()
  }

  function parar(): void {
    window.removeEventListener('online', aoVoltar)
    if (timer) clearInterval(timer)
    timer = null
  }

  return { itens, pendentes, recusados, enviando, guardar, descartar, enviarPendentes, iniciar, parar }
})
