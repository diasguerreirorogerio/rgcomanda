<script setup lang="ts">
import { BRAND } from '@/shared/brand'
import RodapeMarca from './components/RodapeMarca.vue'

const areas = [
  { rota: '/painel', nome: 'Cozinha' },
  { rota: '/atendente', nome: 'Atendente' },
  { rota: '/caixa', nome: 'Caixa' },
  { rota: '/admin', nome: 'Administração' },
]
</script>

<template>
  <div class="area-interna tela-acesso">
  <main class="inicio">
    <img :src="BRAND.logo" alt="" width="72" height="72" />
    <h1>{{ BRAND.produto }}</h1>
    <nav aria-label="Áreas do sistema">
      <RouterLink v-for="a in areas" :key="a.rota" :to="a.rota" class="botao">{{ a.nome }}</RouterLink>
    </nav>
  </main>
  <RodapeMarca />
  </div>
</template>

<style scoped>
.inicio {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 1rem;
  padding: 2rem;
}
nav {
  display: grid;
  gap: 0.75rem;
  width: min(320px, 100%);
}
.botao {
  display: flex;
  align-items: center;
  justify-content: center;
  text-decoration: none;
  color: var(--cor-texto);
}
</style>
