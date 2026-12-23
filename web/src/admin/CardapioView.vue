<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { api, apiArquivo, ErroApi } from '@/shared/api'
import ListaOrdenavel from '@/shared/components/ListaOrdenavel.vue'
import { formatarDataHora, formatarReais } from '@/shared/formato'
import ImportarFolha from './ImportarFolha.vue'
import ReajusteFolha from './ReajusteFolha.vue'
import ProdutoEditor from './ProdutoEditor.vue'
import type { Categoria, Produto, ProdutoDetalhe } from './tipos'

const categorias = ref<Categoria[]>([])
const produtos = ref<Produto[]>([])
const selecionada = ref<string | null>(null)
const erro = ref('')
const carregando = ref(true)
const novaCategoria = ref('')
const editando = ref<{ produtoId: string | null } | null>(null)
const ferramenta = ref<'reajuste' | 'planilha' | null>(null)
const ok = ref('')
const editandoCategoria = reactive({ nome: '', ativo: true, temHorario: false, inicio: '06:00', fim: '11:00' })

const categoriaAtual = computed(() => categorias.value.find((c) => c.id === selecionada.value))
const produtosDaCategoria = computed(() =>
  produtos.value
    .filter((p) => p.categoria_id === selecionada.value)
    .sort((a, b) => a.ordem - b.ordem),
)

const gerandoPdf = ref(false)
async function imprimirCardapio(): Promise<void> {
  gerandoPdf.value = true
  erro.value = ''
  try {
    const url = URL.createObjectURL(await apiArquivo('/admin/cardapio.pdf'))
    const a = document.createElement('a')
    a.href = url
    a.download = 'cardapio.pdf'
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 60_000)
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    gerandoPdf.value = false
  }
}

function mensagem(e: unknown) {
  return e instanceof ErroApi ? e.message : 'Algo deu errado. Tente novamente.'
}

