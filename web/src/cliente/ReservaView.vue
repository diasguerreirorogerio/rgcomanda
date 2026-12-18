<script setup lang="ts">
/** Reserva de mesa pelo link da loja (`/r/<slug>`), sem login. */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, ErroApi } from '@/shared/api'

interface ConfigPublica {
  ativo: boolean
  nome: string
  logo_url: string | null
  max_pessoas: number
  dias_max: number
  antecedencia_min: number
  confirmacao: 'manual' | 'automatica'
  fuso?: string
}

const props = defineProps<{ slug: string }>()
const router = useRouter()

const cfg = ref<ConfigPublica | null>(null)
const nome = ref('')
const telefone = ref('')
const pessoas = ref(2)
const quando = ref('')
const observacao = ref('')
const erro = ref('')
const enviando = ref(false)
const indisponivel = ref(false)

/** Data e hora no fuso da loja, no formato do campo datetime-local. */
function localIso(d: Date): string {
  const partes = new Intl.DateTimeFormat('en-CA', {
    timeZone: cfg.value?.fuso || 'America/Sao_Paulo',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(d)
  const v = (t: string) => partes.find((p) => p.type === t)?.value ?? '00'
  return `${v('year')}-${v('month')}-${v('day')}T${v('hour')}:${v('minute')}`
}

const minimo = computed(() =>
  cfg.value ? localIso(new Date(Date.now() + cfg.value.antecedencia_min * 60_000)) : '',
)
const maximo = computed(() =>
  cfg.value ? localIso(new Date(Date.now() + cfg.value.dias_max * 86_400_000)) : '',
)
const valido = computed(
  () =>
    nome.value.trim().length >= 2 &&
    telefone.value.replace(/\D/g, '').length >= 10 &&
    pessoas.value >= 1 &&
    !!quando.value,
)

onMounted(async () => {
  try {
    cfg.value = await api<ConfigPublica>(`/publico/lojas/${props.slug}/reservas`)
  } catch {
    indisponivel.value = true
  }
})

async function reservar(): Promise<void> {
  erro.value = ''
  enviando.value = true
  try {
    const r = await api<{ token: string }>(`/publico/lojas/${props.slug}/reservas`, {
      method: 'POST',
      json: {
        nome: nome.value.trim(),
        telefone: telefone.value,
        pessoas: pessoas.value,
        inicio: `${quando.value}:00`,
        observacao: observacao.value.trim() || null,
      },
    })
    await router.replace({ name: 'minha-reserva', params: { token: r.token } })
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível reservar.'
  } finally {
    enviando.value = false
  }
}
</script>

<template>
  <main class="reserva">
    <p v-if="indisponivel" class="aviso">Esta loja não está recebendo reservas pelo link.</p>
    <template v-else-if="cfg">
      <header>
        <img v-if="cfg.logo_url" :src="cfg.logo_url" alt="" width="56" height="56" />
        <h1>Reservar mesa</h1>
        <p>{{ cfg.nome }}</p>
      </header>
      <form class="campos" @submit.prevent="reservar">
        <label>Seu nome <input v-model="nome" maxlength="60" autocomplete="name" required /></label>
        <label>
          Celular (WhatsApp)
          <input v-model="telefone" type="tel" maxlength="20" autocomplete="tel" placeholder="(62) 99999-0000" required />
        </label>
        <label>
          Pessoas
          <input v-model.number="pessoas" type="number" min="1" :max="cfg.max_pessoas" required />
        </label>
        <label>
          Dia e hora
          <input v-model="quando" type="datetime-local" :min="minimo" :max="maximo" required />
        </label>
        <label>
          Observação
          <textarea v-model="observacao" maxlength="300" rows="2" placeholder="Aniversário, cadeirinha, área externa…" />
        </label>
        <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
        <button type="submit" class="primario" :disabled="!valido || enviando">
          {{ enviando ? 'Enviando…' : 'Reservar' }}
        </button>
        <p class="dica">
          {{
            cfg.confirmacao === 'automatica'
              ? 'A reserva já fica confirmada.'
              : 'A loja confirma a reserva e você acompanha pelo link que vai aparecer.'
          }}
        </p>
      </form>
    </template>
  </main>
</template>

<style scoped>
.reserva {
  max-width: 28rem;
  margin: 0 auto;
  padding: 1.5rem 1rem;
}
header {
  text-align: center;
  margin-bottom: 1rem;
}
.campos {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.campos label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.dica {
  color: var(--cor-texto-suave);
  font-size: 0.875rem;
}
.erro {
  color: var(--cor-erro, #b91c1c);
}
.aviso {
  text-align: center;
  margin-top: 3rem;
}
</style>
