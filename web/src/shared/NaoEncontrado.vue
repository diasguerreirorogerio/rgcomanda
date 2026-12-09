<script setup lang="ts">
import RodapeMarca from './components/RodapeMarca.vue'
</script>

<template>
  <main class="vazio">
    <h1>Página não encontrada</h1>
    <p>Confira o endereço ou escaneie novamente o QR Code da mesa.</p>
  </main>
  <RodapeMarca />
</template>

<style scoped>
.vazio {
  flex: 1;
  display: grid;
  place-content: center;
  text-align: center;
  padding: 2rem;
}
</style>
