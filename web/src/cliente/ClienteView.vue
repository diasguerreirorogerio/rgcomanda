<script setup lang="ts">
/**
 * Cardápio do cliente (/m/<qr_token>). A marca em destaque é a da loja;
 * a do RG Comanda aparece só discreta no rodapé. Conteúdo real na Fase 4.
 */
import RodapeMarca from '@/shared/components/RodapeMarca.vue'

defineProps<{ token: string }>()
</script>

<template>
  <main class="cliente">
    <h1>Cardápio</h1>
    <p>Carregando o cardápio da mesa…</p>
  </main>
  <RodapeMarca discreto />
</template>

<style scoped>
.cliente {
  flex: 1;
  padding: 1rem;
}
</style>
