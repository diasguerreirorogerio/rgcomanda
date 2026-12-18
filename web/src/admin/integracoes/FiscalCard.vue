<script setup lang="ts">
/** NFC-e: emissor (teste ou ApiNotas), ambiente, série e notas emitidas. */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarDataHora, formatarReais } from '@/shared/formato'
import { STATUS_NFCE, type NotaFiscal } from '@/caixa/caixa'
import { mensagem } from './util'

interface ConfigFiscal {
  ativo: boolean
  provedor: 'fake' | 'apinotas'
  ambiente: 'homologacao' | 'producao'
  serie: number
  emitir_auto: boolean
  ncm: string
  cfop: string
  csosn: string
  url: string
  caminhos: { caminho_emitir: string; caminho_consultar: string; caminho_cancelar: string }
  token_definido: boolean
  url_padrao: string
  cnpj: string
}

const cfg = ref<ConfigFiscal | null>(null)
const token = ref('')
const notas = ref<(NotaFiscal & { criado_em: string | null })[]>([])
const erro = ref('')
const ok = ref('')
const ocupado = ref(false)

async function carregar(): Promise<void> {
  try {
    cfg.value = await api<ConfigFiscal>('/admin/fiscal')
    notas.value = await api('/admin/fiscal/notas?limite=20')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function salvar(): Promise<void> {
  if (!cfg.value) return
  ocupado.value = true
  erro.value = ''
  ok.value = ''
  try {
    const { token_definido: _t, url_padrao: _u, cnpj: _c, ...corpo } = cfg.value
    cfg.value = await api<ConfigFiscal>('/admin/fiscal', {
      method: 'PUT',
      json: { ...corpo, token: token.value },
    })
    token.value = ''
    ok.value = 'Configuração da NFC-e salva.'
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    ocupado.value = false
  }
}

async function reemitir(n: NotaFiscal): Promise<void> {
  try {
    await api(`/admin/fiscal/notas/${n.id}/reemitir`, { method: 'POST' })
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function cancelar(n: NotaFiscal): Promise<void> {
  const motivo = window.prompt('Motivo do cancelamento (de 15 a 255 letras, vai para a SEFAZ):')
  if (!motivo) return
  try {
    await api(`/admin/fiscal/notas/${n.id}/cancelar`, { method: 'POST', json: { motivo } })
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

onMounted(carregar)
</script>

<template>
  <section class="cartao" aria-labelledby="t-fiscal">
    <h3 id="t-fiscal">NFC-e</h3>
    <p class="dica">
      Emite a nota do consumidor quando a conta fecha. O emissor de teste só gera notas de
      homologação, sem valor fiscal. A ApiNotas usa o endereço e o token que você informar.
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
    <form v-if="cfg" class="campos" @submit.prevent="salvar">
      <label class="linha"><input v-model="cfg.ativo" type="checkbox" /> Emitir NFC-e</label>
      <label>
        Emissor
        <select v-model="cfg.provedor">
          <option value="fake">Teste (sem valor fiscal)</option>
          <option value="apinotas">ApiNotas</option>
        </select>
      </label>
      <label>
        Ambiente
        <select v-model="cfg.ambiente">
          <option value="homologacao">Homologação</option>
          <option value="producao">Produção</option>
        </select>
      </label>
      <label>Série <input v-model.number="cfg.serie" type="number" min="1" max="999" /></label>
      <label class="linha"><input v-model="cfg.emitir_auto" type="checkbox" /> Emitir sozinho ao fechar a conta</label>
      <label>NCM padrão <input v-model="cfg.ncm" maxlength="8" inputmode="numeric" /></label>
      <label>CFOP <input v-model="cfg.cfop" maxlength="4" inputmode="numeric" /></label>
      <label>CSOSN <input v-model="cfg.csosn" maxlength="3" inputmode="numeric" /></label>
      <template v-if="cfg.provedor === 'apinotas'">
        <label>
          Endereço da ApiNotas
          <input v-model="cfg.url" maxlength="300" :placeholder="cfg.url_padrao || 'https://…'" />
        </label>
        <label>
          Token
          <input v-model="token" type="password" autocomplete="new-password" :placeholder="cfg.token_definido ? 'já definido (deixe vazio para manter)' : ''" />
        </label>
        <details>
          <summary>Caminhos da API (se forem diferentes do padrão)</summary>
          <label>Emitir <input v-model="cfg.caminhos.caminho_emitir" maxlength="200" placeholder="/nfce" /></label>
          <label>Consultar <input v-model="cfg.caminhos.caminho_consultar" maxlength="200" placeholder="/nfce/{id}" /></label>
          <label>Cancelar <input v-model="cfg.caminhos.caminho_cancelar" maxlength="200" placeholder="/nfce/{id}/cancelamento" /></label>
        </details>
      </template>
      <p v-if="cfg.ambiente === 'producao' && !cfg.cnpj" class="erro">Cadastre o CNPJ da loja em Configurações antes de emitir em produção.</p>
      <button type="submit" class="primario" :disabled="ocupado">Salvar</button>
    </form>

    <h4 v-if="notas.length">Últimas notas</h4>
    <table v-if="notas.length" class="tabela">
      <tbody>
        <tr v-for="n in notas" :key="n.id">
          <td>{{ n.criado_em ? formatarDataHora(n.criado_em) : '' }}</td>
          <td>{{ n.numero ? `nº ${n.numero}` : '' }}</td>
          <td>{{ formatarReais(n.valor) }}</td>
          <td>{{ STATUS_NFCE[n.status] ?? n.status }}<small v-if="n.mensagem"> · {{ n.mensagem }}</small></td>
          <td>
            <button v-if="['rejeitada', 'erro', 'pendente'].includes(n.status)" type="button" class="link" @click="reemitir(n)">emitir de novo</button>
            <button v-if="n.status === 'autorizada'" type="button" class="link" @click="cancelar(n)">cancelar</button>
          </td>
        </tr>
      </tbody>
    </table>
  </section>
</template>
