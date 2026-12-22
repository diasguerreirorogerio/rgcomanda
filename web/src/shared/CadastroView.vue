<script setup lang="ts">
/** Cadastro público de loja (quando a plataforma deixa aberto). */
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { gerarSlug } from '@/plataforma/slug'
import { api, ErroApi } from './api'
import { gravar } from './armazenamento'
import { useAuth, type TokenSaida } from './auth'
import { BRAND } from './brand'
import RodapeMarca from './components/RodapeMarca.vue'

const router = useRouter()
const auth = useAuth()

const aberto = ref<boolean | null>(null)
const f = reactive({
  loja_nome: '',
  slug: '',
  telefone: '',
  dono_nome: '',
  email: '',
  senha: '',
  confirmar: '',
  aceite: false,
})
const slugEditado = ref(false)
const erro = ref('')
const enviando = ref(false)

function aoDigitarNome(): void {
  if (!slugEditado.value) f.slug = gerarSlug(f.loja_nome)
}

function mensagem(e: unknown): string {
  if (e instanceof ErroApi) {
    const campos = (e.detalhes?.campos ?? []) as { campo: string; mensagem: string }[]
    const nomes: Record<string, string> = {
      loja_nome: 'Nome da loja',
      slug: 'Endereço',
      dono_nome: 'Seu nome',
      email: 'E-mail',
      senha: 'Senha',
    }
    if (campos.length)
      return campos
        .map((c) => {
          const campo = c.campo.split('.').pop() ?? ''
          return `${nomes[campo] ?? campo}: ${c.mensagem}`
        })
        .join('; ')
    return e.message
  }
  return 'Não foi possível concluir o cadastro. Tente de novo.'
}

async function enviar(): Promise<void> {
  erro.value = ''
  if (f.senha.length < 8) return void (erro.value = 'A senha precisa ter pelo menos 8 caracteres.')
  if (f.senha !== f.confirmar) return void (erro.value = 'As duas senhas não são iguais.')
  if (!f.aceite) return void (erro.value = 'Para continuar, aceite os termos de uso.')
  enviando.value = true
  try {
    const t = await api<TokenSaida>('/cadastro', {
      method: 'POST',
      json: {
        loja_nome: f.loja_nome.trim(),
        slug: f.slug.trim().toLowerCase(),
        telefone: f.telefone.trim() || null,
        dono_nome: f.dono_nome.trim(),
        email: f.email.trim(),
        senha: f.senha,
        aceite_termos: true,
      },
    })
    auth.aplicarToken(t)
    gravar('rgc_loja', f.slug.trim().toLowerCase())
    await router.replace({ name: 'admin' })
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    enviando.value = false
  }
}

onMounted(async () => {
  try {
    aberto.value = (await api<{ aberto: boolean }>('/cadastro')).aberto
  } catch {
    aberto.value = false
  }
})
</script>

<template>
  <div class="area-interna tela-acesso">
  <main class="cadastro">
    <img :src="BRAND.logo" alt="" width="64" height="64" />
    <h1>Cadastre sua loja</h1>

    <p v-if="aberto === false" class="dica" role="status">
      O cadastro de novas lojas não está aberto agora. Fale com a equipe {{ BRAND.empresa }}.
    </p>

    <form v-else-if="aberto" novalidate @submit.prevent="enviar">
      <p class="dica">
        Grátis para começar. A loja já vem com 10 mesas, balcão e um cardápio de exemplo para você
        ajustar.
      </p>
      <label>
        Nome da loja
        <input v-model="f.loja_nome" name="loja_nome" required @input="aoDigitarNome" />
      </label>
      <label>
        Endereço da loja (usado no login)
        <input
          v-model="f.slug"
          name="slug"
          autocapitalize="none"
          required
          @input="slugEditado = true"
        />
        <small>Só letras minúsculas, números e hífen. Ex.: padaria-do-ze</small>
      </label>
      <label>
        Telefone (opcional)
        <input v-model="f.telefone" name="telefone" type="tel" autocomplete="tel" />
      </label>
      <label>
        Seu nome
        <input v-model="f.dono_nome" name="dono_nome" autocomplete="name" required />
      </label>
      <label>
        E-mail
        <input v-model="f.email" name="email" type="email" autocomplete="username" required />
      </label>
      <label>
        Senha (mínimo 8 caracteres)
        <input
          v-model="f.senha"
          name="senha"
          type="password"
          autocomplete="new-password"
          required
        />
      </label>
      <label>
        Repita a senha
        <input
          v-model="f.confirmar"
          name="confirmar"
          type="password"
          autocomplete="new-password"
          required
        />
      </label>
      <label class="aceite">
        <input v-model="f.aceite" type="checkbox" name="aceite" />
        <span>
          Li e aceito os
          <RouterLink :to="{ name: 'termos' }" target="_blank">termos de uso</RouterLink> e a
          <RouterLink :to="{ name: 'privacidade' }" target="_blank"
            >política de privacidade</RouterLink
          >.
        </span>
      </label>
      <p v-if="erro" class="erro" role="alert">{{ erro }}</p>
      <button type="submit" class="primario" :disabled="enviando">
        {{ enviando ? 'Criando a loja…' : 'Criar minha loja' }}
      </button>
    </form>

    <RouterLink :to="{ name: 'entrar' }" class="voltar">Já tenho conta: entrar</RouterLink>
  </main>
  <RodapeMarca />
  </div>
</template>

<style scoped>
.cadastro {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.5rem;
  padding: 2rem 1rem;
}
form {
  display: grid;
  gap: 0.75rem;
  width: min(400px, 100%);
}
label {
  display: grid;
  gap: 0.25rem;
  font-weight: 500;
}
label small {
  font-weight: 400;
  color: var(--cor-texto-suave);
}
.aceite {
  grid-template-columns: auto 1fr;
  align-items: start;
  gap: 0.5rem;
  font-weight: 400;
}
.aceite input {
  min-height: auto;
  width: 22px;
  height: 22px;
}
.dica {
  margin: 0;
  color: var(--cor-texto-suave);
  max-width: 400px;
}
.voltar {
  padding: 0.5rem;
}
.erro {
  margin: 0;
  color: var(--cor-erro);
}
</style>
