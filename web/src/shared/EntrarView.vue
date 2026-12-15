<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, ErroApi } from './api'
import { ler, gravar } from './armazenamento'
import { useAuth } from './auth'
import { BRAND } from './brand'
import RodapeMarca from './components/RodapeMarca.vue'
import { ROTA_INICIAL } from './perfis'

const route = useRoute()
const router = useRouter()
const auth = useAuth()

const plataforma = computed(() => route.query.plataforma === '1')
const loja = ref(ler('rgc_loja') ?? '')
const email = ref('')
const senha = ref('')
const erro = ref('')
const enviando = ref(false)
const cadastroAberto = ref(false)

onMounted(async () => {
  if (plataforma.value) return
  try {
    cadastroAberto.value = (await api<{ aberto: boolean }>('/cadastro')).aberto
  } catch {
    // Sem a informação, só não mostra o link de cadastro.
  }
})

/** Volta para a página pedida se o perfil puder abri-la; senão, vai para a área do perfil. */
function destinoPermitido(): string {
  const perfil = auth.usuario!.perfil
  const pedido = route.query.redirect
  if (typeof pedido === 'string' && pedido.startsWith('/') && !pedido.startsWith('//')) {
    const alvo = router.resolve(pedido)
    const perfis = alvo.matched.find((r) => r.meta.perfis)?.meta.perfis
    if (alvo.name !== 'nao-encontrado' && (!perfis || perfis.includes(perfil))) return alvo.fullPath
  }
  return ROTA_INICIAL[perfil]
}

async function enviar() {
  erro.value = ''
  enviando.value = true
  try {
    const slug = plataforma.value ? null : loja.value.trim().toLowerCase()
    await auth.entrar(slug, email.value.trim(), senha.value)
    if (slug) gravar('rgc_loja', slug)
    await router.replace(destinoPermitido())
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível entrar.'
  } finally {
    enviando.value = false
  }
}
</script>

<template>
  <main class="entrar">
    <img :src="BRAND.logo" alt="" width="64" height="64" />
    <h1>{{ BRAND.produto }}</h1>
    <form @submit.prevent="enviar" novalidate>
      <label v-if="!plataforma">
        Loja
        <input
          v-model="loja"
          name="loja"
          autocomplete="organization"
          autocapitalize="none"
          placeholder="ex.: pao-quente"
          required
        />
      </label>
      <label>
        E-mail
        <input v-model="email" name="email" type="email" autocomplete="username" required />
      </label>
      <label>
        Senha
        <input
          v-model="senha"
          name="senha"
          type="password"
          autocomplete="current-password"
          required
        />
      </label>
      <p v-if="erro" class="erro" role="alert">{{ erro }}</p>
      <button type="submit" class="primario" :disabled="enviando">
        {{ enviando ? 'Entrando…' : 'Entrar' }}
      </button>
      <RouterLink
        class="esqueci"
        :to="{ name: 'esqueci-senha', query: plataforma ? { plataforma: '1' } : {} }"
        >Esqueci minha senha</RouterLink
      >
    </form>
    <p v-if="cadastroAberto" class="cadastro">
      Ainda não usa o {{ BRAND.produto }}?
      <RouterLink :to="{ name: 'cadastro' }">Cadastre sua loja</RouterLink>
    </p>
  </main>
  <RodapeMarca />
</template>

<style scoped>
.entrar {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 0.5rem;
  padding: 2rem 1rem;
}
form {
  display: grid;
  gap: 0.75rem;
  width: min(360px, 100%);
}
label {
  display: grid;
  gap: 0.25rem;
  font-weight: 500;
}
.cadastro {
  margin: 0.5rem 0 0;
}
.esqueci {
  justify-self: center;
  padding: 0.5rem;
}
.erro {
  margin: 0;
  color: #b91c1c;
}
</style>
