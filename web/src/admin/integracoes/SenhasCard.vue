<script setup lang="ts">
/** Painel de senhas na TV: link secreto, que tipos de pedido aparecem e voz. */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { copiarTexto } from '@/shared/pix/pix'
import { mensagem } from './util'

type Tipo = 'balcao' | 'totem' | 'online' | 'ifood' | 'mesa'
interface ConfigSenhas {
  ativo: boolean
  tipos: Tipo[]
  mostrar_nome: boolean
  pronto_min: number
  falar: boolean
  link: string | null
}

const TIPOS: Record<Tipo, string> = {
  balcao: 'Balcão',
  totem: 'Totem',
  online: 'Pedido online',
  ifood: 'iFood',
  mesa: 'Mesas',
}

const cfg = ref<ConfigSenhas | null>(null)
const erro = ref('')
const ok = ref('')

async function salvar(): Promise<void> {
  if (!cfg.value) return
  erro.value = ''
  ok.value = ''
  try {
    const { link: _l, ...corpo } = cfg.value
    cfg.value = await api<ConfigSenhas>('/admin/senhas', { method: 'PUT', json: corpo })
    ok.value = 'Painel de senhas salvo.'
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function novoLink(): Promise<void> {
  if (!window.confirm('Trocar o link? A TV com o link antigo para de mostrar as senhas.')) return
  try {
    cfg.value = await api<ConfigSenhas>('/admin/senhas/link', { method: 'POST' })
  } catch (e) {
    erro.value = mensagem(e)
  }
}

onMounted(async () => {
  try {
    cfg.value = await api<ConfigSenhas>('/admin/senhas')
  } catch (e) {
    erro.value = mensagem(e)
  }
})
</script>

<template>
  <section class="cartao" aria-labelledby="t-senhas">
    <h3 id="t-senhas">Painel de senhas na TV</h3>
    <p class="dica">
      Abra o link na TV (no navegador da smart TV ou num computador ligado nela). Mostra os números
      em preparo e os prontos, e pode chamar o número em voz alta.
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
    <form v-if="cfg" class="campos" @submit.prevent="salvar">
      <label class="linha"><input v-model="cfg.ativo" type="checkbox" /> Painel ligado</label>
      <fieldset>
        <legend>Mostrar pedidos de</legend>
        <label v-for="(nome, t) in TIPOS" :key="t" class="linha">
          <input v-model="cfg.tipos" type="checkbox" :value="t" /> {{ nome }}
        </label>
      </fieldset>
      <label class="linha"><input v-model="cfg.mostrar_nome" type="checkbox" /> Mostrar o primeiro nome do cliente</label>
      <label class="linha"><input v-model="cfg.falar" type="checkbox" /> Chamar o número em voz alta</label>
      <label>Pronto fica na tela por (min) <input v-model.number="cfg.pronto_min" type="number" min="1" max="240" /></label>
      <button type="submit" class="primario" :disabled="!cfg.tipos.length">Salvar</button>
    </form>
    <p v-if="cfg?.link" class="link-tv">
      Link da TV: <a :href="cfg.link" target="_blank" rel="noopener">{{ cfg.link }}</a>
      <button type="button" @click="copiarTexto(cfg.link)">Copiar</button>
      <button type="button" @click="novoLink">Trocar link</button>
    </p>
  </section>
</template>
