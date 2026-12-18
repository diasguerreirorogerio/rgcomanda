<script setup lang="ts">
/**
 * Combos: um produto do cardápio (com preço próprio) que inclui outros. A
 * cozinha vê o que vem dentro e o estoque baixa cada parte.
 */
import { computed, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarReais } from '@/shared/formato'
import { mensagem } from '../integracoes/util'
import type { ProdutoSimples } from './tipos'

interface Parte {
  produto_id: string
  nome: string
  quantidade: string
}
interface Combo {
  produto_id: string
  nome: string
  preco: string
  itens: Parte[]
}

const props = defineProps<{ produtos: ProdutoSimples[] }>()

const lista = ref<Combo[]>([])
const erro = ref('')
const comboId = ref('')
const partes = ref<{ produto_id: string; quantidade: string }[]>([])
const novaParte = ref('')

const opcoes = computed(() => props.produtos.filter((p) => p.id !== comboId.value))
const nome = computed(() => new Map(props.produtos.map((p) => [p.id, p.nome])))
const somaPartes = computed(() =>
  partes.value.reduce((s, x) => {
    const p = props.produtos.find((y) => y.id === x.produto_id)
    return s + (p ? Number(p.preco) * Number(x.quantidade) : 0)
  }, 0),
)
const precoCombo = computed(() => props.produtos.find((p) => p.id === comboId.value)?.preco)

async function carregar(): Promise<void> {
  try {
    lista.value = await api<Combo[]>('/admin/combos')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function escolher(): Promise<void> {
  partes.value = []
  if (!comboId.value) return
  try {
    const r = await api<{ itens: Parte[] }>(`/admin/produtos/${comboId.value}/combo`)
    partes.value = r.itens.map((i) => ({ produto_id: i.produto_id, quantidade: String(Number(i.quantidade)) }))
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function editar(c: Combo): void {
  comboId.value = c.produto_id
  void escolher()
}

function adicionar(): void {
  if (!novaParte.value || partes.value.some((p) => p.produto_id === novaParte.value)) return
  partes.value.push({ produto_id: novaParte.value, quantidade: '1' })
  novaParte.value = ''
}

async function salvar(): Promise<void> {
  erro.value = ''
  try {
    await api(`/admin/produtos/${comboId.value}/combo`, { method: 'PUT', json: { itens: partes.value } })
    comboId.value = ''
    partes.value = []
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

void carregar()
</script>

<template>
  <section class="cartao" aria-labelledby="t-combos">
    <h3 id="t-combos">Combos</h3>
    <p class="dica">
      Cadastre o combo como um produto comum no Cardápio (com o preço do combo) e diga aqui o que vem
      dentro. Se uma parte acabar, o combo fica indisponível.
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <ul class="lista">
      <li v-for="c in lista" :key="c.produto_id">
        <strong>{{ c.nome }}</strong> ({{ formatarReais(c.preco) }}):
        {{ c.itens.map((i) => `${Number(i.quantidade)}x ${i.nome}`).join(', ') }}
        <button type="button" class="link" @click="editar(c)">editar</button>
      </li>
    </ul>
    <div class="campos">
      <label>
        Produto que é o combo
        <select v-model="comboId" @change="escolher">
          <option value="">Escolha…</option>
          <option v-for="p in produtos" :key="p.id" :value="p.id">{{ p.nome }} · {{ formatarReais(p.preco) }}</option>
        </select>
      </label>
      <template v-if="comboId">
        <div v-for="(x, i) in partes" :key="x.produto_id" class="linha parte">
          <input v-model="x.quantidade" type="number" min="1" max="99" step="1" :aria-label="`Quantidade de ${nome.get(x.produto_id)}`" />
          <span>{{ nome.get(x.produto_id) }}</span>
          <button type="button" class="link" @click="partes.splice(i, 1)">tirar</button>
        </div>
        <div class="linha">
          <select v-model="novaParte" aria-label="Incluir produto no combo">
            <option value="">Incluir produto…</option>
            <option v-for="p in opcoes" :key="p.id" :value="p.id">{{ p.nome }}</option>
          </select>
          <button type="button" :disabled="!novaParte" @click="adicionar">Incluir</button>
        </div>
        <p v-if="partes.length && precoCombo" class="dica">
          Separados custariam {{ formatarReais(somaPartes.toFixed(2)) }}; o combo sai por {{ formatarReais(precoCombo) }}.
        </p>
        <div class="linha">
          <button type="button" class="primario" @click="salvar">{{ partes.length ? 'Salvar combo' : 'Deixar de ser combo' }}</button>
          <button type="button" @click="comboId = ''; partes = []">Cancelar</button>
        </div>
      </template>
    </div>
  </section>
</template>
