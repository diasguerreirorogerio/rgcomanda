<script setup lang="ts">
/** Cartão online no pedido e na conta (Mercado Pago Checkout Pro ou teste). */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { mensagem } from './util'

interface ConfigCartao {
  ativo: boolean
  psp: 'fake' | 'mercadopago'
  credenciais: Record<string, boolean | string | null>
  url_webhook: string
  psps: { id: string; nome: string }[]
  pronto: boolean
}

const cfg = ref<ConfigCartao | null>(null)
const token = ref('')
const segredo = ref('')
const erro = ref('')
const ok = ref('')

async function carregar(): Promise<void> {
  try {
    cfg.value = await api<ConfigCartao>('/admin/cartao')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function salvar(): Promise<void> {
  if (!cfg.value) return
  erro.value = ''
  ok.value = ''
  try {
    cfg.value = await api<ConfigCartao>('/admin/cartao', {
      method: 'PUT',
      json: {
        ativo: cfg.value.ativo,
        psp: cfg.value.psp,
        credenciais: { access_token: token.value, segredo_webhook: segredo.value },
      },
    })
    token.value = ''
    segredo.value = ''
    ok.value = 'Cartão online salvo.'
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function testar(): Promise<void> {
  erro.value = ''
  ok.value = ''
  try {
    const r = await api<{ ok: boolean; mensagem: string }>('/admin/cartao/testar', {
      method: 'POST',
    })
    if (r.ok) ok.value = r.mensagem
    else erro.value = r.mensagem
  } catch (e) {
    erro.value = mensagem(e)
  }
}

onMounted(carregar)
</script>

<template>
  <section class="cartao" aria-labelledby="t-cartao">
    <h3 id="t-cartao">Cartão online</h3>
    <p class="dica">
      O cliente paga com cartão numa página do provedor, sem passar o número pelo sistema. Vale para
      a conta da mesa e, se ligado em Pedido online, para o pedido pelo link.
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
    <form v-if="cfg" class="campos" @submit.prevent="salvar">
      <label class="linha"><input v-model="cfg.ativo" type="checkbox" /> Aceitar cartão online</label>
      <label>
        Provedor
        <select v-model="cfg.psp">
          <option v-for="p in cfg.psps" :key="p.id" :value="p.id">{{ p.nome }}</option>
        </select>
      </label>
      <template v-if="cfg.psp === 'mercadopago'">
        <label>
          Access token
          <input v-model="token" type="password" autocomplete="new-password" :placeholder="cfg.credenciais.access_token ? 'já definido (deixe vazio para manter)' : 'APP_USR-…'" />
        </label>
        <label>
          Assinatura secreta das notificações
          <input v-model="segredo" type="password" autocomplete="new-password" :placeholder="cfg.credenciais.segredo_webhook ? 'já definida (deixe vazio para manter)' : 'opcional, recomendado'" />
        </label>
        <p class="dica">
          No painel do Mercado Pago, cadastre a notificação de pagamentos neste endereço:
          <code class="token">{{ cfg.url_webhook }}</code>
        </p>
      </template>
      <div class="linha">
        <button type="submit" class="primario">Salvar</button>
        <button v-if="cfg.ativo" type="button" @click="testar">Testar conexão</button>
      </div>
    </form>
  </section>
</template>