async function acao(fn: () => Promise<unknown>) {
  erro.value = ''
  try {
    await fn()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function carregar() {
  carregando.value = true
  await acao(async () => {
    const [c, p] = await Promise.all([
      api<Categoria[]>('/admin/categorias'),
      api<Produto[]>('/admin/produtos'),
    ])
    categorias.value = c
    produtos.value = p
    if (!selecionada.value || !c.some((x) => x.id === selecionada.value)) {
      selecionar(c[0]?.id ?? null)
    }
  })
  carregando.value = false
}

function selecionar(id: string | null) {
  selecionada.value = id
  const c = categorias.value.find((x) => x.id === id)
  if (c) {
    Object.assign(editandoCategoria, {
      nome: c.nome,
      ativo: c.ativo,
      temHorario: c.horario_disponivel !== null,
      inicio: c.horario_disponivel?.inicio ?? '06:00',
      fim: c.horario_disponivel?.fim ?? '11:00',
    })
  }
}

async function criarCategoria() {
  const nome = novaCategoria.value.trim()
  if (!nome) return
  await acao(async () => {
    const c = await api<Categoria>('/admin/categorias', { method: 'POST', json: { nome } })
    categorias.value.push({ ...c, total_produtos: 0 })
    novaCategoria.value = ''
    selecionar(c.id)
  })
}

async function salvarCategoria() {
  const c = categoriaAtual.value
  if (!c) return
  await acao(async () => {
    const atualizada = await api<Categoria>(`/admin/categorias/${c.id}`, {
      method: 'PATCH',
      json: {
        nome: editandoCategoria.nome,
        ativo: editandoCategoria.ativo,
        horario_disponivel: editandoCategoria.temHorario
          ? { inicio: editandoCategoria.inicio, fim: editandoCategoria.fim }
          : null,
      },
    })
    Object.assign(c, atualizada, { total_produtos: c.total_produtos })
  })
}

async function excluirCategoria() {
  const c = categoriaAtual.value
  if (!c || !confirm(`Excluir a categoria "${c.nome}"?`)) return
  await acao(async () => {
    await api(`/admin/categorias/${c.id}`, { method: 'DELETE' })
    categorias.value = categorias.value.filter((x) => x.id !== c.id)
    selecionar(categorias.value[0]?.id ?? null)
  })
}

async function ordenarCategorias(ids: string[]) {
  const anterior = categorias.value
  categorias.value = ids.map((id, i) => ({ ...anterior.find((c) => c.id === id)!, ordem: i }))
  await acao(() => api('/admin/categorias/ordem', { method: 'PUT', json: { ids } })).then(() => {
    if (erro.value) categorias.value = anterior
  })
}

async function ordenarProdutos(ids: string[]) {
  const anterior = produtos.value.map((p) => ({ ...p }))
  ids.forEach((id, i) => {
    const p = produtos.value.find((x) => x.id === id)
    if (p) p.ordem = i
  })
  await acao(() =>
    api('/admin/produtos/ordem', {
      method: 'PUT',
      json: { categoria_id: selecionada.value, ids },
    }),
  )
  if (erro.value) produtos.value = anterior
}

async function alternar(p: Produto, campo: 'disponivel' | 'destaque') {
  await acao(async () => {
    const atualizado = await api<Produto>(`/admin/produtos/${p.id}`, {
      method: 'PATCH',
      json: { [campo]: !p[campo] },
    })
    Object.assign(p, atualizado)
  })
}

function aoSalvar(p: ProdutoDetalhe) {
  const i = produtos.value.findIndex((x) => x.id === p.id)
  const antes = i >= 0 ? produtos.value[i] : null
  if (i >= 0) produtos.value[i] = p
  else produtos.value.push(p)
  if (!antes || antes.categoria_id !== p.categoria_id) recontar()
  if (editando.value) editando.value.produtoId = p.id
}

function aoExcluir(id: string) {
  produtos.value = produtos.value.filter((p) => p.id !== id)
  editando.value = null
  recontar()
}

async function duplicar(p: Produto) {
  ok.value = ''
  await acao(async () => {
    const copia = await api<ProdutoDetalhe>(`/admin/produtos/${p.id}/duplicar`, { method: 'POST' })
    produtos.value.push(copia)
    recontar()
    ok.value = 'Cópia criada como esgotada. Ajuste o nome e o preço e marque como disponível.'
    editando.value = { produtoId: copia.id }
  })
}

async function aoAplicarLote(n: number) {
  ferramenta.value = null
  await carregar()
  ok.value = `${n} ${n === 1 ? 'produto atualizado' : 'produtos atualizados'}.`
}

function recontar() {
  for (const c of categorias.value) {
    c.total_produtos = produtos.value.filter((p) => p.categoria_id === c.id).length
  }
}

onMounted(carregar)
</script>

<template>
  <p v-if="erro" class="erro" role="alert">{{ erro }}</p>
  <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
  <div class="ferramentas-cardapio">
    <button type="button" @click="ferramenta = 'reajuste'">Reajustar preços</button>
    <button type="button" @click="ferramenta = 'planilha'">Planilha (CSV)</button>
    <button type="button" :disabled="gerandoPdf" @click="imprimirCardapio">🖨 Cardápio em PDF</button>
  </div>
  <p v-if="carregando">Carregando…</p>
  <div v-else class="cardapio">
    <section class="categorias" aria-labelledby="titulo-categorias">
      <h2 id="titulo-categorias">Categorias</h2>
      <ListaOrdenavel :itens="categorias" :rotulo="(c) => c.nome" @reordenar="ordenarCategorias">
        <template #default="{ item }">
          <button
            type="button"
            class="categoria"
            :class="{ ativa: item.id === selecionada }"
            :aria-pressed="item.id === selecionada"
            @click="selecionar(item.id)"
          >
            <span>{{ item.nome }}</span>
            <small>
              {{ item.total_produtos }} {{ item.total_produtos === 1 ? 'produto' : 'produtos' }}
              <template v-if="!item.ativo"> · oculta</template>
              <template v-if="item.horario_disponivel">
                · {{ item.horario_disponivel.inicio }}–{{ item.horario_disponivel.fim }}
              </template>
            </small>
          </button>
        </template>
      </ListaOrdenavel>
      <form class="nova" @submit.prevent="criarCategoria">
        <input v-model="novaCategoria" placeholder="Nova categoria" aria-label="Nova categoria" />
        <button type="submit">Adicionar</button>
      </form>
    </section>

    <section v-if="categoriaAtual" class="produtos" aria-labelledby="titulo-produtos">
      <form class="dados-categoria" @submit.prevent="salvarCategoria">
        <h2 id="titulo-produtos">{{ categoriaAtual.nome }}</h2>
        <div class="linha">
          <label>Nome <input v-model="editandoCategoria.nome" required /></label>
          <label class="marca">
            <input v-model="editandoCategoria.ativo" type="checkbox" /> Visível no cardápio
          </label>
          <label class="marca">
            <input v-model="editandoCategoria.temHorario" type="checkbox" /> Só em um horário
          </label>
          <template v-if="editandoCategoria.temHorario">
            <label>De <input v-model="editandoCategoria.inicio" type="time" required /></label>
            <label>Até <input v-model="editandoCategoria.fim" type="time" required /></label>
          </template>
          <button type="submit">Salvar categoria</button>
          <button type="button" class="perigo" @click="excluirCategoria">Excluir</button>
        </div>
      </form>

      <div class="cabecalho-produtos">
        <h3>Produtos</h3>
        <button type="button" class="primario" @click="editando = { produtoId: null }">
          + Novo produto
        </button>
      </div>
      <p v-if="!produtosDaCategoria.length" class="suave">Nenhum produto nesta categoria.</p>
      <ListaOrdenavel
        :itens="produtosDaCategoria"
        :rotulo="(p) => p.nome"
        @reordenar="ordenarProdutos"
      >
        <template #default="{ item }">
          <div class="produto" :class="{ indisponivel: !item.disponivel }">
            <img
              v-if="item.foto_thumb_url"
              :src="item.foto_thumb_url"
              alt=""
              width="48"
              height="48"
            />
            <span v-else class="sem-foto" aria-hidden="true">🍽</span>
            <span class="nome">
              {{ item.nome }}
              <small>{{ formatarReais(item.preco) }}<template v-if="item.unidade === 'kg'">/kg</template></small>
              <small v-if="item.so_equipe">🔒 Só a equipe</small>
              <small v-if="item.preco_agendado && item.preco_agendado_em">
                🗓 {{ formatarReais(item.preco_agendado) }} em
                {{ item.preco_agendado_em.split('-').reverse().slice(0, 2).join('/') }}
              </small>
            </span>
            <button
              type="button"
              :aria-pressed="item.disponivel"
              :title="item.disponivel ? 'Marcar como esgotado' : 'Marcar como disponível'"
              @click="alternar(item, 'disponivel')"
            >
              {{ item.disponivel ? 'Disponível' : 'Esgotado' }}
              <small v-if="item.volta_em">até {{ formatarDataHora(item.volta_em) }}</small>
            </button>
            <button
              type="button"
              :aria-pressed="item.destaque"
              :aria-label="`Destaque: ${item.nome}`"
              @click="alternar(item, 'destaque')"
            >
              {{ item.destaque ? '★ Destaque' : '☆' }}
            </button>
            <button type="button" @click="editando = { produtoId: item.id }">Editar</button>
            <button type="button" :aria-label="`Duplicar: ${item.nome}`" @click="duplicar(item)">Duplicar</button>
          </div>
        </template>
      </ListaOrdenavel>
    </section>
    <p v-else class="suave">Crie uma categoria para começar o cardápio.</p>
  </div>

  <ProdutoEditor
    v-if="editando && selecionada"
    :key="editando.produtoId ?? 'novo'"
    :produto-id="editando.produtoId"
    :categoria-id="selecionada"
    :categorias="categorias"
    :produtos="produtos"
    @salvo="aoSalvar"
    @excluido="aoExcluir"
    @fechar="editando = null"
  />
  <ReajusteFolha
    v-if="ferramenta === 'reajuste'"
    :categorias="categorias"
    :categoria-id="selecionada"
    @aplicado="aoAplicarLote"
    @fechar="ferramenta = null"
  />
  <ImportarFolha
    v-if="ferramenta === 'planilha'"
    @aplicado="aoAplicarLote"
    @fechar="ferramenta = null"
  />
</template>

<style scoped>
.cardapio {
  display: grid;
  grid-template-columns: minmax(200px, 260px) 1fr;
  gap: 1.25rem;
  align-items: start;
}
.cardapio > * {
  min-width: 0;
}
@media (max-width: 760px) {
  .cardapio {
    grid-template-columns: 1fr;
  }
}
h2,
h3 {
  margin: 0 0 0.5rem;
}
.categoria {
  width: 100%;
  display: grid;
  text-align: left;
  border: none;
  background: transparent;
  color: var(--cor-texto);
  font-weight: 400;
  padding: 0.25rem 0.5rem;
}
.categoria.ativa {
  background: color-mix(in srgb, var(--cor-primaria) 14%, transparent);
  font-weight: 600;
  color: var(--cor-primaria-escura);
}
.categoria small,
.nome small {
  font-weight: 400;
  color: var(--cor-texto-suave);
}
.nova {
  display: flex;
  gap: 0.5rem;
  margin-top: 0.5rem;
}
.nova input {
  flex: 1;
  min-width: 0;
}
.dados-categoria {
  margin-bottom: 1rem;
}
.linha {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: end;
}
.linha label {
  display: grid;
  gap: 0.25rem;
}
.marca {
  display: flex !important;
  align-items: center;
  gap: 0.5rem;
  min-height: var(--toque-min);
}
.marca input {
  min-height: auto;
}
.cabecalho-produtos {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 0.5rem;
}
.produto {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-wrap: wrap;
}
.produto img,
.sem-foto {
  width: 48px;
  height: 48px;
  border-radius: 8px;
  object-fit: cover;
  display: grid;
  place-content: center;
  background: var(--cor-fundo-suave);
}
.nome {
  flex: 1;
  display: grid;
  min-width: 8rem;
}
.indisponivel .nome {
  color: var(--cor-texto-suave);
  text-decoration: line-through;
}
.perigo {
  color: var(--cor-erro);
}
.suave {
  color: var(--cor-texto-suave);
}
.ok {
  color: var(--cor-sucesso);
}
.ferramentas-cardapio {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-bottom: 1rem;
}
.erro {
  color: var(--cor-erro);
}
</style>
