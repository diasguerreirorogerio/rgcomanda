<script setup lang="ts">
/** Meu lugar na lista de espera (`/fila/<token>`): posição ao vivo e desistir. */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import '@/shared/publico.css'

interface MeuLugar {
  nome: string
  pessoas: number
  status: 'aguardando' | 'chamado' | 'sentou' | 'desistiu' | 'nao_veio'
  posicao: number | null
  espera_estimada_min: number | null
  mesa: string | null
  loja: { nome: string }
}

const props = defineProps<{ token: string }>()
const lugar = ref<MeuLugar | null>(null)
const erro = ref('')
let timer: ReturnType<typeof setInterval> | null = null

async function carregar(): Promise<void> {
  try {
    lugar.value = await api<MeuLugar>(`/publico/fila/${props.token}`)
    if (lugar.value.status !== 'aguardando' && lugar.value.status !== 'chamado' && timer) {
      clearInterval(timer)
      timer = null
    }
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Sem conexão. Tentando de novo…'
  }
}

async function desistir(): Promise<void> {
  if (!window.confirm('Sair da fila?')) return
  try {
    lugar.value = await api<MeuLugar>(`/publico/fila/${props.token}/desistir`, { method: 'POST' })
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível sair da fila.'
  }
}

onMounted(() => {
  void carregar()
  timer = setInterval(carregar, 15_000)
})
onBeforeUnmount(() => timer && clearInterval(timer))
</script>

<template>
  <main class="pagina-publica">
    <p v-if="erro && !lugar" class="aviso">{{ erro }}</p>
    <template v-if="lugar">
      <header>
        <h1>{{ lugar.loja.nome }}</h1>
        <p>{{ lugar.nome }} · {{ lugar.pessoas }} pessoa(s)</p>
      </header>
      <div class="cartao" role="status" aria-live="polite">
        <template v-if="lugar.status === 'aguardando'">
          <p>Sua posição na fila</p>
          <p class="destaque">{{ lugar.posicao }}º</p>
          <p class="dica">Cerca de {{ lugar.espera_estimada_min }} min. Avisamos pelo WhatsApp.</p>
        </template>
        <template v-else-if="lugar.status === 'chamado'">
          <p class="destaque">Sua mesa está pronta!</p>
          <p v-if="lugar.mesa">Vá para a <strong>{{ lugar.mesa }}</strong>.</p>
          <p v-else>Procure a equipe na porta.</p>
        </template>
        <p v-else-if="lugar.status === 'sentou'">Bom apetite!</p>
        <p v-else>Você saiu da fila.</p>
      </div>
      <button v-if="lugar.status === 'aguardando' || lugar.status === 'chamado'" type="button" class="link" @click="desistir">
        Sair da fila
      </button>
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    </template>
  </main>
</template>
