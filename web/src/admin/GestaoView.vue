<script setup lang="ts">
/** Gestão: margem, previsão de produção, conferência de cartões, rodízios e ponto. */
import { ref } from 'vue'
import MargemCard from './gestao/MargemCard.vue'
import ResultadoCard from './gestao/ResultadoCard.vue'
import PrevisaoCard from './gestao/PrevisaoCard.vue'
import ConferenciaCard from './gestao/ConferenciaCard.vue'
import RodiziosCard from './gestao/RodiziosCard.vue'
import PontoEquipeCard from './gestao/PontoEquipeCard.vue'

const ABAS = [
  { id: 'margem', nome: 'Custo e margem' },
  { id: 'resultado', nome: 'Resultado' },
  { id: 'previsao', nome: 'Previsão de produção' },
  { id: 'conferencia', nome: 'Cartões e repasses' },
  { id: 'rodizios', nome: 'Rodízios' },
  { id: 'ponto', nome: 'Ponto da equipe' },
] as const
type Aba = (typeof ABAS)[number]['id']
const aba = ref<Aba>('margem')
</script>

<template>
  <h2>Gestão</h2>
  <div class="abas abas-pagina" role="tablist">
    <button
      v-for="a in ABAS"
      :key="a.id"
      type="button"
      role="tab"
      :aria-selected="aba === a.id"
      :class="{ ativa: aba === a.id }"
      @click="aba = a.id"
    >
      {{ a.nome }}
    </button>
  </div>
  <MargemCard v-if="aba === 'margem'" />
  <ResultadoCard v-else-if="aba === 'resultado'" />
  <PrevisaoCard v-else-if="aba === 'previsao'" />
  <ConferenciaCard v-else-if="aba === 'conferencia'" />
  <RodiziosCard v-else-if="aba === 'rodizios'" />
  <PontoEquipeCard v-else />
</template>

<style scoped>
:deep(.filtro) {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.75rem;
  margin-bottom: 0.75rem;
}
:deep(td.num),
:deep(th.num) {
  text-align: right;
}
</style>
