<script setup lang="ts">
/**
 * Cardápio em inglês e espanhol: escolhe os idiomas que o cliente pode ver e
 * traduz categorias, produtos e adicionais. O que ficar sem tradução aparece
 * em português.
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { api } from '@/shared/api'
import { mensagem } from './integracoes/util'

type Idioma = 'en' | 'es'
interface Texto {
  nome?: string | null
  descricao?: string | null
}
interface Item {
  tipo: 'categoria' | 'produto' | 'grupo' | 'opcao'
  id: string
  nome: string
  descricao: string | null
  en: Texto
  es: Texto
  grupo?: string
}
interface Traducoes {
  categorias: Item[]
  produtos: Item[]
  grupos: Item[]
  opcoes: Item[]
}

const NOMES: Record<Idioma, string> = { en: 'Inglês', es: 'Espanhol' }
const config = reactive<{ ativos: Idioma[]; boas_vindas: Partial<Record<Idioma, string>> }>({
  ativos: [],
  boas_vindas: {},
})
const dados = ref<Traducoes | null>(null)
const idioma = ref<Idioma>('en')
const parte = ref<keyof Traducoes>('produtos')
const sujos = ref(new Set<string>())
const erro = ref('')
const ok = ref('')
const salvando = ref(false)

const lista = computed(() => dados.value?.[parte.value] ?? [])
const faltando = computed(() => lista.value.filter((i) => !i[idioma.value].nome).length)

async function carregar(): Promise<void> {
  try {
    const [c, t] = await Promise.all([
      api<{ ativos: Idioma[]; boas_vindas: Partial<Record<Idioma, string>> }>('/admin/idiomas'),
      api<Traducoes>('/admin/traducoes'),
    ])
    config.ativos = c.ativos
    config.boas_vindas = { ...c.boas_vindas }
    for (const lista of Object.values(t) as Item[][]) {
      for (const i of lista) {
        i.en = { ...i.en }
        i.es = { ...i.es }
      }
    }
    dados.value = t
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function salvarConfig(): Promise<void> {
  erro.value = ''
  ok.value = ''
  try {
    await api('/admin/idiomas', { method: 'PUT', json: config })
    ok.value = 'Idiomas salvos.'
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function marcar(i: Item): void {
  sujos.value.add(`${i.tipo}:${i.id}`)
}

async function salvarTraducoes(): Promise<void> {
  if (!dados.value || !sujos.value.size) return
  erro.value = ''
  ok.value = ''
  salvando.value = true
  const todos = [...dados.value.categorias, ...dados.value.produtos, ...dados.value.grupos, ...dados.value.opcoes]
  const itens = todos
    .filter((i) => sujos.value.has(`${i.tipo}:${i.id}`))
    .map((i) => ({ tipo: i.tipo, id: i.id, en: i.en, es: i.es }))
  try {
    const r = await api<{ salvos: number }>('/admin/traducoes', { method: 'PUT', json: { itens } })
    sujos.value = new Set()
    ok.value = `${r.salvos} traduções salvas.`
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    salvando.value = false
  }
}

onMounted(carregar)
</script>

<template>
  <section class="admin-cartoes">
    <h2>Idiomas do cardápio</h2>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>

    <form class="cartao" @submit.prevent="salvarConfig">
      <h3>Idiomas para o cliente</h3>
      <p class="dica">O cliente troca o idioma no celular. Sem tradução, o item aparece em português.</p>
      <div class="campos">
        <label v-for="(nome, k) in NOMES" :key="k" class="linha">
          <input v-model="config.ativos" type="checkbox" :value="k" /> {{ nome }}
        </label>
      </div>
      <div class="campos">
        <label v-for="k in config.ativos" :key="k">
          Mensagem de boas-vindas em {{ NOMES[k].toLowerCase() }}
          <input v-model="config.boas_vindas[k]" maxlength="300" />
        </label>
      </div>
      <button type="submit" class="primario">Salvar idiomas</button>
    </form>

    <div v-if="dados" class="cartao">
      <h3>Traduções</h3>
      <div class="campos">
        <label>
          Idioma
          <select v-model="idioma">
            <option v-for="(nome, k) in NOMES" :key="k" :value="k">{{ nome }}</option>
          </select>
        </label>
        <label>
          O que traduzir
          <select v-model="parte">
            <option value="produtos">Produtos</option>
            <option value="categorias">Categorias</option>
            <option value="grupos">Grupos de adicionais</option>
            <option value="opcoes">Adicionais</option>
          </select>
        </label>
      </div>
      <p class="dica">{{ faltando }} de {{ lista.length }} sem tradução.</p>
      <table class="tabela">
        <thead>
          <tr><th>Em português</th><th>Tradução</th></tr>
        </thead>
        <tbody>
          <tr v-for="i in lista" :key="`${i.tipo}:${i.id}`">
            <td>
              <strong>{{ i.nome }}</strong><small v-if="i.grupo"> · {{ i.grupo }}</small>
              <br v-if="i.descricao" /><small v-if="i.descricao">{{ i.descricao }}</small>
            </td>
            <td class="traducao">
              <input
                v-model="i[idioma].nome"
                maxlength="120"
                :placeholder="i.nome"
                :aria-label="`Nome de ${i.nome} em ${NOMES[idioma].toLowerCase()}`"
                @input="marcar(i)"
              />
              <textarea
                v-if="i.tipo === 'produto'"
                v-model="i[idioma].descricao"
                maxlength="500"
                rows="2"
                :aria-label="`Descrição de ${i.nome} em ${NOMES[idioma].toLowerCase()}`"
                @input="marcar(i)"
              />
            </td>
          </tr>
        </tbody>
      </table>
      <button type="button" class="primario" :disabled="salvando || !sujos.size" @click="salvarTraducoes">
        Salvar traduções{{ sujos.size ? ` (${sujos.size})` : '' }}
      </button>
    </div>
  </section>
</template>

<style scoped>
.traducao {
  display: grid;
  gap: 0.25rem;
}
.traducao input,
.traducao textarea {
  width: 100%;
}
small {
  color: var(--cor-texto-suave);
}
</style>
