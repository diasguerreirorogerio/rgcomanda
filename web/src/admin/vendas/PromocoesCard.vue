<script setup lang="ts">
/** Promoções por horário: preço menor (percentual ou fixo) em produtos ou categorias. */
import { computed, ref } from 'vue'
import { api } from '@/shared/api'
import { paraDecimal } from '@/shared/dinheiro'
import { formatarReais } from '@/shared/formato'
import { mensagem } from '../integracoes/util'
import { DIAS, isoParaLocal, localParaIso, type CategoriaSimples, type ProdutoSimples } from './tipos'

interface Promocao {
  id: string
  nome: string
  tipo: 'percentual' | 'preco_fixo'
  valor: string
  produtos: string[]
  categorias: string[]
  horario: { inicio: string; fim: string; dias?: number[] } | null
  valida_de: string | null
  valida_ate: string | null
  ativo: boolean
}

const props = defineProps<{ produtos: ProdutoSimples[]; categorias: CategoriaSimples[] }>()

const lista = ref<Promocao[]>([])
const erro = ref('')
const editando = ref<string | 'nova' | null>(null)
const vazio = () => ({
  nome: '',
  tipo: 'percentual' as Promocao['tipo'],
  valor: '',
  produtos: [] as string[],
  categorias: [] as string[],
  comHorario: false,
  inicio: '15:00',
  fim: '18:00',
  dias: [] as number[],
  de: '',
  ate: '',
  ativo: true,
})
const form = ref(vazio())

const nomeProduto = computed(() => new Map(props.produtos.map((p) => [p.id, p.nome])))
const nomeCategoria = computed(() => new Map(props.categorias.map((c) => [c.id, c.nome])))

function resumo(p: Promocao): string {
  const valor = p.tipo === 'percentual' ? `${p.valor.replace('.', ',')}% off` : `por ${formatarReais(p.valor)}`
  const alvos = [
    ...p.categorias.map((id) => nomeCategoria.value.get(id) ?? '?'),
    ...p.produtos.map((id) => nomeProduto.value.get(id) ?? '?'),
  ].join(', ')
  const quando = p.horario
    ? ` · ${p.horario.inicio} às ${p.horario.fim}${p.horario.dias?.length ? ` (${p.horario.dias.map((d) => DIAS[d]).join(', ')})` : ''}`
    : ''
  return `${valor} · ${alvos}${quando}`
}

async function carregar(): Promise<void> {
  try {
    lista.value = await api<Promocao[]>('/admin/promocoes')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function abrir(p: Promocao | null): void {
  erro.value = ''
  if (!p) {
    form.value = vazio()
    editando.value = 'nova'
    return
  }
  form.value = {
    nome: p.nome,
    tipo: p.tipo,
    valor: p.valor.replace('.', ','),
    produtos: [...p.produtos],
    categorias: [...p.categorias],
    comHorario: !!p.horario,
    inicio: p.horario?.inicio ?? '15:00',
    fim: p.horario?.fim ?? '18:00',
    dias: [...(p.horario?.dias ?? [])],
    de: isoParaLocal(p.valida_de),
    ate: isoParaLocal(p.valida_ate),
    ativo: p.ativo,
  }
  editando.value = p.id
}

async function salvar(): Promise<void> {
  const f = form.value
  const valor = paraDecimal(f.valor)
  if (!valor) {
    erro.value = 'Informe o valor da promoção.'
    return
  }
  const corpo = {
    nome: f.nome,
    tipo: f.tipo,
    valor,
    produtos: f.produtos,
    categorias: f.categorias,
    horario: f.comHorario ? { inicio: f.inicio, fim: f.fim, ...(f.dias.length ? { dias: f.dias } : {}) } : null,
    valida_de: localParaIso(f.de),
    valida_ate: localParaIso(f.ate),
    ativo: f.ativo,
  }
  try {
    if (editando.value === 'nova') await api('/admin/promocoes', { method: 'POST', json: corpo })
    else await api(`/admin/promocoes/${editando.value}`, { method: 'PUT', json: corpo })
    editando.value = null
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function apagar(p: Promocao): Promise<void> {
  if (!window.confirm(`Apagar a promoção ${p.nome}?`)) return
  try {
    await api(`/admin/promocoes/${p.id}`, { method: 'DELETE' })
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

void carregar()
</script>

<template>
  <section class="cartao" aria-labelledby="t-promo">
    <h3 id="t-promo">Promoções</h3>
    <p class="dica">O cardápio mostra o preço "de" riscado e o preço da promoção. O servidor aplica o preço sozinho.</p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <ul class="lista">
      <li v-for="p in lista" :key="p.id">
        <strong>{{ p.nome }}</strong> <small v-if="!p.ativo">(pausada)</small> · {{ resumo(p) }}
        <button type="button" class="link" @click="abrir(p)">editar</button>
        <button type="button" class="link" @click="apagar(p)">apagar</button>
      </li>
    </ul>
    <p v-if="!lista.length && !editando" class="dica">Nenhuma promoção.</p>
    <button v-if="!editando" type="button" @click="abrir(null)">Nova promoção</button>

    <form v-if="editando" class="campos promo" @submit.prevent="salvar">
      <label>Nome <input v-model="form.nome" maxlength="80" required placeholder="Happy hour" /></label>
      <label>
        Tipo
        <select v-model="form.tipo">
          <option value="percentual">Desconto em %</option>
          <option value="preco_fixo">Preço fixo</option>
        </select>
      </label>
      <label>{{ form.tipo === 'percentual' ? 'Percentual' : 'Preço (R$)' }} <input v-model="form.valor" inputmode="decimal" required /></label>
      <fieldset>
        <legend>Categorias</legend>
        <label v-for="c in categorias" :key="c.id" class="linha">
          <input v-model="form.categorias" type="checkbox" :value="c.id" /> {{ c.nome }}
        </label>
      </fieldset>
      <label>
        Produtos
        <select v-model="form.produtos" multiple size="6">
          <option v-for="p in produtos" :key="p.id" :value="p.id">{{ p.nome }} · {{ formatarReais(p.preco) }}</option>
        </select>
      </label>
      <label class="linha"><input v-model="form.comHorario" type="checkbox" /> Só em um horário</label>
      <template v-if="form.comHorario">
        <div class="linha">
          <label>Das <input v-model="form.inicio" type="time" /></label>
          <label>às <input v-model="form.fim" type="time" /></label>
        </div>
        <fieldset class="linha">
          <legend>Dias (nenhum marcado: todos)</legend>
          <label v-for="(d, i) in DIAS" :key="d" class="linha"><input v-model="form.dias" type="checkbox" :value="i" /> {{ d }}</label>
        </fieldset>
      </template>
      <div class="linha">
        <label>Começa <input v-model="form.de" type="datetime-local" /></label>
        <label>Termina <input v-model="form.ate" type="datetime-local" /></label>
      </div>
      <label class="linha"><input v-model="form.ativo" type="checkbox" /> Ativa</label>
      <div class="linha">
        <button type="submit" class="primario">Salvar</button>
        <button type="button" @click="editando = null">Cancelar</button>
      </div>
    </form>
  </section>
</template>
