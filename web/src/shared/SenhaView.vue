<script setup lang="ts">
/**
 * Três telas de senha:
 * - esqueci: pede o link por e-mail;
 * - redefinir: abre pelo link do e-mail e grava a senha nova;
 * - trocar: o usuário logado troca a própria senha.
 */
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api, ErroApi } from './api'
import { ler } from './armazenamento'
import AparelhosCard from './AparelhosCard.vue'
import { useAuth } from './auth'
import { BRAND } from './brand'
import RodapeMarca from './components/RodapeMarca.vue'
import { ROTA_INICIAL } from './perfis'

const props = defineProps<{ modo: 'esqueci' | 'redefinir' | 'trocar' }>()

const route = useRoute()
const auth = useAuth()

const plataforma = computed(() => route.query.plataforma === '1')
const token = computed(() => (typeof route.query.token === 'string' ? route.query.token : ''))
const loja = ref(ler('rgc_loja') ?? '')
const email = ref('')
const atual = ref('')
const nova = ref('')
const confirmar = ref('')
const erro = ref('')
const feito = ref(false)
const enviando = ref(false)

const titulo = computed(
  () =>
    ({
      esqueci: 'Esqueci minha senha',
      redefinir: 'Criar nova senha',
      trocar: 'Minha senha',
    })[props.modo],
)
const voltar = computed(() =>
  props.modo === 'trocar' && auth.usuario
    ? ROTA_INICIAL[auth.usuario.perfil]
    : { name: 'entrar', query: plataforma.value ? { plataforma: '1' } : {} },
)

function validarNova(): boolean {
  if (nova.value.length < 8) {
    erro.value = 'A nova senha precisa ter pelo menos 8 caracteres.'
    return false
  }
  if (nova.value !== confirmar.value) {
    erro.value = 'As duas senhas não são iguais.'
    return false
  }
  return true
}

async function enviar() {
  erro.value = ''
  if (props.modo !== 'esqueci' && !validarNova()) return
  enviando.value = true
  try {
    if (props.modo === 'esqueci') {
      await api('/auth/esqueci', {
        method: 'POST',
        json: {
          loja: plataforma.value ? null : loja.value.trim().toLowerCase(),
          email: email.value.trim(),
        },
      })
    } else if (props.modo === 'redefinir') {
      await api('/auth/redefinir', {
        method: 'POST',
        json: { token: token.value, nova_senha: nova.value },
      })
    } else {
      await auth.trocarSenha(atual.value, nova.value)
    }
    feito.value = true
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível concluir. Tente de novo.'
  } finally {
    enviando.value = false
  }
}
</script>

<template>
  <div class="area-interna tela-acesso">
  <main class="senha">
    <img :src="BRAND.logo" alt="" width="64" height="64" />
    <h1>{{ titulo }}</h1>

    <div v-if="feito" class="ok" role="status">
      <template v-if="modo === 'esqueci'">
        <p>
          Se existir uma conta com esse e-mail, enviamos um link para criar uma senha nova. Ele vale
          por 30 minutos.
        </p>
        <p class="dica">
          Não chegou? Veja a caixa de spam ou peça ao dono da loja para gerar uma senha nova para
          você.
        </p>
      </template>
      <p v-else-if="modo === 'redefinir'">Senha alterada. Já pode entrar com a nova senha.</p>
      <p v-else>
        Senha alterada. Os outros aparelhos conectados com a senha antiga foram desconectados.
      </p>
      <RouterLink :to="voltar" class="botao">
        {{ modo === 'trocar' ? 'Voltar' : 'Ir para o login' }}
      </RouterLink>
    </div>

    <p v-else-if="modo === 'redefinir' && !token" class="erro" role="alert">
      Link incompleto. Abra o link do e-mail de novo ou peça outro em
      <RouterLink :to="{ name: 'esqueci-senha' }">Esqueci minha senha</RouterLink>.
    </p>

    <form v-else novalidate @submit.prevent="enviar">
      <template v-if="modo === 'esqueci'">
        <p class="dica">Informe a loja e o e-mail de acesso. Vamos enviar um link por e-mail.</p>
        <label v-if="!plataforma">
          Loja
          <input v-model="loja" name="loja" autocapitalize="none" placeholder="ex.: pao-quente" />
        </label>
        <label>
          E-mail
          <input v-model="email" name="email" type="email" autocomplete="username" required />
        </label>
      </template>
      <template v-else>
        <label v-if="modo === 'trocar'">
          Senha atual
          <input
            v-model="atual"
            name="atual"
            type="password"
            autocomplete="current-password"
            required
          />
        </label>
        <label>
          Nova senha (mínimo 8 caracteres)
          <input v-model="nova" name="nova" type="password" autocomplete="new-password" required />
        </label>
        <label>
          Repita a nova senha
          <input
            v-model="confirmar"
            name="confirmar"
            type="password"
            autocomplete="new-password"
            required
          />
        </label>
      </template>
      <p v-if="erro" class="erro" role="alert">{{ erro }}</p>
      <button type="submit" class="primario" :disabled="enviando">
        {{ enviando ? 'Enviando…' : modo === 'esqueci' ? 'Enviar link' : 'Salvar nova senha' }}
      </button>
      <RouterLink :to="voltar" class="voltar">Voltar</RouterLink>
    </form>
    <AparelhosCard v-if="modo === 'trocar'" />
  </main>
  <RodapeMarca />
  </div>
</template>

<style scoped>
.senha {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 0.5rem;
  padding: 2rem 1rem;
}
form,
.ok {
  display: grid;
  gap: 0.75rem;
  width: min(360px, 100%);
}
label {
  display: grid;
  gap: 0.25rem;
  font-weight: 500;
}
.dica {
  margin: 0;
  color: var(--cor-texto-suave);
}
.voltar {
  justify-self: center;
  padding: 0.5rem;
}
.botao {
  display: grid;
  place-items: center;
  min-height: var(--toque-min);
  border-radius: var(--raio);
  text-decoration: none;
  background: var(--cor-primaria);
  color: var(--cor-sobre-primaria, #fff);
  font-weight: 600;
}
.erro {
  margin: 0;
  color: var(--cor-erro);
  max-width: 360px;
}
</style>
