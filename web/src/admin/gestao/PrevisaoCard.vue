<script setup lang="ts">
/** Previsão de vendas: quanto produzir num dia pelo histórico do mesmo dia da semana. */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { baixarCsv, diasAtras, mensagem } from './util'

interface Previsao {
  data: string
  dia_semana: string
  dias_considerados: string[]
  itens: {
    produto_id: string
    produto: string
    categoria: string
    unidade: string
    media: string
    minimo: string
    maximo: string
    ultimo: string
    sugerido: string
  }[]
  insumos: { insumo_id: string; insumo: string; unidade: string; necessario: string; saldo: string; falta: string }[]
}

const data = ref(diasAtras(-1))
const semanas = ref(8)
const margem = ref(10)
const dados = ref<Previsao | null>(null)
const erro = ref('')

const q = () => `data=${data.value}&semanas=${semanas.value}&margem_pct=${margem.value}`
const num = (v: string) => v.replace('.', ',')

async function carregar(): Promise<void> {
  erro.value = ''
  try {
    dados.value = await api<Previsao>(`/admin/previsao?${q()}`)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function csv(): Promise<void> {
  try {
    await baixarCsv(`/admin/previsao.csv?${q()}`, `rgcomanda-previsao-${data.value}.csv`)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

onMounted(carregar)
</script>

<template>
  <section class="bloco">
    <h3>Previsão de produção</h3>
    <form class="filtro" @submit.prevent="carregar">
      <label>Dia <input v-model="data" type="date" required /></label>
      <label>Semanas de histórico <input v-model.number="semanas" type="number" min="2" max="26" /></label>
      <label>Folga (%) <input v-model.number="margem" type="number" min="0" max="100" /></label>
      <button type="submit" class="primario">Ver</button>
      <button type="button" @click="csv">Baixar CSV</button>
    </form>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <template v-if="dados">
      <p class="dica">
        Média das últimas {{ semanas }} {{ dados.dia_semana }}s com venda
        ({{ dados.dias_considerados.length }} dias), mais {{ margem }}% de folga.
      </p>
      <p v-if="!dados.itens.length" class="vazio">Sem histórico de vendas neste dia da semana.</p>
      <div v-else class="rolagem">
        <table>
          <thead>
            <tr>
              <th>Produto</th>
              <th class="num">Média</th>
              <th class="num">Menor</th>
              <th class="num">Maior</th>
              <th class="num">Última</th>
              <th class="num">Produzir</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="i in dados.itens" :key="i.produto_id">
              <td>{{ i.produto }} <small>{{ i.categoria }}</small></td>
              <td class="num">{{ num(i.media) }}</td>
              <td class="num">{{ num(i.minimo) }}</td>
              <td class="num">{{ num(i.maximo) }}</td>
              <td class="num">{{ num(i.ultimo) }}</td>
              <td class="num"><strong>{{ num(i.sugerido) }} {{ i.unidade }}</strong></td>
            </tr>
          </tbody>
        </table>
      </div>
      <template v-if="dados.insumos.length">
        <h4>Insumos para essa produção</h4>
        <table>
          <thead>
            <tr><th>Insumo</th><th class="num">Precisa</th><th class="num">Em estoque</th><th class="num">Falta</th></tr>
          </thead>
          <tbody>
            <tr v-for="i in dados.insumos" :key="i.insumo_id">
              <td>{{ i.insumo }}</td>
              <td class="num">{{ num(i.necessario) }} {{ i.unidade }}</td>
              <td class="num">{{ num(i.saldo) }}</td>
              <td class="num" :class="{ falta: Number(i.falta) > 0 }">{{ num(i.falta) }}</td>
            </tr>
          </tbody>
        </table>
      </template>
    </template>
  </section>
</template>

<style scoped>
.falta {
  color: var(--cor-erro);
  font-weight: 600;
}
</style>
