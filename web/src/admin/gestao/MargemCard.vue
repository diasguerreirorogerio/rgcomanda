<script setup lang="ts">
/** Custo e margem por produto (ficha técnica) e CMV do período. */
import { computed, onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarReais } from '@/shared/formato'
import { baixarCsv, diasAtras, faixaMargem, isoLocal, mensagem, pct } from './util'

interface Item {
  produto_id: string
  produto: string
  categoria: string
  preco: string
  custo: string | null
  custo_completo: boolean
  margem: string | null
  margem_pct: string | null
  cmv_pct: string | null
  vendidos: string
  receita: string
  cmv: string
  lucro_bruto: string
}
interface Margem {
  itens: Item[]
  totais: {
    receita: string
    receita_rodizio: string
    cmv: string
    cmv_pct: string | null
    lucro_bruto: string
    produtos_sem_custo: number
  }
}

const de = ref(diasAtras(29))
const ate = ref(isoLocal(new Date()))
const dados = ref<Margem | null>(null)
const erro = ref('')
const soVendidos = ref(false)
const ordem = ref<'categoria' | 'margem'>('categoria')
const q = computed(() => `de=${de.value}&ate=${ate.value}`)

const itens = computed(() => {
  let l = dados.value?.itens ?? []
  if (soVendidos.value) l = l.filter((i) => Number(i.vendidos) > 0)
  if (ordem.value === 'margem')
    l = [...l].sort((a, b) => Number(a.margem_pct ?? 999) - Number(b.margem_pct ?? 999))
  return l
})

async function carregar(): Promise<void> {
  erro.value = ''
  try {
    dados.value = await api<Margem>(`/admin/margem?${q.value}`)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function csv(): Promise<void> {
  try {
    await baixarCsv(`/admin/margem.csv?${q.value}`, `rgcomanda-margem-${de.value}-a-${ate.value}.csv`)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

onMounted(carregar)
</script>

<template>
  <section class="bloco">
    <h3>Custo e margem por produto</h3>
    <p class="dica">
      O custo vem da ficha técnica (Estoque) com o último custo de cada insumo. O CMV do período usa o
      custo de hoje sobre o que foi vendido.
    </p>
    <form class="filtro" @submit.prevent="carregar">
      <label>De <input v-model="de" type="date" required /></label>
      <label>Até <input v-model="ate" type="date" required /></label>
      <button type="submit" class="primario">Ver</button>
      <button type="button" @click="csv">Baixar CSV</button>
    </form>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <template v-if="dados">
      <div class="cartoes">
        <div class="cartao"><small>Receita</small><strong>{{ formatarReais(dados.totais.receita) }}</strong></div>
        <div class="cartao">
          <small>CMV</small><strong>{{ formatarReais(dados.totais.cmv) }}</strong>
          <small>{{ pct(dados.totais.cmv_pct) }} da receita</small>
        </div>
        <div class="cartao"><small>Lucro bruto</small><strong>{{ formatarReais(dados.totais.lucro_bruto) }}</strong></div>
      </div>
      <p v-if="dados.totais.produtos_sem_custo" class="aviso" role="status">
        {{ dados.totais.produtos_sem_custo }} produto(s) sem ficha técnica ou com insumo sem custo: a margem
        deles não aparece.
      </p>
      <p v-if="Number(dados.totais.receita_rodizio)" class="dica">
        Inclui {{ formatarReais(dados.totais.receita_rodizio) }} de rodízio.
      </p>
      <div class="opcoes-tabela">
        <label class="marca"><input v-model="soVendidos" type="checkbox" /> Só o que vendeu</label>
        <label>
          Ordenar
          <select v-model="ordem">
            <option value="categoria">Por categoria</option>
            <option value="margem">Menor margem primeiro</option>
          </select>
        </label>
      </div>
      <div class="rolagem">
        <table>
          <thead>
            <tr>
              <th>Produto</th>
              <th class="num">Preço</th>
              <th class="num">Custo</th>
              <th class="num">Margem</th>
              <th class="num">Vendidos</th>
              <th class="num">CMV</th>
              <th class="num">Lucro</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="i in itens" :key="i.produto_id" :class="`faixa-${faixaMargem(i.custo_completo ? i.margem_pct : null)}`">
              <td>{{ i.produto }} <small>{{ i.categoria }}</small></td>
              <td class="num">{{ formatarReais(i.preco) }}</td>
              <td class="num">
                {{ i.custo ? formatarReais(i.custo) : 'sem ficha' }}<small v-if="i.custo && !i.custo_completo"> (incompleto)</small>
              </td>
              <td class="num">{{ i.margem ? `${formatarReais(i.margem)} · ${pct(i.margem_pct)}` : '—' }}</td>
              <td class="num">{{ i.vendidos.replace('.', ',') }}</td>
              <td class="num">{{ formatarReais(i.cmv) }}</td>
              <td class="num">{{ formatarReais(i.lucro_bruto) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>

<style scoped>
.faixa-baixa td:nth-child(4) {
  color: var(--cor-erro);
  font-weight: 600;
}
.faixa-sem td:nth-child(3) {
  color: var(--cor-texto-suave, #666);
}
</style>
