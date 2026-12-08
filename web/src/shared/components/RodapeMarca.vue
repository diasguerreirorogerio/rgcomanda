<script setup lang="ts">
import { RODAPE } from '@/shared/brand'

defineProps<{ discreto?: boolean }>()
</script>

<template>
  <footer class="rodape" :class="{ discreto }">{{ RODAPE }}</footer>
</template>

<style scoped>
.rodape {
  margin-top: auto;
  padding: 1rem;
  text-align: center;
  font-size: 0.875rem;
  color: var(--cor-texto-suave);
}
.discreto {
  font-size: 0.75rem;
}
</style>
