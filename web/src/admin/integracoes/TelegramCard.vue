<script setup lang="ts">
/** Consulta pelo Telegram: o dono pergunta vendas, caixa e estoque (só leitura). */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { mensagem } from './util'

interface ConfigTelegram {
  provedor: 'desligado' | 'fake' | 'api'
  autorizados: number[]
  avisar_validade: boolean
  token_definido: boolean
}

const cfg = ref<ConfigTelegram | null>(null)
const token = ref('')
const ids = ref('')
const erro = ref('')
const ok = ref('')
const teste = ref({ chat_id: '', texto: '/vendas' })
const resposta = ref('')

onMounted(async () => {
  try {
    cfg.value = await api<ConfigTelegram>('/admin/telegram')
    ids.value = cfg.value.autorizados.join(', ')
  } catch (e) {
    erro.value = mensagem(e)
  }
})

async function salvar(): Promise<void> {
  if (!cfg.value) return
  erro.value = ''
  ok.value = ''
  const autorizados = ids.value
    .split(/[\s,;]+/)
    .map((x) => x.trim())
    .filter(Boolean)
    .map(Number)
  if (autorizados.some((n) => !Number.isInteger(n))) {
    erro.value = 'Os ids são números (o bot mostra com /id).'
    return
  }
  try {
    cfg.value = await api<ConfigTelegram>('/admin/telegram', {
      method: 'PUT',
      json: {
        provedor: cfg.value.provedor,
        token: token.value,
        autorizados,
        avisar_validade: cfg.value.avisar_validade,
      },
    })
    token.value = ''
    ok.value = 'Telegram salvo.'
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function testar(): Promise<void> {
  const r = await api<{ ok: boolean; mensagem: string }>('/admin/telegram/testar', { method: 'POST' })
  if (r.ok) ok.value = r.mensagem
  else erro.value = r.mensagem
}

async function simular(): Promise<void> {
  try {
    const r = await api<{ resposta: string | null }>('/admin/telegram/simular', {
      method: 'POST',
      json: { chat_id: Number(teste.value.chat_id), texto: teste.value.texto },
    })
    resposta.value = r.resposta ?? '(sem resposta)'
  } catch (e) {
    erro.value = mensagem(e)
  }
}
</script>

<template>
  <section class="cartao" aria-labelledby="t-telegram">
    <h3 id="t-telegram">Consulta pelo Telegram</h3>
    <p class="dica">
      Crie um bot no @BotFather, cole o token aqui e mande /id para o bot. Autorize o número que ele
      responder. Comandos: /vendas, /caixa, /estoque. O bot só consulta, não muda nada.
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
    <form v-if="cfg" class="campos" @submit.prevent="salvar">
      <label>
        Integração
        <select v-model="cfg.provedor">
          <option value="desligado">Desligada</option>
          <option value="fake">Teste (Telegram de mentira)</option>
          <option value="api">Bot do Telegram</option>
        </select>
      </label>
      <label v-if="cfg.provedor === 'api'">
        Token do bot
        <input v-model="token" type="password" autocomplete="new-password" :placeholder="cfg.token_definido ? 'já definido (deixe vazio para manter)' : '123456:ABC…'" />
      </label>
      <label>Ids autorizados (separados por vírgula) <input v-model="ids" inputmode="numeric" /></label>
      <label class="linha"><input v-model="cfg.avisar_validade" type="checkbox" /> Avisar todo dia os lotes perto de vencer</label>
      <button type="submit" class="primario">Salvar</button>
    </form>
    <p v-if="cfg && cfg.provedor !== 'desligado'"><button type="button" @click="testar">Testar o bot</button></p>
    <form v-if="cfg?.provedor === 'fake'" class="campos" @submit.prevent="simular">
      <label>Simular mensagem do chat <input v-model="teste.chat_id" inputmode="numeric" placeholder="id do chat" /></label>
      <label>Texto <input v-model="teste.texto" /></label>
      <button type="submit">Mandar</button>
      <pre v-if="resposta">{{ resposta }}</pre>
    </form>
  </section>
</template>
