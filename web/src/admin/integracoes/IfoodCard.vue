<script setup lang="ts">
/** Pedidos do iFood direto na cozinha (API do iFood ou modo de teste). */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarDataHora } from '@/shared/formato'
import { mensagem } from './util'

interface ConfigIfood {
  provedor: 'desligado' | 'fake' | 'api'
  merchant_id: string
  client_id: string
  confirmar_auto: boolean
  client_secret_definido: boolean
  credenciais_da_plataforma: boolean
}
interface PedidoIfood {
  id: string
  codigo: string | null
  numero: number | null
  status: string | null
  status_ifood: string
  erro: string | null
  sem_cadastro: string[]
  criado_em: string
}

const cfg = ref<ConfigIfood | null>(null)
const segredo = ref('')
const pedidos = ref<PedidoIfood[]>([])
const erro = ref('')
const ok = ref('')

async function carregar(): Promise<void> {
  try {
    cfg.value = await api<ConfigIfood>('/admin/ifood')
    pedidos.value = await api<PedidoIfood[]>('/admin/ifood/pedidos')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function salvar(): Promise<void> {
  if (!cfg.value) return
  erro.value = ''
  ok.value = ''
  try {
    const { client_secret_definido: _s, credenciais_da_plataforma: _p, ...corpo } = cfg.value
    cfg.value = await api<ConfigIfood>('/admin/ifood', {
      method: 'PUT',
      json: { ...corpo, client_secret: segredo.value },
    })
    segredo.value = ''
    ok.value = 'iFood salvo.'
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function simular(): Promise<void> {
  erro.value = ''
  try {
    await api('/admin/ifood/simular', { method: 'POST', json: { modalidade: 'entrega' } })
    ok.value = 'Pedido de teste criado. Ele chega na cozinha em até 30 segundos.'
  } catch (e) {
    erro.value = mensagem(e)
  }
}

onMounted(carregar)
</script>

<template>
  <section class="cartao" aria-labelledby="t-ifood">
    <h3 id="t-ifood">Pedidos do iFood</h3>
    <p class="dica">
      Os pedidos do iFood entram no painel da cozinha como os outros, com o número do iFood. Os
      produtos são ligados pelo código interno (o "código PDV" no iFood) ou pelo nome.
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
    <form v-if="cfg" class="campos" @submit.prevent="salvar">
      <label>
        Integração
        <select v-model="cfg.provedor">
          <option value="desligado">Desligada</option>
          <option value="fake">Teste (iFood de mentira)</option>
          <option value="api">API do iFood</option>
        </select>
      </label>
      <template v-if="cfg.provedor === 'api'">
        <label>Código da loja no iFood (merchant id) <input v-model="cfg.merchant_id" maxlength="60" /></label>
        <template v-if="!cfg.credenciais_da_plataforma">
          <label>Client id <input v-model="cfg.client_id" maxlength="120" /></label>
          <label>
            Client secret
            <input v-model="segredo" type="password" autocomplete="new-password" :placeholder="cfg.client_secret_definido ? 'já definido (deixe vazio para manter)' : ''" />
          </label>
        </template>
        <p v-else class="dica">As credenciais do aplicativo já estão no servidor.</p>
      </template>
      <label class="linha"><input v-model="cfg.confirmar_auto" type="checkbox" /> Confirmar o pedido no iFood assim que chegar</label>
      <button type="submit" class="primario">Salvar</button>
    </form>
    <p v-if="cfg?.provedor === 'fake'">
      <button type="button" @click="simular">Simular um pedido do iFood</button>
    </p>
    <h4 v-if="pedidos.length">Últimos pedidos</h4>
    <ul v-if="pedidos.length" class="lista">
      <li v-for="p in pedidos.slice(0, 15)" :key="p.id">
        {{ formatarDataHora(p.criado_em) }} · iFood {{ p.codigo }}
        <template v-if="p.numero"> · nosso nº {{ String(p.numero).padStart(3, '0') }}</template>
        · {{ p.status_ifood }}
        <small v-if="p.sem_cadastro.length" class="erro"> · sem cadastro aqui: {{ p.sem_cadastro.join(', ') }}</small>
        <small v-if="p.erro" class="erro"> · {{ p.erro }}</small>
      </li>
    </ul>
  </section>
</template>
