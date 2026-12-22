<script setup lang="ts">
/** Moldura das áreas internas (painel, atendente, caixa, admin, plataforma). */
import { useRouter } from 'vue-router'
import { useAuth } from '@/shared/auth'
import { BRAND } from '@/shared/brand'
import { NOME_PERFIL } from '@/shared/perfis'
import RodapeMarca from './RodapeMarca.vue'

defineProps<{ titulo: string }>()

const auth = useAuth()
const router = useRouter()

async function sair() {
  await auth.sair()
  await router.replace({ name: 'entrar' })
}
</script>

<template>
  <header class="cabecalho">
    <img :src="BRAND.logo" alt="" width="32" height="32" />
    <strong>{{ BRAND.produto }}</strong>
    <span class="area">{{ titulo }}</span>
    <span v-if="auth.usuario" class="usuario">
      {{ auth.usuario.nome }}
      <small>
        {{ NOME_PERFIL[auth.usuario.perfil] }}<template v-if="auth.usuario.loja">
          · {{ auth.usuario.loja.nome }}</template
        >
      </small>
    </span>
    <RouterLink v-if="auth.usuario?.loja" to="/ponto" class="senha">Ponto</RouterLink>
    <RouterLink v-if="auth.usuario" to="/minha-senha" class="senha">Minha senha</RouterLink>
    <RouterLink
      v-if="auth.usuario && ['gerente', 'dono', 'superadmin'].includes(auth.usuario.perfil)"
      to="/duas-etapas"
      class="senha"
      >Duas etapas</RouterLink
    >
    <button v-if="auth.usuario" type="button" class="sair" @click="sair">Sair</button>
  </header>
  <nav v-if="$slots.menu" class="menu"><slot name="menu" /></nav>
  <main class="conteudo">
    <slot />
  </main>
  <RodapeMarca />
</template>

<style scoped>
.cabecalho {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.75rem;
  padding: 0.5rem 1rem;
  background: var(--cor-primaria);
  color: #fff;
}
.area {
  opacity: 0.9;
}
.usuario {
  margin-left: auto;
  display: grid;
  text-align: right;
  line-height: 1.2;
}
.usuario small {
  opacity: 0.85;
}
.senha {
  color: #fff;
  padding: 0.5rem 0.25rem;
}
.sair {
  background: transparent;
  color: #fff;
  border-color: rgb(255 255 255 / 0.6);
}
.menu {
  display: flex;
  gap: 0.25rem;
  padding: 0.5rem 1rem;
  border-bottom: 1px solid var(--cor-borda);
  overflow-x: auto;
}
.conteudo {
  flex: 1;
  padding: 1rem;
}
</style>
