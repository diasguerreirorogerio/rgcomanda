<script setup lang="ts">
/** Lista de espera pelo QR da porta: liga, limites e texto do aviso. */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { mensagem } from './util'

interface ConfigFila {
  ativo: boolean
  max_pessoas: number
  max_aguardando: number
  minutos_por_grupo: number
  tolerancia_min: number
  texto_chamada: string
  link?: string
  qr?: string
}

const cfg = ref<ConfigFila | null>(null)
const erro = ref('')
const ok = ref('')

onMounted(async () => {
  try {
    cfg.value = await api<ConfigFila>('/admin/fila/config')
  } catch (e) {
    erro.value = mensagem(e)
  }
})

async function salvar(): Promise<void> {
  if (!cfg.value) return
  erro.value = ''
  try {
    const { link: _l, qr: _q, ...corpo } = cfg.value
    cfg.value = await api<ConfigFila>('/admin/fila/config', { method: 'PUT', json: corpo })
    ok.value = 'Lista de espera salva.'
  } catch (e) {
    erro.value = mensagem(e)
  }
}
</script>

<template>
  <section class="cartao" aria-labelledby="t-fila">
    <h3 id="t-fila">Lista de espera</h3>
    <p class="dica">
      Imprima o QR e cole na porta. O cliente entra na fila pelo celular e recebe um WhatsApp quando a
      equipe chamar (o WhatsApp precisa estar ligado em Integrações).
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
    <form v-if="cfg" class="campos" @submit.prevent="salvar">
      <label class="linha"><input v-model="cfg.ativo" type="checkbox" /> Aceitar fila pelo QR da porta</label>
      <label>Maior grupo pelo QR <input v-model.number="cfg.max_pessoas" type="number" min="1" max="99" /></label>
      <label>Fila cheia com (0 = sem limite) <input v-model.number="cfg.max_aguardando" type="number" min="0" max="500" /></label>
      <label>Minutos por grupo (estimativa) <input v-model.number="cfg.minutos_por_grupo" type="number" min="1" max="120" /></label>
      <label>Espera depois de chamar (min) <input v-model.number="cfg.tolerancia_min" type="number" min="1" max="120" /></label>
      <label>
        Mensagem ao chamar ({nome}, {loja}, {mesa})
        <textarea v-model="cfg.texto_chamada" maxlength="500" rows="2" />
      </label>
      <button type="submit" class="primario">Salvar</button>
    </form>
    <p v-if="cfg?.link">
      Link: <a :href="cfg.link" target="_blank" rel="noopener">{{ cfg.link }}</a>
    </p>
    <img v-if="cfg?.qr" :src="cfg.qr" alt="QR Code da lista de espera" width="180" height="180" />
  </section>
</template>
