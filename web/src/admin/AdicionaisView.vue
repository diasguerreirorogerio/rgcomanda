<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import ListaOrdenavel from '@/shared/components/ListaOrdenavel.vue'
import { paraDecimal, paraTexto } from '@/shared/dinheiro'
import { formatarReais } from '@/shared/formato'
import { descreverEscolhas, type Grupo, type Opcao } from './tipos'

const grupos = ref<Grupo[]>([])
const erro = ref('')
const carregando = ref(true)
const novoGrupo = reactive({ nome: '', min_escolhas: 0, max_escolhas: 1 })
const novaOpcao = reactive<Record<string, { nome: string; preco: string }>>({})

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

function formOpcao(grupoId: string) {
  return (novaOpcao[grupoId] ??= { nome: '', preco: '' })
}

onMounted(async () => {
  await acao(async () => {
    grupos.value = await api<Grupo[]>('/admin/adicionais')
  })
  carregando.value = false
})

async function criarGrupo() {
  await acao(async () => {
    const g = await api<Grupo>('/admin/adicionais', { method: 'POST', json: { ...novoGrupo } })
    grupos.value.push(g)
    Object.assign(novoGrupo, { nome: '', min_escolhas: 0, max_escolhas: 1 })
  })
}

async function salvarGrupo(g: Grupo) {
  await acao(async () => {
    const atualizado = await api<Grupo>(`/admin/adicionais/${g.id}`, {
      method: 'PATCH',
      json: { nome: g.nome, min_escolhas: g.min_escolhas, max_escolhas: g.max_escolhas },
    })
    Object.assign(g, atualizado)
  })
}

async function excluirGrupo(g: Grupo) {
  const aviso = g.total_produtos
    ? ` Ele está em ${g.total_produtos} produto(s) e sairá deles.`
    : ''
  if (!confirm(`Excluir o grupo "${g.nome}"?${aviso}`)) return
  await acao(async () => {
    await api(`/admin/adicionais/${g.id}`, { method: 'DELETE' })
    grupos.value = grupos.value.filter((x) => x.id !== g.id)
  })
}

async function criarOpcao(g: Grupo) {
  const f = formOpcao(g.id)
  const preco = f.preco.trim() ? paraDecimal(f.preco) : '0.00'
  if (preco === null) {
    erro.value = 'Preço extra inválido. Use, por exemplo, 2,50.'
    return
  }
  await acao(async () => {
    const o = await api<Opcao>(`/admin/adicionais/${g.id}/opcoes`, {
      method: 'POST',
      json: { nome: f.nome, preco_extra: preco },
    })
    g.opcoes.push(o)
    Object.assign(f, { nome: '', preco: '' })
  })
}

async function atualizarOpcao(o: Opcao, dados: Partial<Opcao>) {
  await acao(async () => {
    Object.assign(o, await api<Opcao>(`/admin/adicionais/opcoes/${o.id}`, { method: 'PATCH', json: dados }))
  })
}

async function editarPreco(o: Opcao, texto: string) {
  const preco = paraDecimal(texto || '0')
  if (preco === null) {
    erro.value = 'Preço extra inválido. Use, por exemplo, 2,50.'
    return
  }
  if (preco !== o.preco_extra) await atualizarOpcao(o, { preco_extra: preco })
}

async function excluirOpcao(g: Grupo, o: Opcao) {
  await acao(async () => {
    await api(`/admin/adicionais/opcoes/${o.id}`, { method: 'DELETE' })
    g.opcoes = g.opcoes.filter((x) => x.id !== o.id)
  })
}

async function ordenarOpcoes(g: Grupo, ids: string[]) {
  const anterior = g.opcoes
  g.opcoes = ids.map((id) => anterior.find((o) => o.id === id)!)
  await acao(() => api(`/admin/adicionais/${g.id}/opcoes/ordem`, { method: 'PUT', json: { ids } }))
  if (erro.value) g.opcoes = anterior
}
</script>

