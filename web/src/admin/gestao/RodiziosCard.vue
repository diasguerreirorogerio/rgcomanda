<script setup lang="ts">
/** Cadastro dos rodízios: preço por pessoa e as categorias que entram sem cobrar. */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { paraDecimal, paraTexto } from '@/shared/dinheiro'
import { formatarReais } from '@/shared/formato'
import { mensagem } from './util'

interface Rodizio {
  id: string
  nome: string
  preco_adulto: string
  preco_crianca: string | null
  categorias: string[]
  ativo: boolean
}
interface Categoria {
  id: string
  nome: string
}

const lista = ref<Rodizio[]>([])
const categorias = ref<Categoria[]>([])
const erro = ref('')
const editando = ref<string | null>(null)
const form = ref({ nome: '', adulto: '', crianca: '', categorias: [] as string[], ativo: true })

async function carregar(): Promise<void> {
  try {
    const [r, c] = await Promise.all([
      api<Rodizio[]>('/admin/rodizios'),
      api<Categoria[]>('/admin/categorias'),
    ])
    lista.value = r
    categorias.value = c
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function novo(): void {
  editando.value = 'novo'
  form.value = { nome: '', adulto: '', crianca: '', categorias: [], ativo: true }
}

function editar(r: Rodizio): void {
  editando.value = r.id
  form.value = {
    nome: r.nome,
    adulto: paraTexto(r.preco_adulto),
    crianca: r.preco_crianca ? paraTexto(r.preco_crianca) : '',
    categorias: [...r.categorias],
    ativo: r.ativo,
  }
}

async function salvar(): Promise<void> {
  erro.value = ''
  const adulto = paraDecimal(form.value.adulto)
  const crianca = form.value.crianca.trim() ? paraDecimal(form.value.crianca) : null
  if (!adulto || (form.value.crianca.trim() && crianca === null)) {
    erro.value = 'Confira os preços.'
    return
  }
  if (!form.value.categorias.length) {
    erro.value = 'Escolha ao menos uma categoria incluída.'
    return
  }
  const json = {
    nome: form.value.nome,
    preco_adulto: adulto,
    preco_crianca: crianca,
    categorias: form.value.categorias,
    ativo: form.value.ativo,
  }
  try {
    if (editando.value === 'novo') await api('/admin/rodizios', { method: 'POST', json })
    else await api(`/admin/rodizios/${editando.value}`, { method: 'PUT', json })
    editando.value = null
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

const nomeCategoria = (id: string) => categorias.value.find((c) => c.id === id)?.nome ?? '?'

onMounted(carregar)
</script>

<template>
  <section class="bloco">
    <h3>Rodízios</h3>
    <p class="dica">
      Na mesa, o atendente escolhe o rodízio e o número de pessoas. Os produtos das categorias incluídas
      saem sem cobrar (adicionais continuam cobrados). Mudar o preço vale para as próximas mesas.
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <ul class="lista">
      <li v-for="r in lista" :key="r.id" :class="{ inativo: !r.ativo }">
        <strong>{{ r.nome }}</strong> · adulto {{ formatarReais(r.preco_adulto) }}
        <template v-if="r.preco_crianca"> · criança {{ formatarReais(r.preco_crianca) }}</template>
        <small> · {{ r.categorias.map(nomeCategoria).join(', ') }}</small>
        <small v-if="!r.ativo"> · desligado</small>
        <button type="button" class="link" @click="editar(r)">editar</button>
      </li>
    </ul>
    <button v-if="!editando" type="button" @click="novo">Novo rodízio</button>
    <form v-else class="form" @submit.prevent="salvar">
      <label>Nome <input v-model="form.nome" required minlength="2" maxlength="60" /></label>
      <label>Preço adulto (R$) <input v-model="form.adulto" inputmode="decimal" required /></label>
      <label>Preço criança (R$, vazio = sem criança) <input v-model="form.crianca" inputmode="decimal" /></label>
      <fieldset>
        <legend>Categorias incluídas</legend>
        <label v-for="c in categorias" :key="c.id" class="marca">
          <input v-model="form.categorias" type="checkbox" :value="c.id" /> {{ c.nome }}
        </label>
      </fieldset>
      <label class="marca"><input v-model="form.ativo" type="checkbox" /> Ligado</label>
      <div class="acoes">
        <button type="submit" class="primario">Salvar</button>
        <button type="button" @click="editando = null">Cancelar</button>
      </div>
    </form>
  </section>
</template>

<style scoped>
.lista {
  padding-left: 1rem;
}
.inativo {
  opacity: 0.6;
}
.form {
  display: grid;
  gap: 0.5rem;
  max-width: 32rem;
}
.acoes {
  display: flex;
  gap: 0.5rem;
}
</style>
