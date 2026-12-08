<script setup lang="ts">
import AreaInterna from '@/shared/components/AreaInterna.vue'
</script>

<template>
  <AreaInterna titulo="Administração">
    <template #menu>
      <RouterLink :to="{ name: 'admin' }" class="aba" exact-active-class="ativa">Início</RouterLink>
      <RouterLink :to="{ name: 'admin-usuarios' }" class="aba" active-class="ativa">
        Usuários
      </RouterLink>
    </template>
    <RouterView />
  </AreaInterna>
</template>

<style scoped>
.aba {
  display: inline-flex;
  align-items: center;
  min-height: var(--toque-min);
  padding: 0 1rem;
  border-radius: var(--raio);
  text-decoration: none;
  color: var(--cor-texto);
}
.ativa {
  background: var(--cor-fundo-suave);
  font-weight: 600;
  color: var(--cor-primaria-escura);
}
</style>
