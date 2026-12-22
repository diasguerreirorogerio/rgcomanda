<script setup lang="ts">
/** Gestão: margem, previsão de produção, conferência de cartões, rodízios e ponto. */
import { ref } from 'vue'
import MargemCard from './gestao/MargemCard.vue'
import PrevisaoCard from './gestao/PrevisaoCard.vue'
import ConferenciaCard from './gestao/ConferenciaCard.vue'
import RodiziosCard from './gestao/RodiziosCard.vue'
import PontoEquipeCard from './gestao/PontoEquipeCard.vue'

const ABAS = [
  { id: 'margem', nome: 'Custo e margem' },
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
  <div class="abas" role="tablist">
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
  <PrevisaoCard v-else-if="aba === 'previsao'" />
  <ConferenciaCard v-else-if="aba === 'conferencia'" />
  <RodiziosCard v-else-if="aba === 'rodizios'" />
  <PontoEquipeCard v-else />
</template>

<style scoped>
.abas {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-bottom: 1rem;
}
.abas .ativa {
  background: var(--cor-primaria);
  color: #fff;
}
</style>
