<script setup lang="ts">
/** Acompanhar a entrega (`/acompanhar/<token>`): status e posição do entregador. */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { formatarDataHora } from '@/shared/formato'
import '@/shared/publico.css'

interface Rastreio {
  status: 'atribuida' | 'saiu' | 'entregue' | 'cancelada'
  numero: number | null
  entregador: string | null
  posicao: { lat: number; lng: number; atualizada_em: string } | null
  loja: { nome: string }
}

const STATUS = {
  atribuida: 'Seu pedido está sendo preparado para sair.',
  saiu: 'Seu pedido está a caminho!',
  entregue: 'Pedido entregue. Bom apetite!',
  cancelada: 'A entrega foi cancelada. Fale com a loja.',
}

const props = defineProps<{ token: string }>()
const r = ref<Rastreio | null>(null)
const erro = ref('')
let timer: ReturnType<typeof setInterval> | null = null

const mapa = computed(() => {
  const p = r.value?.posicao
  if (!p) return null
  return `https://www.openstreetmap.org/?mlat=${p.lat}&mlon=${p.lng}#map=16/${p.lat}/${p.lng}`
})

async function carregar(): Promise<void> {
  try {
    r.value = await api<Rastreio>(`/publico/rastreio/${props.token}`)
    if ((r.value.status === 'entregue' || r.value.status === 'cancelada') && timer) {
      clearInterval(timer)
      timer = null
    }
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Sem conexão. Tentando de novo…'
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
    <p v-if="erro && !r" class="aviso">{{ erro }}</p>
    <template v-if="r">
      <header>
        <h1>{{ r.loja.nome }}</h1>
        <p v-if="r.numero">Pedido {{ String(r.numero).padStart(3, '0') }}</p>
      </header>
      <div class="cartao" role="status" aria-live="polite">
        <p class="destaque" style="font-size: 1.4rem">{{ STATUS[r.status] }}</p>
        <p v-if="r.entregador && r.status === 'saiu'">Quem leva: {{ r.entregador }}</p>
        <template v-if="mapa && r.posicao">
          <a :href="mapa" target="_blank" rel="noopener">Ver o entregador no mapa</a>
          <p class="dica">Posição de {{ formatarDataHora(r.posicao.atualizada_em) }}</p>
        </template>
        <p v-else-if="r.status === 'saiu'" class="dica">A posição aparece quando o entregador ligar o envio.</p>
      </div>
    </template>
  </main>
</template>
