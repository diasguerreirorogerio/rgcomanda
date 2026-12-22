<script setup lang="ts">
import AreaInterna from '@/shared/components/AreaInterna.vue'
import EsgotadosLista from './EsgotadosLista.vue'
</script>

<template>
  <AreaInterna titulo="Esgotados" cartao>
    <template #menu>
      <RouterLink :to="{ name: 'painel' }" class="aba">← Painel</RouterLink>
    </template>
    <EsgotadosLista />
  </AreaInterna>
</template>
