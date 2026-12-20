<script setup lang="ts">
/** Lista de espera pelo QR da porta (`/f/<slug>`), sem login. */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, ErroApi } from '@/shared/api'
import '@/shared/publico.css'

interface FilaPublica {
  ativo: boolean
  nome: string
  logo_url: string | null
  max_pessoas: number
  aguardando: number
  espera_estimada_min: number
  cheia: boolean
}

const props = defineProps<{ slug: string }>()
const router = useRouter()
const cfg = ref<FilaPublica | null>(null)
const nome = ref('')
const telefone = ref('')
const pessoas = ref(2)
const erro = ref('')
const enviando = ref(false)
const indisponivel = ref(false)

const valido = computed(
  () => nome.value.trim().length >= 2 && telefone.value.replace(/\D/g, '').length >= 10 && pessoas.value >= 1,
)

onMounted(async () => {
  try {
    cfg.value = await api<FilaPublica>(`/publico/lojas/${props.slug}/fila`)
  } catch {
    indisponivel.value = true
  }
})

async function entrar(): Promise<void> {
  erro.value = ''
  enviando.value = true
  try {
    const r = await api<{ token: string }>(`/publico/lojas/${props.slug}/fila`, {
      method: 'POST',
      json: { nome: nome.value.trim(), telefone: telefone.value, pessoas: pessoas.value },
    })
    await router.replace({ name: 'minha-fila', params: { token: r.token } })
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível entrar na fila.'
  } finally {
    enviando.value = false
  }
}
</script>

<template>
  <main class="pagina-publica">
    <p v-if="indisponivel" class="aviso">Esta loja não está com lista de espera agora.</p>
    <template v-else-if="cfg">
      <header>
        <img v-if="cfg.logo_url" :src="cfg.logo_url" alt="" width="56" height="56" />
        <h1>Lista de espera</h1>
        <p>{{ cfg.nome }}</p>
        <p class="dica">
          {{ cfg.aguardando ? `${cfg.aguardando} grupo(s) na sua frente, cerca de ${cfg.espera_estimada_min} min.` : 'Ninguém esperando agora.' }}
        </p>
      </header>
      <p v-if="cfg.cheia" class="aviso">A fila está cheia agora. Fale com a equipe na porta.</p>
      <form v-else class="campos" @submit.prevent="entrar">
        <label>Seu nome <input v-model="nome" maxlength="60" autocomplete="name" required /></label>
        <label>
          Celular (WhatsApp)
          <input v-model="telefone" type="tel" maxlength="20" autocomplete="tel" placeholder="(62) 99999-0000" required />
        </label>
        <label>
          Pessoas
          <input v-model.number="pessoas" type="number" min="1" :max="cfg.max_pessoas" required />
        </label>
        <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
        <button type="submit" class="primario" :disabled="!valido || enviando">
          {{ enviando ? 'Entrando…' : 'Entrar na fila' }}
        </button>
        <p class="dica">Avisamos pelo WhatsApp quando a sua mesa estiver pronta.</p>
      </form>
    </template>
  </main>
</template>
