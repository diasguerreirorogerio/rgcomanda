<script setup lang="ts">
/** Meu vale-presente (`/vale/<token>`): Pix para pagar e, depois, o código do vale. */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { formatarReais } from '@/shared/formato'
import '@/shared/publico.css'

interface MeuVale {
  status: 'pendente' | 'ativo' | 'cancelado' | 'expirado'
  valor: string
  saldo: string
  codigo: string | null
  validade: string
  presenteado_nome: string | null
  mensagem: string | null
  simulavel: boolean
  pix?: { modo: 'estatico' | 'psp'; copia_cola: string; qr_base64: string }
  loja: { nome: string }
}

const props = defineProps<{ token: string }>()
const vale = ref<MeuVale | null>(null)
const erro = ref('')
const copiado = ref(false)
let timer: ReturnType<typeof setInterval> | null = null

async function carregar(): Promise<void> {
  try {
    vale.value = await api<MeuVale>(`/publico/vales/${props.token}`)
    if (vale.value.status !== 'pendente' && timer) {
      clearInterval(timer)
      timer = null
    }
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Sem conexão. Tentando de novo…'
  }
}

async function copiar(): Promise<void> {
  if (!vale.value?.pix) return
  await navigator.clipboard?.writeText(vale.value.pix.copia_cola)
  copiado.value = true
}

async function simular(): Promise<void> {
  vale.value = await api<MeuVale>(`/publico/vales/${props.token}/simular`, { method: 'POST' })
}

function dataBr(iso: string): string {
  const [a, m, d] = iso.split('-')
  return `${d}/${m}/${a}`
}

onMounted(() => {
  void carregar()
  timer = setInterval(carregar, 5_000)
})
onBeforeUnmount(() => timer && clearInterval(timer))
</script>

<template>
  <main class="pagina-publica">
    <p v-if="erro && !vale" class="aviso">{{ erro }}</p>
    <template v-if="vale">
      <header>
        <h1>Vale-presente</h1>
        <p>{{ vale.loja.nome }} · {{ formatarReais(vale.valor) }}</p>
      </header>
      <div v-if="vale.status === 'pendente' && vale.pix" class="cartao">
        <p>Pague o Pix para liberar o vale.</p>
        <img :src="`data:image/png;base64,${vale.pix.qr_base64}`" alt="QR Code do Pix" width="220" height="220" />
        <button type="button" @click="copiar">{{ copiado ? 'Copiado!' : 'Copiar Pix copia e cola' }}</button>
        <p class="dica">
          {{ vale.pix.modo === 'estatico' ? 'A loja confirma o pagamento e o vale aparece aqui.' : 'Esta página atualiza sozinha quando o Pix for confirmado.' }}
        </p>
        <button v-if="vale.simulavel" type="button" class="link" @click="simular">Simular pagamento (teste)</button>
      </div>
      <div v-else-if="vale.status === 'ativo'" class="cartao" role="status">
        <p v-if="vale.presenteado_nome">Para {{ vale.presenteado_nome }}</p>
        <p v-if="vale.mensagem"><em>“{{ vale.mensagem }}”</em></p>
        <p>Código do vale</p>
        <p class="destaque">{{ vale.codigo }}</p>
        <p>Saldo {{ formatarReais(vale.saldo) }} · vale até {{ dataBr(vale.validade) }}</p>
        <p class="dica">Mostre este código no caixa. Quem tem o código usa o vale: guarde com cuidado.</p>
      </div>
      <p v-else class="aviso">
        {{ vale.status === 'expirado' ? 'Este vale venceu.' : 'Este vale foi cancelado.' }}
      </p>
    </template>
  </main>
</template>
