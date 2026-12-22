<script setup lang="ts">
/** Tela do entregador (`/entregador/<token>`): endereço, "Saí" e "Entreguei", e o
 * envio da posição do celular enquanto a entrega anda (o navegador pede permissão). */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { formatarReais } from '@/shared/formato'
import '@/shared/publico.css'

interface Entrega {
  status: 'atribuida' | 'saiu' | 'entregue' | 'cancelada'
  numero: number | null
  loja: string
  cliente: string | null
  telefone: string | null
  endereco: string | null
  complemento: string | null
  bairro: string | null
  referencia: string | null
  receber: string
  pagar_com?: 'dinheiro' | 'cartao' | 'pix' | null
  troco_para?: string | null
  troco?: string | null
}

const FORMA = { dinheiro: 'dinheiro', cartao: 'cartão', pix: 'Pix' }
const ENVIO_MIN_MS = 15_000
const props = defineProps<{ token: string }>()
const e = ref<Entrega | null>(null)
const erro = ref('')
const gps = ref<'parado' | 'enviando' | 'negado'>('parado')
let vigia: number | null = null
let ultimoEnvio = 0

async function carregar(): Promise<void> {
  try {
    e.value = await api<Entrega>(`/publico/entregador/${props.token}`)
    if (e.value.status === 'saiu') ligarGps()
  } catch (x) {
    erro.value = x instanceof ErroApi ? x.message : 'Sem conexão.'
  }
}

function ligarGps(): void {
  if (vigia !== null || !navigator.geolocation) return
  vigia = navigator.geolocation.watchPosition(
    async (pos) => {
      if (Date.now() - ultimoEnvio < ENVIO_MIN_MS) return
      ultimoEnvio = Date.now()
      gps.value = 'enviando'
      try {
        await api(`/publico/entregador/${props.token}/posicao`, {
          method: 'POST',
          json: {
            lat: pos.coords.latitude.toFixed(6),
            lng: pos.coords.longitude.toFixed(6),
            precisao_m: Math.round(pos.coords.accuracy),
          },
        })
      } catch {
        /* sem sinal: tenta de novo na próxima posição */
      }
    },
    () => (gps.value = 'negado'),
    { enableHighAccuracy: true, maximumAge: 10_000 },
  )
}

function desligarGps(): void {
  if (vigia !== null) navigator.geolocation.clearWatch(vigia)
  vigia = null
}

async function mudar(acao: 'saiu' | 'entregue'): Promise<void> {
  erro.value = ''
  try {
    e.value = await api<Entrega>(`/publico/entregador/${props.token}/${acao}`, { method: 'POST' })
    if (acao === 'saiu') ligarGps()
    else desligarGps()
  } catch (x) {
    erro.value = x instanceof ErroApi ? x.message : 'Não foi possível atualizar.'
  }
}

onMounted(carregar)
onBeforeUnmount(desligarGps)
</script>

<template>
  <main class="pagina-publica">
    <p v-if="erro && !e" class="aviso">{{ erro }}</p>
    <template v-if="e">
      <header>
        <h1>Entrega {{ e.numero ? String(e.numero).padStart(3, '0') : '' }}</h1>
        <p>{{ e.loja }}</p>
      </header>
      <div class="cartao" style="text-align: left">
        <p><strong>{{ e.cliente }}</strong></p>
        <p v-if="e.telefone"><a :href="`tel:${e.telefone}`">{{ e.telefone }}</a></p>
        <p>{{ e.endereco }}<span v-if="e.complemento">, {{ e.complemento }}</span></p>
        <p>{{ e.bairro }}</p>
        <p v-if="e.referencia">Ref.: {{ e.referencia }}</p>
        <p v-if="Number(e.receber) > 0"><strong>Receber: {{ formatarReais(e.receber) }}</strong><template v-if="e.pagar_com"> em {{ FORMA[e.pagar_com] }}</template></p>
        <p v-if="e.troco">Leve {{ formatarReais(e.troco) }} de troco (vai pagar com {{ formatarReais(e.troco_para!) }}).</p>
      </div>
      <button v-if="e.status === 'atribuida'" type="button" class="primario" @click="mudar('saiu')">
        Saí para entregar
      </button>
      <button v-if="e.status === 'saiu'" type="button" class="primario" @click="mudar('entregue')">Entreguei</button>
      <p v-if="e.status === 'saiu'" class="dica" role="status">
        {{ gps === 'negado' ? 'Sem permissão de localização: o cliente não vê o mapa.' : 'Enviando sua posição ao cliente enquanto a entrega anda.' }}
      </p>
      <p v-if="e.status === 'entregue'" class="aviso">Entrega concluída. Obrigado!</p>
      <p v-if="e.status === 'cancelada'" class="aviso">Esta entrega foi cancelada.</p>
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    </template>
  </main>
</template>
