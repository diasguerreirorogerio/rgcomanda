<script setup lang="ts">
/** Moldura das áreas internas (painel, atendente, caixa, admin, plataforma). */
import { BRAND } from '@/shared/brand'
import RodapeMarca from './RodapeMarca.vue'

defineProps<{ titulo: string }>()
</script>

<template>
  <header class="cabecalho">
    <img :src="BRAND.logo" alt="" width="32" height="32" />
    <strong>{{ BRAND.produto }}</strong>
    <span class="area">{{ titulo }}</span>
  </header>
  <main class="conteudo">
    <slot />
  </main>
  <RodapeMarca />
</template>

<style scoped>
.cabecalho {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  padding: 0.75rem 1rem;
  background: var(--cor-primaria);
  color: #fff;
}
.area {
  margin-left: auto;
  opacity: 0.9;
}
.conteudo {
  flex: 1;
  padding: 1rem;
}
</style>
