<script setup lang="ts">
import { useRouter } from 'vue-router'
import { useAuth } from './auth'
import RodapeMarca from './components/RodapeMarca.vue'
import { ROTA_INICIAL } from './perfis'

const auth = useAuth()
const router = useRouter()

async function trocarUsuario() {
  await auth.sair()
  await router.replace({ name: 'entrar' })
}
</script>

<template>
  <div class="area-interna tela-acesso">
  <main class="vazio">
    <h1>Sem acesso</h1>
    <p>Seu perfil não tem permissão para abrir esta área.</p>
    <RouterLink v-if="auth.usuario" :to="ROTA_INICIAL[auth.usuario.perfil]" class="botao">
      Ir para minha área
    </RouterLink>
    <button type="button" @click="trocarUsuario">Entrar com outro usuário</button>
  </main>
  <RodapeMarca />
  </div>
</template>

<style scoped>
.vazio {
  flex: 1;
  display: grid;
  place-content: center;
  justify-items: center;
  gap: 0.75rem;
  text-align: center;
  padding: 2rem;
}
.botao {
  display: inline-flex;
  align-items: center;
  text-decoration: none;
}
</style>