<template>
  <h2>Adicionais</h2>
  <p class="suave">
    Grupos de escolhas que aparecem nos produtos, como "Ponto da carne" ou "Extras". Ligue os grupos
    aos produtos na tela do produto.
  </p>
  <p v-if="erro" class="erro" role="alert">{{ erro }}</p>
  <p v-if="carregando">Carregando…</p>

  <article v-for="g in grupos" :key="g.id" class="grupo">
    <form class="cabecalho" @submit.prevent="salvarGrupo(g)">
      <label>Nome <input v-model="g.nome" required /></label>
      <label>Mínimo <input v-model.number="g.min_escolhas" type="number" min="0" max="50" /></label>
      <label>Máximo <input v-model.number="g.max_escolhas" type="number" min="1" max="50" /></label>
      <button type="submit">Salvar</button>
      <button type="button" class="perigo" @click="excluirGrupo(g)">Excluir</button>
    </form>
    <p class="suave">
      {{ descreverEscolhas(g) }} · usado em {{ g.total_produtos }}
      {{ g.total_produtos === 1 ? 'produto' : 'produtos' }}
    </p>

    <ListaOrdenavel :itens="g.opcoes" :rotulo="(o) => o.nome" @reordenar="(ids) => ordenarOpcoes(g, ids)">
      <template #default="{ item }">
        <div class="opcao" :class="{ indisponivel: !item.disponivel }">
          <span class="nome">{{ item.nome }}</span>
          <label>
            <span class="sr">Preço extra de {{ item.nome }}</span>
            <input
              :value="paraTexto(item.preco_extra)"
              inputmode="decimal"
              class="preco"
              @change="editarPreco(item, ($event.target as HTMLInputElement).value)"
            />
          </label>
          <small>{{ item.preco_extra === '0.00' ? 'sem custo' : `+ ${formatarReais(item.preco_extra)}` }}</small>
          <button
            type="button"
            :aria-pressed="item.disponivel"
            @click="atualizarOpcao(item, { disponivel: !item.disponivel })"
          >
            {{ item.disponivel ? 'Disponível' : 'Esgotado' }}
          </button>
          <button type="button" :aria-label="`Excluir ${item.nome}`" @click="excluirOpcao(g, item)">
            ✕
          </button>
        </div>
      </template>
    </ListaOrdenavel>

    <form class="nova" @submit.prevent="criarOpcao(g)">
      <input v-model="formOpcao(g.id).nome" placeholder="Nova opção" aria-label="Nome da nova opção" required />
      <input
        v-model="formOpcao(g.id).preco"
        inputmode="decimal"
        placeholder="0,00"
        aria-label="Preço extra da nova opção"
        class="preco"
      />
      <button type="submit">Adicionar opção</button>
    </form>
  </article>

  <form class="grupo novo" @submit.prevent="criarGrupo">
    <h3>Novo grupo</h3>
    <div class="cabecalho">
      <label>Nome <input v-model="novoGrupo.nome" placeholder="Ex.: Extras" required /></label>
      <label>Mínimo <input v-model.number="novoGrupo.min_escolhas" type="number" min="0" max="50" /></label>
      <label>Máximo <input v-model.number="novoGrupo.max_escolhas" type="number" min="1" max="50" /></label>
      <button type="submit" class="primario">Criar grupo</button>
    </div>
    <p class="suave">{{ descreverEscolhas(novoGrupo) }}. Mínimo 1 ou mais torna o grupo obrigatório.</p>
  </form>
</template>

<style scoped>
.grupo {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 1rem;
  margin-bottom: 1rem;
}
.cabecalho,
.nova {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: end;
}
.cabecalho label {
  display: grid;
  gap: 0.25rem;
}
.cabecalho input[type='number'] {
  width: 5.5rem;
}
.nova {
  margin-top: 0.5rem;
}
.opcao {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-wrap: wrap;
}
.nome {
  flex: 1;
  min-width: 6rem;
}
.preco {
  width: 6.5rem;
}
.indisponivel .nome {
  color: var(--cor-texto-suave);
  text-decoration: line-through;
}
.sr {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}
.perigo {
  color: var(--cor-erro);
}
.suave {
  color: var(--cor-texto-suave);
}
.erro {
  color: var(--cor-erro);
}
h3 {
  margin-top: 0;
}
</style>
