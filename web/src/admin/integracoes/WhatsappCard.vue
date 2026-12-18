<script setup lang="ts">
/** Aviso por WhatsApp quando o pedido online fica pronto (Evolution API ou teste). */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarDataHora } from '@/shared/formato'
import { mensagem } from './util'

interface ConfigWhatsapp {
  provedor: 'desligado' | 'fake' | 'evolution'
  url: string
  instancia: string
  avisar_pronto: boolean
  texto_retirada: string
  texto_entrega: string
  apikey_definida: boolean
}
interface Mensagem {
  id: string
  telefone: string
  texto: string
  status: string
  erro: string | null
  criado_em: string | null
}

const cfg = ref<ConfigWhatsapp | null>(null)
const apikey = ref('')
const telefone = ref('')
const msgs = ref<Mensagem[]>([])
const erro = ref('')
const ok = ref('')

async function carregar(): Promise<void> {
  try {
    cfg.value = await api<ConfigWhatsapp>('/admin/whatsapp')
    msgs.value = await api<Mensagem[]>('/admin/whatsapp/mensagens')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function salvar(): Promise<void> {
  if (!cfg.value) return
  erro.value = ''
  ok.value = ''
  try {
    const { apikey_definida: _a, ...corpo } = cfg.value
    cfg.value = await api<ConfigWhatsapp>('/admin/whatsapp', {
      method: 'PUT',
      json: { ...corpo, apikey: apikey.value },
    })
    apikey.value = ''
    ok.value = 'WhatsApp salvo.'
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function testar(): Promise<void> {
  erro.value = ''
  ok.value = ''
  try {
    const r = await api<{ ok: boolean; mensagem: string }>('/admin/whatsapp/testar', {
      method: 'POST',
      json: { telefone: telefone.value },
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
  <section class="cartao" aria-labelledby="t-whats">
    <h3 id="t-whats">Aviso por WhatsApp</h3>
    <p class="dica">
      Avisa o cliente do pedido online quando ele fica pronto para retirar ou sai para entrega. Use
      {numero}, {nome} e {loja} no texto.
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
    <form v-if="cfg" class="campos" @submit.prevent="salvar">
      <label>
        Envio
        <select v-model="cfg.provedor">
          <option value="desligado">Desligado</option>
          <option value="fake">Teste (não envia de verdade)</option>
          <option value="evolution">Evolution API</option>
        </select>
      </label>
      <template v-if="cfg.provedor === 'evolution'">
        <label>Endereço <input v-model="cfg.url" maxlength="300" placeholder="https://…" /></label>
        <label>Instância <input v-model="cfg.instancia" maxlength="80" /></label>
        <label>
          Chave (apikey)
          <input v-model="apikey" type="password" autocomplete="new-password" :placeholder="cfg.apikey_definida ? 'já definida (deixe vazio para manter)' : ''" />
        </label>
      </template>
      <label class="linha"><input v-model="cfg.avisar_pronto" type="checkbox" /> Avisar quando o pedido ficar pronto</label>
      <label>Texto para retirada <textarea v-model="cfg.texto_retirada" maxlength="500" rows="2" /></label>
      <label>Texto para entrega <textarea v-model="cfg.texto_entrega" maxlength="500" rows="2" /></label>
      <button type="submit" class="primario">Salvar</button>
    </form>
    <form v-if="cfg && cfg.provedor !== 'desligado'" class="linha" @submit.prevent="testar">
      <input v-model="telefone" type="tel" maxlength="20" placeholder="(62) 99999-0000" aria-label="Celular para o teste" />
      <button type="submit" :disabled="telefone.replace(/\D/g, '').length < 10">Mandar teste</button>
    </form>
    <h4 v-if="msgs.length">Últimas mensagens</h4>
    <ul v-if="msgs.length" class="lista">
      <li v-for="m in msgs.slice(0, 10)" :key="m.id">
        {{ m.criado_em ? formatarDataHora(m.criado_em) : '' }} · {{ m.telefone }} · {{ m.status }}
        <small v-if="m.erro"> · {{ m.erro }}</small>
      </li>
    </ul>
  </section>
</template>
