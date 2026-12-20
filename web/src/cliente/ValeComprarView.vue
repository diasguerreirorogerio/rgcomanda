<script setup lang="ts">
/** Comprar vale-presente pelo link da loja (`/v/<slug>`), pago por Pix. */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, ErroApi } from '@/shared/api'
import { formatarReais } from '@/shared/formato'
import '@/shared/publico.css'

interface ValesPublico {
  ativo: boolean
  nome: string
  logo_url: string | null
  valores: string[]
  valor_min: string
  valor_max: string
  validade_meses: number
}

const props = defineProps<{ slug: string }>()
const router = useRouter()
const cfg = ref<ValesPublico | null>(null)
const valor = ref('')
const outroValor = ref('')
const comprador = ref('')
const telefone = ref('')
const presenteado = ref('')
const mensagem = ref('')
const erro = ref('')
const enviando = ref(false)
const indisponivel = ref(false)

const valorFinal = computed(() => (valor.value === 'outro' ? outroValor.value.replace(',', '.') : valor.value))
const valido = computed(
  () =>
    Number(valorFinal.value) > 0 &&
    comprador.value.trim().length >= 2 &&
    telefone.value.replace(/\D/g, '').length >= 10,
)

onMounted(async () => {
  try {
    cfg.value = await api<ValesPublico>(`/publico/lojas/${props.slug}/vales`)
    valor.value = cfg.value.valores[0] ?? 'outro'
  } catch {
    indisponivel.value = true
  }
})

async function comprar(): Promise<void> {
  erro.value = ''
  enviando.value = true
  try {
    const r = await api<{ token: string }>(`/publico/lojas/${props.slug}/vales`, {
      method: 'POST',
      json: {
        valor: valorFinal.value,
        comprador_nome: comprador.value.trim(),
        comprador_telefone: telefone.value,
        presenteado_nome: presenteado.value.trim() || null,
        mensagem: mensagem.value.trim() || null,
      },
    })
    await router.replace({ name: 'meu-vale', params: { token: r.token } })
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível criar o vale.'
  } finally {
    enviando.value = false
  }
}
</script>

<template>
  <main class="pagina-publica">
    <p v-if="indisponivel" class="aviso">Esta loja não está vendendo vale-presente pelo link.</p>
    <template v-else-if="cfg">
      <header>
        <img v-if="cfg.logo_url" :src="cfg.logo_url" alt="" width="56" height="56" />
        <h1>Vale-presente</h1>
        <p>{{ cfg.nome }}</p>
      </header>
      <form class="campos" @submit.prevent="comprar">
        <fieldset>
          <legend>Valor</legend>
          <label v-for="v in cfg.valores" :key="v" class="linha">
            <input v-model="valor" type="radio" name="valor" :value="v" /> {{ formatarReais(v) }}
          </label>
          <label class="linha"><input v-model="valor" type="radio" name="valor" value="outro" /> Outro valor</label>
          <input
            v-if="valor === 'outro'"
            v-model="outroValor"
            inputmode="decimal"
            aria-label="Outro valor"
            :placeholder="`De ${formatarReais(cfg.valor_min)} a ${formatarReais(cfg.valor_max)}`"
          />
        </fieldset>
        <label>Seu nome <input v-model="comprador" maxlength="60" autocomplete="name" required /></label>
        <label>
          Seu celular
          <input v-model="telefone" type="tel" maxlength="20" autocomplete="tel" placeholder="(62) 99999-0000" required />
        </label>
        <label>Para quem (opcional) <input v-model="presenteado" maxlength="60" /></label>
        <label>Mensagem (opcional) <textarea v-model="mensagem" maxlength="200" rows="2" /></label>
        <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
        <button type="submit" class="primario" :disabled="!valido || enviando">
          {{ enviando ? 'Gerando Pix…' : 'Pagar com Pix' }}
        </button>
        <p class="dica">Vale por {{ cfg.validade_meses }} meses. O código aparece assim que o Pix for confirmado.</p>
      </form>
    </template>
  </main>
</template>
