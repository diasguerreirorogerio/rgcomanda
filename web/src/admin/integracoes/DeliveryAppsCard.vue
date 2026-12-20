<script setup lang="ts">
/** Pedidos do Rappi, 99Food e aiqfome direto na cozinha (como o iFood). */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarDataHora } from '@/shared/formato'
import { mensagem } from './util'

interface ConfigApp {
  app: 'rappi' | '99food' | 'aiqfome'
  nome: string
  provedor: 'desligado' | 'fake' | 'api'
  loja_externa: string
  client_id: string
  confirmar_auto: boolean
  client_secret_definido: boolean
}
interface PedidoApp {
  id: string
  app_nome: string
  codigo: string | null
  numero: number | null
  status_app: string
  erro: string | null
  sem_cadastro: string[]
  criado_em: string
}

const apps = ref<ConfigApp[]>([])
const segredos = ref<Record<string, string>>({})
const pedidos = ref<PedidoApp[]>([])
const erro = ref('')
const ok = ref('')

async function carregar(): Promise<void> {
  try {
    apps.value = await api<ConfigApp[]>('/admin/delivery')
    pedidos.value = await api<PedidoApp[]>('/admin/delivery/pedidos')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function salvar(a: ConfigApp): Promise<void> {
  erro.value = ''
  ok.value = ''
  try {
    const atualizado = await api<ConfigApp>(`/admin/delivery/${a.app}`, {
      method: 'PUT',
      json: {
        provedor: a.provedor,
        loja_externa: a.loja_externa,
        client_id: a.client_id,
        client_secret: segredos.value[a.app] ?? '',
        confirmar_auto: a.confirmar_auto,
      },
    })
    Object.assign(a, atualizado)
    segredos.value[a.app] = ''
    ok.value = `${a.nome} salvo.`
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function simular(a: ConfigApp): Promise<void> {
  try {
    await api(`/admin/delivery/${a.app}/simular`, { method: 'POST', json: { modalidade: 'entrega' } })
    ok.value = `Pedido de teste do ${a.nome} criado. Ele chega na cozinha em até 30 segundos.`
  } catch (e) {
    erro.value = mensagem(e)
  }
}

onMounted(carregar)
</script>

<template>
  <section class="cartao" aria-labelledby="t-apps">
    <h3 id="t-apps">Rappi, 99Food e aiqfome</h3>
    <p class="dica">
      Os pedidos entram no painel da cozinha como os do iFood. Os produtos são ligados pelo código
      interno (o código externo no app) ou pelo nome. A conexão real com cada app ainda precisa ser
      conferida com as credenciais de parceiro antes de usar com clientes.
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
    <form v-for="a in apps" :key="a.app" class="campos" @submit.prevent="salvar(a)">
      <h4>{{ a.nome }}</h4>
      <label>
        Integração
        <select v-model="a.provedor">
          <option value="desligado">Desligada</option>
          <option value="fake">Teste (app de mentira)</option>
          <option value="api">API do {{ a.nome }}</option>
        </select>
      </label>
      <template v-if="a.provedor === 'api'">
        <label>Código da loja no app <input v-model="a.loja_externa" maxlength="80" /></label>
        <label>Client id <input v-model="a.client_id" maxlength="120" /></label>
        <label>
          Client secret
          <input v-model="segredos[a.app]" type="password" autocomplete="new-password" :placeholder="a.client_secret_definido ? 'já definido (deixe vazio para manter)' : ''" />
        </label>
      </template>
      <label class="linha"><input v-model="a.confirmar_auto" type="checkbox" /> Confirmar o pedido no app assim que chegar</label>
      <span class="linha">
        <button type="submit" class="primario">Salvar {{ a.nome }}</button>
        <button v-if="a.provedor === 'fake'" type="button" @click="simular(a)">Simular pedido</button>
      </span>
    </form>
    <h4 v-if="pedidos.length">Últimos pedidos</h4>
    <ul v-if="pedidos.length" class="lista">
      <li v-for="p in pedidos.slice(0, 15)" :key="p.id">
        {{ formatarDataHora(p.criado_em) }} · {{ p.app_nome }} {{ p.codigo }}
        <template v-if="p.numero"> · nosso nº {{ String(p.numero).padStart(3, '0') }}</template>
        · {{ p.status_app }}
        <small v-if="p.sem_cadastro.length" class="erro"> · sem cadastro aqui: {{ p.sem_cadastro.join(', ') }}</small>
        <small v-if="p.erro" class="erro"> · {{ p.erro }}</small>
      </li>
    </ul>
  </section>
</template>
