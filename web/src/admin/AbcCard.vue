<script setup lang="ts">
/** Curva ABC: quais produtos sustentam as vendas e quais quase não saem. */
import { computed, ref } from 'vue'
import { formatarReais } from '@/shared/formato'

export interface LinhaAbc {
  classe: 'A' | 'B' | 'C'
  produto: string
  categoria: string
  quantidade: string
  total: string
  participacao_pct: string
}

const props = defineProps<{ linhas: LinhaAbc[] }>()
const NOMES = {
  A: 'somam 80% das vendas: não deixe faltar',
  B: 'os 15% seguintes',
  C: 'vendem pouco ou nada: reveja preço, foto ou se vale manter',
}
const classe = ref<'A' | 'B' | 'C'>('A')
const grupos = computed(() =>
  (['A', 'B', 'C'] as const).map((c) => ({
    classe: c,
    linhas: props.linhas.filter((l) => l.classe === c),
  })),
)
const visiveis = computed(() => props.linhas.filter((l) => l.classe === classe.value))
const vendeu = computed(() => props.linhas.some((l) => Number(l.total) > 0))
</script>

<template>
  <p v-if="!vendeu" class="vazio">Nenhuma venda no período.</p>
  <template v-else>
    <div class="classes" role="group" aria-label="Classe">
      <button
        v-for="g in grupos"
        :key="g.classe"
        type="button"
        :aria-pressed="classe === g.classe"
        @click="classe = g.classe"
      >
        {{ g.classe }} · {{ g.linhas.length }}
      </button>
    </div>
    <p class="vazio">Classe {{ classe }}: {{ NOMES[classe] }}.</p>
    <div class="rolagem">
      <table>
        <thead>
          <tr>
            <th>Produto</th>
            <th class="num">Qtd.</th>
            <th class="num">Total</th>
            <th class="num">% das vendas</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(l, i) in visiveis" :key="i">
            <td>
              {{ l.produto }} <small>{{ l.categoria }}</small>
            </td>
            <td class="num">{{ l.quantidade.replace('.', ',') }}</td>
            <td class="num">{{ formatarReais(l.total) }}</td>
            <td class="num">{{ l.participacao_pct.replace('.', ',') }}%</td>
          </tr>
        </tbody>
      </table>
    </div>
  </template>
</template>

<style scoped>
.classes {
  display: flex;
  gap: 0.375rem;
}
.classes [aria-pressed='true'] {
  border-color: var(--cor-primaria);
  background: var(--cor-primaria);
  color: #fff;
  font-weight: 700;
}
.rolagem {
  max-height: 24rem;
  overflow: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
}
th,
td {
  text-align: left;
  padding: 0.375rem 0.25rem;
  border-bottom: 1px solid var(--cor-borda);
}
.num {
  text-align: right;
}
small,
.vazio {
  color: var(--cor-texto-suave);
}
</style>
