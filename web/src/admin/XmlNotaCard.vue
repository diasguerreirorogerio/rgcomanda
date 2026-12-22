<script setup lang="ts">
/** Importar o XML da NF-e de compra: confere a prévia, liga cada item a um insumo e grava. */
import { computed, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarReais } from '@/shared/formato'
import { lerArquivo, mensagem } from './gestao/util'

interface Insumo {
  id: string
  nome: string
  unidade: string
  ativo: boolean
}
interface ItemPrevia {
  numero: number
  codigo: string
  descricao: string
  unidade: string
  quantidade: string
  custo: string
  insumo_id: string | null
  fator: string
  sugestao: 'anterior' | 'nome' | null
}
interface Previa {
  chave: string
  numero: string | null
  emitida_em: string | null
  emitente: { documento: string | null; nome: string; fantasia: string | null }
  fornecedor: { id: string; nome: string } | null
  total: string
  itens: ItemPrevia[]
  duplicatas: { numero: string | null; vencimento: string; valor: string }[]
  ja_importada: boolean
  outro_destinatario: boolean
}

const props = defineProps<{ insumos: Insumo[] }>()
const emit = defineEmits<{ importada: [mensagem: string] }>()

const xml = ref('')
const previa = ref<Previa | null>(null)
const escolhas = ref<Record<number, { insumo_id: string; fator: string }>>({})
const pago = ref(false)
const forma = ref('pix')
const erro = ref('')
const ocupado = ref(false)
const ativos = computed(() => props.insumos.filter((i) => i.ativo))
const ligados = computed(() => Object.values(escolhas.value).filter((e) => e.insumo_id).length)

async function escolherArquivo(ev: Event): Promise<void> {
  const arq = (ev.target as HTMLInputElement).files?.[0]
  if (!arq) return
  erro.value = ''
  previa.value = null
  ocupado.value = true
  try {
    xml.value = await lerArquivo(arq)
    const p = await api<Previa>('/admin/compras/xml/previa', { method: 'POST', json: { xml: xml.value } })
    previa.value = p
    escolhas.value = Object.fromEntries(
      p.itens.map((i) => [i.numero, { insumo_id: i.insumo_id ?? '', fator: i.fator.replace('.', ',') }]),
    )
  } catch (e) {
    erro.value = mensagem(e, 'Não foi possível ler o arquivo.')
  } finally {
    ocupado.value = false
    ;(ev.target as HTMLInputElement).value = ''
  }
}

function unidadeInsumo(id: string): string {
  return props.insumos.find((i) => i.id === id)?.unidade ?? ''
}

async function importar(): Promise<void> {
  if (!previa.value || ocupado.value) return
  erro.value = ''
  const itens = []
  for (const it of previa.value.itens) {
    const e = escolhas.value[it.numero]
    const fator = (e?.fator || '1').replace(',', '.')
    if (e?.insumo_id && !(Number(fator) > 0)) {
      erro.value = `Fator inválido no item ${it.numero}.`
      return
    }
    itens.push({ numero: it.numero, insumo_id: e?.insumo_id || null, fator })
  }
  ocupado.value = true
  try {
    await api('/admin/compras/xml', {
      method: 'POST',
      json: { xml: xml.value, itens, pago: pago.value, forma_pagamento: pago.value ? forma.value : null },
    })
    emit('importada', `Nota ${previa.value.numero ?? ''} importada: ${ligados.value} item(ns) no estoque.`)
    previa.value = null
    xml.value = ''
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    ocupado.value = false
  }
}
</script>

<template>
  <section class="cartao">
    <h3>Importar XML da nota</h3>
    <p class="dica">
      Escolha o XML da NF-e que o fornecedor mandou. Cada item ligado a um insumo entra no estoque com o
      custo da nota (frete, desconto, IPI e ST inclusos) e as duplicatas viram contas a pagar.
    </p>
    <label class="arquivo">
      Arquivo XML
      <input type="file" accept=".xml,text/xml,application/xml" :disabled="ocupado" @change="escolherArquivo" />
    </label>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>

    <form v-if="previa" @submit.prevent="importar">
      <p>
        <strong>{{ previa.fornecedor?.nome ?? previa.emitente.fantasia ?? previa.emitente.nome }}</strong>
        <small v-if="!previa.fornecedor"> (fornecedor novo, será cadastrado)</small>
        · nota {{ previa.numero }} · {{ formatarReais(previa.total) }}
      </p>
      <p v-if="previa.ja_importada" class="aviso" role="alert">Esta nota já foi importada.</p>
      <p v-if="previa.outro_destinatario" class="aviso" role="status">
        Atenção: a nota foi emitida para outro CNPJ.
      </p>
      <div class="rolagem">
        <table>
          <thead>
            <tr>
              <th>Item da nota</th>
              <th class="num">Qtd.</th>
              <th class="num">Custo</th>
              <th>Insumo</th>
              <th>Conversão</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="it in previa.itens" :key="it.numero">
              <td>{{ it.descricao }} <small>{{ it.codigo }}</small></td>
              <td class="num">{{ it.quantidade.replace('.', ',') }} {{ it.unidade }}</td>
              <td class="num">{{ formatarReais(it.custo) }}</td>
              <td>
                <select v-model="escolhas[it.numero].insumo_id" :aria-label="`Insumo para ${it.descricao}`">
                  <option value="">Não entra no estoque</option>
                  <option v-for="i in ativos" :key="i.id" :value="i.id">{{ i.nome }} ({{ i.unidade }})</option>
                </select>
                <small v-if="it.sugestao === 'anterior'"> · como na última nota</small>
              </td>
              <td>
                <input
                  v-if="escolhas[it.numero].insumo_id"
                  v-model="escolhas[it.numero].fator"
                  inputmode="decimal"
                  class="fator"
                  :aria-label="`Fator para ${it.descricao}`"
                />
                <small v-if="escolhas[it.numero].insumo_id">
                  {{ unidadeInsumo(escolhas[it.numero].insumo_id) }} por {{ it.unidade }}
                </small>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="previa.duplicatas.length" class="dica">
        Contas a pagar:
        {{ previa.duplicatas.map((d) => `${formatarReais(d.valor)} em ${d.vencimento.split('-').reverse().join('/')}`).join(' · ') }}
      </p>
      <p v-else class="dica">Sem duplicatas na nota: uma conta com o total, vencendo hoje.</p>
      <label class="marca"><input v-model="pago" type="checkbox" /> Já paga</label>
      <label v-if="pago">
        Forma
        <select v-model="forma">
          <option value="pix">Pix</option>
          <option value="boleto">Boleto</option>
          <option value="dinheiro">Dinheiro</option>
          <option value="cartao">Cartão</option>
          <option value="transferencia">Transferência</option>
        </select>
      </label>
      <button type="submit" class="primario" :disabled="ocupado || previa.ja_importada">Importar nota</button>
    </form>
  </section>
</template>

<style scoped>
.fator {
  width: 6rem;
}
</style>
