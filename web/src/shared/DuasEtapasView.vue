<script setup lang="ts">
/**
 * Login em duas etapas (dono, gerente e plataforma): liga com o app
 * autenticador, mostra os códigos de recuperação e desliga com senha + código.
 */
import { onMounted, ref } from 'vue'
import { api, ErroApi } from './api'
import AreaInterna from './components/AreaInterna.vue'

interface Situacao {
  ativo: boolean
  permitido: boolean
  codigos_recuperacao_restantes: number
}

const situacao = ref<Situacao | null>(null)
const novo = ref<{ segredo: string; qr: string } | null>(null)
const codigo = ref('')
const senha = ref('')
const recuperacao = ref<string[]>([])
const erro = ref<string | null>(null)
const ok = ref<string | null>(null)
const enviando = ref(false)

function falha(e: unknown): void {
  erro.value = e instanceof ErroApi ? e.message : 'Não foi possível concluir.'
}

async function executar(fn: () => Promise<void>): Promise<void> {
  erro.value = null
  ok.value = null
  enviando.value = true
  try {
    await fn()
  } catch (e) {
    falha(e)
  } finally {
    enviando.value = false
  }
}

async function carregar(): Promise<void> {
  try {
    situacao.value = await api<Situacao>('/auth/2fa')
  } catch (e) {
    falha(e)
  }
}

const iniciar = () =>
  executar(async () => {
    recuperacao.value = []
    novo.value = await api<{ segredo: string; qr: string }>('/auth/2fa/iniciar', { method: 'POST' })
    codigo.value = ''
  })

const ativar = () =>
  executar(async () => {
    const r = await api<Situacao & { codigos_recuperacao: string[] }>('/auth/2fa/ativar', {
      method: 'POST',
      json: { codigo: codigo.value.replace(/\s/g, '') },
    })
    situacao.value = r
    recuperacao.value = r.codigos_recuperacao
    novo.value = null
    codigo.value = ''
    ok.value = 'Pronto: a partir de agora o login pede o código do app.'
  })

const desativar = () =>
  executar(async () => {
    situacao.value = await api<Situacao>('/auth/2fa/desativar', {
      method: 'POST',
      json: { senha: senha.value, codigo: codigo.value.replace(/\s/g, '') },
    })
    senha.value = ''
    codigo.value = ''
    recuperacao.value = []
    ok.value = 'A verificação em duas etapas foi desligada.'
  })

const gerarCodigos = () =>
  executar(async () => {
    const r = await api<Situacao & { codigos_recuperacao: string[] }>('/auth/2fa/recuperacao', {
      method: 'POST',
      json: { codigo: codigo.value.replace(/\s/g, '') },
    })
    situacao.value = r
    recuperacao.value = r.codigos_recuperacao
    codigo.value = ''
    ok.value = 'Códigos novos gerados. Os antigos deixaram de valer.'
  })

onMounted(carregar)
</script>

<template>
  <AreaInterna titulo="Login em duas etapas" cartao>
    <section class="duas-etapas">
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
      <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
      <template v-if="situacao">
        <p v-if="!situacao.permitido">A verificação em duas etapas é para dono, gerente e plataforma.</p>

        <template v-else-if="!situacao.ativo">
          <p>
            Além da senha, o login passa a pedir um código de 6 dígitos de um app autenticador no seu
            celular (Google Authenticator, Microsoft Authenticator, 1Password e outros).
          </p>
          <button v-if="!novo" type="button" class="primario" :disabled="enviando" @click="iniciar">
            Ligar duas etapas
          </button>
          <form v-else @submit.prevent="ativar">
            <p>1. No app autenticador, leia este QR Code:</p>
            <img :src="novo.qr" alt="QR Code para o app autenticador" width="220" height="220" />
            <p class="dica">Sem câmera? Digite a chave: <code>{{ novo.segredo }}</code></p>
            <label>
              2. Digite o código que o app mostra
              <input v-model="codigo" inputmode="numeric" autocomplete="one-time-code" required />
            </label>
            <button type="submit" class="primario" :disabled="enviando || codigo.trim().length < 6">
              Confirmar e ligar
            </button>
          </form>
        </template>

        <template v-else>
          <p>✓ Ligada. Restam {{ situacao.codigos_recuperacao_restantes }} códigos de recuperação.</p>
          <label>
            Código do app (ou de recuperação)
            <input v-model="codigo" inputmode="numeric" autocomplete="one-time-code" />
          </label>
          <div class="botoes">
            <button type="button" :disabled="enviando || codigo.trim().length < 6" @click="gerarCodigos">
              Gerar novos códigos de recuperação
            </button>
          </div>
          <label>
            Senha atual (para desligar)
            <input v-model="senha" type="password" autocomplete="current-password" />
          </label>
          <div class="botoes">
            <button
              type="button"
              :disabled="enviando || !senha || codigo.trim().length < 6"
              @click="desativar"
            >
              Desligar duas etapas
            </button>
          </div>
        </template>

        <div v-if="recuperacao.length" class="recuperacao" role="region" aria-label="Códigos de recuperação">
          <p>
            <strong>Guarde estes códigos</strong> num lugar seguro. Cada um serve uma vez, se você perder o
            celular. Eles não aparecem de novo.
          </p>
          <ul>
            <li v-for="c in recuperacao" :key="c"><code>{{ c }}</code></li>
          </ul>
        </div>
      </template>
    </section>
  </AreaInterna>
</template>

<style scoped>
.duas-etapas {
  display: grid;
  gap: 0.75rem;
  max-width: 32rem;
}
form,
label {
  display: grid;
  gap: 0.5rem;
}
input {
  min-height: var(--toque-min);
  padding: 0 0.5rem;
}
button {
  min-height: var(--toque-min);
}
.botoes {
  display: flex;
  gap: 0.5rem;
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
.ok {
  color: var(--cor-sucesso);
}
.dica {
  font-size: 0.875rem;
  color: var(--cor-texto-suave);
}
.recuperacao ul {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.25rem;
  list-style: none;
  padding: 0;
}
</style>
