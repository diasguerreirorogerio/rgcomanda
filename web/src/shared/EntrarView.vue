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
const desafio = ref<string | null>(null)
const codigo = ref('')
const slugEnviado = ref<string | null>(null)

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

async function concluir(slug: string | null) {
  if (slug) gravar('rgc_loja', slug)
  await router.replace(destinoPermitido())
}

async function enviar() {
  erro.value = ''
  enviando.value = true
  try {
    const slug = plataforma.value ? null : loja.value.trim().toLowerCase()
    const d = await auth.entrar(slug, email.value.trim(), senha.value)
    if (d) {
      desafio.value = d.desafio
      slugEnviado.value = slug
      codigo.value = ''
      return
    }
    await concluir(slug)
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível entrar.'
  } finally {
    enviando.value = false
  }
}

async function enviarCodigo() {
  if (!desafio.value) return
  erro.value = ''
  enviando.value = true
  try {
    await auth.confirmar2fa(desafio.value, codigo.value.replace(/\s/g, ''))
    await concluir(slugEnviado.value)
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível entrar.'
    if (e instanceof ErroApi && e.status === 401) desafio.value = null
  } finally {
    enviando.value = false
  }
}

function voltar() {
  desafio.value = null
  erro.value = ''
}
</script>

<template>
  <div class="area-interna tela-acesso">
  <main class="entrar">
    <img :src="BRAND.logo" alt="" width="64" height="64" />
    <h1>{{ BRAND.produto }}</h1>
    <form v-if="desafio" @submit.prevent="enviarCodigo" novalidate>
      <p>Digite o código de 6 dígitos do seu app autenticador. Sem o celular, use um código de recuperação.</p>
      <label>
        Código
        <input
          v-model="codigo"
          name="codigo"
          inputmode="numeric"
          autocomplete="one-time-code"
          autocapitalize="none"
          required
        />
      </label>
      <p v-if="erro" class="erro" role="alert">{{ erro }}</p>
      <button type="submit" class="primario" :disabled="enviando || codigo.trim().length < 6">
        {{ enviando ? 'Conferindo…' : 'Confirmar' }}
      </button>
      <button type="button" class="esqueci" @click="voltar">Voltar</button>
    </form>
    <form v-else @submit.prevent="enviar" novalidate>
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
  </div>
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
  color: var(--cor-erro);
}
</style>
