<script setup lang="ts">
/** Maquininha integrada (TEF): teste ou programa local ligado ao pinpad. */
import { computed, onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { copiarTexto } from '@/shared/pix/pix'
import { mensagem } from './util'

interface ConfigTef {
  modo: 'desligado' | 'fake' | 'agente'
  parcelas_max: number
  token_definido: boolean
  token?: string
}

const cfg = ref<ConfigTef | null>(null)
const tokenNovo = ref<string | null>(null)
const erro = ref('')
const ok = ref('')
const endereco = computed(() => `${window.location.origin}/api/tef/agente`)

async function salvar(): Promise<void> {
  if (!cfg.value) return
  erro.value = ''
  ok.value = ''
  try {
    cfg.value = await api<ConfigTef>('/admin/tef', {
      method: 'PUT',
      json: { modo: cfg.value.modo, parcelas_max: cfg.value.parcelas_max },
    })
    ok.value = 'Maquininha salva.'
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function gerarToken(): Promise<void> {
  if (cfg.value?.token_definido && !window.confirm('Gerar outro token? O programa atual para até receber o novo.')) return
  try {
    const r = await api<ConfigTef>('/admin/tef/token', { method: 'POST' })
    tokenNovo.value = r.token ?? null
    cfg.value = r
  } catch (e) {
    erro.value = mensagem(e)
  }
}

onMounted(async () => {
  try {
    cfg.value = await api<ConfigTef>('/admin/tef')
  } catch (e) {
    erro.value = mensagem(e)
  }
})
</script>

<template>
  <section class="cartao" aria-labelledby="t-tef">
    <h3 id="t-tef">Maquininha (TEF)</h3>
    <p class="dica">
      Com a maquininha ligada, o caixa manda o valor para o pinpad e o pagamento entra sozinho quando
      é aprovado. O modo de teste aprova tudo e só serve para treinar.
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
    <form v-if="cfg" class="campos" @submit.prevent="salvar">
      <label>
        Modo
        <select v-model="cfg.modo">
          <option value="desligado">Desligada (o caixa só registra o cartão)</option>
          <option value="fake">Teste (aprova tudo)</option>
          <option value="agente">Programa na loja ligado ao pinpad</option>
        </select>
      </label>
      <label>Parcelas no crédito até <input v-model.number="cfg.parcelas_max" type="number" min="1" max="12" /></label>
      <button type="submit" class="primario">Salvar</button>
    </form>
    <div v-if="cfg?.modo === 'agente'">
      <p class="dica">
        O programa que conversa com o pinpad (SiTef, PayGo ou o da sua adquirente) é instalado à parte
        no computador do caixa. Ele busca as cobranças neste endereço com o token abaixo. Veja o
        contrato em docs/api.md, seção “TEF”.
      </p>
      <p>
        {{ cfg.token_definido ? 'O programa já tem um token.' : 'Gere um token para o programa da maquininha.' }}
        <button type="button" @click="gerarToken">{{ cfg.token_definido ? 'Gerar outro token' : 'Gerar token' }}</button>
      </p>
      <div v-if="tokenNovo" class="token" role="status">
        <p>Copie agora, ele não aparece de novo:</p>
        <p>Endereço: <code>{{ endereco }}</code></p>
        <p>Token: <code>{{ tokenNovo }}</code></p>
        <button type="button" @click="copiarTexto(tokenNovo)">Copiar token</button>
        <button type="button" @click="tokenNovo = null">Já copiei</button>
      </div>
    </div>
  </section>
</template>
