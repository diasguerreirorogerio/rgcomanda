<script setup lang="ts">
/** Criação/edição de produto: dados, foto, adicionais e sugestões. */
import { ALERGENOS } from '@/shared/alergenos'
import { computed, onMounted, reactive, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { paraDecimal, paraTexto } from '@/shared/dinheiro'
import { formatarReais } from '@/shared/formato'
import {
  descreverEscolhas,
  NOME_SETOR,
  type Categoria,
  type Grupo,
  type Produto,
  type ProdutoDetalhe,
  type Setor,
} from './tipos'

const props = defineProps<{
  produtoId: string | null
  categoriaId: string
  categorias: Categoria[]
  produtos: Produto[]
}>()
const emit = defineEmits<{ salvo: [p: ProdutoDetalhe]; excluido: [id: string]; fechar: [] }>()

const produto = ref<ProdutoDetalhe | null>(null)
const grupos = ref<Grupo[]>([])
const erro = ref('')
const salvando = ref(false)
const enviandoFoto = ref(false)
const form = reactive({
  nome: '',
  descricao: '',
  preco: '',
  categoria_id: props.categoriaId,
  unidade: 'un' as 'un' | 'kg',
  setor_preparo: 'cozinha' as Setor,
  codigo: '',
  disponivel: true,
  destaque: false,
  so_equipe: false,
  alergenos: [] as string[],
  validade_horas: '' as number | '',
  limite_dia: '' as number | '',
  serve_pessoas: '' as number | '',
  preco_agendado: '',
  preco_agendado_em: '',
  observacoes: '',
})
const gruposEscolhidos = ref<string[]>([])
const sugestoesEscolhidas = ref<string[]>([])
const candidatosSugestao = computed(() => props.produtos.filter((p) => p.id !== produto.value?.id))

function mensagem(e: unknown) {
  if (e instanceof ErroApi && e.codigo === 'validacao') {
    const campos = (e.detalhes?.campos ?? []) as { campo: string }[]
    if (campos.some((c) => c.campo.includes('observacoes_rapidas')))
      return 'Observações rápidas: use até 8, com até 40 letras cada.'
    return 'Confira os campos destacados.'
  }
  return e instanceof ErroApi ? e.message : 'Algo deu errado. Tente novamente.'
}

function preencher(p: ProdutoDetalhe) {
  produto.value = p
  Object.assign(form, {
    nome: p.nome,
    descricao: p.descricao ?? '',
    preco: paraTexto(p.preco),
    categoria_id: p.categoria_id,
    unidade: p.unidade,
    setor_preparo: p.setor_preparo,
    codigo: p.codigo ?? '',
    disponivel: p.disponivel,
    destaque: p.destaque,
    so_equipe: p.so_equipe ?? false,
    alergenos: [...(p.alergenos ?? [])],
    validade_horas: p.validade_horas ?? '',
    limite_dia: p.limite_dia ?? '',
    serve_pessoas: p.serve_pessoas ?? '',
    preco_agendado: p.preco_agendado ? paraTexto(p.preco_agendado) : '',
    preco_agendado_em: p.preco_agendado_em ?? '',
    observacoes: (p.observacoes_rapidas ?? []).join(', '),
  })
  gruposEscolhidos.value = [...p.grupo_ids]
  sugestoesEscolhidas.value = [...p.sugestao_ids]
}

onMounted(async () => {
  try {
    const [g, p] = await Promise.all([
      api<Grupo[]>('/admin/adicionais'),
      props.produtoId ? api<ProdutoDetalhe>(`/admin/produtos/${props.produtoId}`) : null,
    ])
    grupos.value = g
    if (p) preencher(p)
  } catch (e) {
    erro.value = mensagem(e)
  }
})

async function salvar() {
  erro.value = ''
  const preco = paraDecimal(form.preco)
  if (preco === null) {
    erro.value = 'Preço inválido. Use, por exemplo, 12,50.'
    return
  }
  const agendado = form.preco_agendado.trim() ? paraDecimal(form.preco_agendado) : null
  if (form.preco_agendado.trim() && agendado === null) {
    erro.value = 'Novo preço inválido. Use, por exemplo, 12,50.'
    return
  }
  if ((agendado === null) !== !form.preco_agendado_em) {
    erro.value = 'Para agendar, informe o novo preço e a data.'
    return
  }
  salvando.value = true
  try {
    const { observacoes, ...campos } = form
    const corpo = {
      ...campos,
      preco,
      descricao: form.descricao.trim() || null,
      codigo: form.codigo.trim() || null,
      validade_horas: form.validade_horas || null,
      limite_dia: form.limite_dia || null,
      serve_pessoas: form.serve_pessoas || null,
      preco_agendado: agendado,
      preco_agendado_em: form.preco_agendado_em || null,
      observacoes_rapidas: observacoes.split(',').map((o) => o.trim()).filter(Boolean),
    }
    let p = produto.value
      ? await api<ProdutoDetalhe>(`/admin/produtos/${produto.value.id}`, {
          method: 'PATCH',
          json: corpo,
        })
      : await api<ProdutoDetalhe>('/admin/produtos', { method: 'POST', json: corpo })
    if (!mesmaLista(p.grupo_ids, gruposEscolhidos.value)) {
      p = await api<ProdutoDetalhe>(`/admin/produtos/${p.id}/adicionais`, {
        method: 'PUT',
        json: { ids: gruposEscolhidos.value },
      })
    }
    if (!mesmaLista(p.sugestao_ids, sugestoesEscolhidas.value)) {
      p = await api<ProdutoDetalhe>(`/admin/produtos/${p.id}/sugestoes`, {
        method: 'PUT',
        json: { ids: sugestoesEscolhidas.value },
      })
    }
    preencher(p)
    emit('salvo', p)
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    salvando.value = false
  }
}

function mesmaLista(a: string[], b: string[]) {
  return a.length === b.length && a.every((v, i) => v === b[i])
}

/** Marca/desmarca mantendo a ordem em que a pessoa escolheu. */
function alternar(lista: string[], id: string, limite = Infinity) {
  const i = lista.indexOf(id)
  if (i >= 0) lista.splice(i, 1)
  else if (lista.length < limite) lista.push(id)
}

async function enviarFoto(evento: Event) {
  const input = evento.target as HTMLInputElement
  const arquivo = input.files?.[0]
  if (!arquivo || !produto.value) return
  if (arquivo.size > 5 * 1024 * 1024) {
    erro.value = 'A imagem deve ter no máximo 5 MB.'
    input.value = ''
    return
  }
  erro.value = ''
  enviandoFoto.value = true
  const dados = new FormData()
  dados.append('arquivo', arquivo)
  try {
    const p = await api<ProdutoDetalhe>(`/admin/produtos/${produto.value.id}/foto`, {
      method: 'POST',
      body: dados,
    })
    preencher(p)
    emit('salvo', p)
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    enviandoFoto.value = false
    input.value = ''
  }
}

async function removerFoto() {
  if (!produto.value) return
  const p = await api<ProdutoDetalhe>(`/admin/produtos/${produto.value.id}/foto`, {
    method: 'DELETE',
  })
  preencher(p)
  emit('salvo', p)
}

async function excluir() {
  if (!produto.value || !confirm(`Excluir "${produto.value.nome}" do cardápio?`)) return
  try {
    await api(`/admin/produtos/${produto.value.id}`, { method: 'DELETE' })
    emit('excluido', produto.value.id)
  } catch (e) {
    erro.value = mensagem(e)
  }
}
</script>

<template>
  <div class="fundo" @click.self="emit('fechar')">
    <section class="painel" role="dialog" aria-modal="true" aria-labelledby="titulo-produto">
      <header>
        <h2 id="titulo-produto">{{ produto ? 'Editar produto' : 'Novo produto' }}</h2>
        <button type="button" aria-label="Fechar" @click="emit('fechar')">✕</button>
      </header>

      <form @submit.prevent="salvar">
        <label>Nome <input v-model="form.nome" required maxlength="120" /></label>
        <label>
          Descrição
          <textarea v-model="form.descricao" rows="2" maxlength="1000" />
        </label>
        <div class="linha">
          <label>
            Preço (R$)
            <input v-model="form.preco" inputmode="decimal" placeholder="0,00" required />
          </label>
          <label>
            Unidade
            <select v-model="form.unidade">
              <option value="un">Unidade</option>
              <option value="kg">Quilo (kg)</option>
            </select>
          </label>
        </div>
        <div class="linha">
          <label>
            Categoria
            <select v-model="form.categoria_id">
              <option v-for="c in categorias" :key="c.id" :value="c.id">{{ c.nome }}</option>
            </select>
          </label>
          <label>
            Setor de preparo
            <select v-model="form.setor_preparo">
              <option v-for="(nome, s) in NOME_SETOR" :key="s" :value="s">{{ nome }}</option>
            </select>
          </label>
        </div>
        <label>
          Código interno (opcional)
          <input v-model="form.codigo" maxlength="30" />
        </label>
        <div class="linha marcas">
          <label class="marca"><input v-model="form.disponivel" type="checkbox" /> Disponível</label>
          <label class="marca"><input v-model="form.destaque" type="checkbox" /> Destaque</label>
          <label class="marca"><input v-model="form.so_equipe" type="checkbox" name="so-equipe" /> Só a equipe lança (não aparece para o cliente)</label>
        </div>

        <fieldset>
          <legend>Alérgenos e restrições (o cliente vê e filtra no cardápio)</legend>
          <label v-for="(nome, codigo) in ALERGENOS" :key="codigo" class="marca">
            <input v-model="form.alergenos" type="checkbox" :value="codigo" /> {{ nome }}
          </label>
        </fieldset>
        <label>
          Validade depois de pronto, em horas (para a etiqueta de produção)
          <input v-model.number="form.validade_horas" type="number" min="1" max="2160" placeholder="Ex.: 72" />
        </label>

        <label>
          Limite por dia (vazio: sem limite)
          <input v-model.number="form.limite_dia" type="number" min="1" max="99999" name="limite" placeholder="Ex.: 30" />
        </label>
        <label>
          Serve quantas pessoas (vazio: não mostra)
          <input v-model.number="form.serve_pessoas" type="number" min="1" max="50" name="serve" placeholder="Ex.: 2" />
        </label>
        <fieldset>
          <legend>Mudança de preço agendada (opcional)</legend>
          <div class="linha">
            <label>
              Novo preço (R$)
              <input v-model="form.preco_agendado" inputmode="decimal" name="preco-agendado" placeholder="0,00" />
            </label>
            <label>
              Começa em
              <input v-model="form.preco_agendado_em" type="date" name="preco-agendado-em" />
            </label>
          </div>
          <small>O preço muda sozinho no começo do dia. Apague os dois campos para cancelar.</small>
        </fieldset>
        <label>
          Observações rápidas, separadas por vírgula (até 8)
          <input v-model="form.observacoes" name="observacoes" maxlength="400" placeholder="Ex.: sem cebola, bem passado" />
        </label>

        <fieldset v-if="grupos.length">
          <legend>Adicionais (na ordem em que forem marcados)</legend>
          <label v-for="g in grupos" :key="g.id" class="marca">
            <input
              type="checkbox"
              :checked="gruposEscolhidos.includes(g.id)"
              @change="alternar(gruposEscolhidos, g.id)"
            />
            <span>
              <strong v-if="gruposEscolhidos.includes(g.id)" class="posicao">
                {{ gruposEscolhidos.indexOf(g.id) + 1 }}
              </strong>
              {{ g.nome }} <small>· {{ descreverEscolhas(g) }}</small>
            </span>
          </label>
        </fieldset>

        <fieldset v-if="candidatosSugestao.length">
          <legend>Leve também (até 10)</legend>
          <div class="sugestoes">
            <label v-for="p in candidatosSugestao" :key="p.id" class="marca">
              <input
                type="checkbox"
                :checked="sugestoesEscolhidas.includes(p.id)"
                @change="alternar(sugestoesEscolhidas, p.id, 10)"
              />
              {{ p.nome }} <small>{{ formatarReais(p.preco) }}</small>
            </label>
          </div>
        </fieldset>

        <p v-if="erro" class="erro" role="alert">{{ erro }}</p>
        <div class="acoes">
          <button v-if="produto" type="button" class="perigo" @click="excluir">Excluir</button>
          <button type="submit" class="primario" :disabled="salvando">
            {{ salvando ? 'Salvando…' : 'Salvar' }}
          </button>
        </div>
      </form>

      <section v-if="produto" class="foto">
        <h3>Foto</h3>
        <img
          v-if="produto.foto_url"
          :src="produto.foto_url"
          :alt="`Foto de ${produto.nome}`"
          width="200"
        />
        <p v-else class="suave">Sem foto.</p>
        <label class="botao">
          {{ enviandoFoto ? 'Enviando…' : produto.foto_url ? 'Trocar foto' : 'Enviar foto' }}
          <input
            type="file"
            accept="image/jpeg,image/png,image/webp"
            class="oculto"
            :disabled="enviandoFoto"
            @change="enviarFoto"
          />
        </label>
        <button v-if="produto.foto_url" type="button" @click="removerFoto">Remover foto</button>
        <p class="suave">JPEG, PNG ou WebP, até 5 MB.</p>
      </section>
      <p v-else class="suave">Salve o produto para enviar a foto.</p>
    </section>
  </div>
</template>

<style scoped>
.fundo {
  position: fixed;
  inset: 0;
  background: rgb(0 0 0 / 0.4);
  display: flex;
  justify-content: flex-end;
  z-index: 10;
}
.painel {
  width: min(560px, 100%);
  height: 100%;
  overflow-y: auto;
  background: var(--cor-fundo);
  padding: 1rem;
}
header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
form {
  display: grid;
  gap: 0.75rem;
}
label {
  display: grid;
  gap: 0.25rem;
}
.linha {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0.75rem;
}
.marca {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  min-height: var(--toque-min);
}
.marca input {
  min-height: auto;
  width: 1.25rem;
  height: 1.25rem;
}
textarea {
  font: inherit;
  padding: 0.5rem 0.75rem;
  border-radius: var(--raio);
  border: 1px solid var(--cor-borda-campo);
}
fieldset {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
}
.sugestoes {
  max-height: 200px;
  overflow-y: auto;
}
.posicao {
  display: inline-grid;
  place-content: center;
  width: 1.5rem;
  height: 1.5rem;
  border-radius: 50%;
  background: var(--cor-primaria);
  color: #fff;
  font-size: 0.8rem;
}
.acoes {
  display: flex;
  justify-content: flex-end;
  gap: 0.5rem;
}
.perigo {
  color: var(--cor-erro);
  margin-right: auto;
}
.foto {
  margin-top: 1.5rem;
  display: grid;
  gap: 0.5rem;
  justify-items: start;
}
.foto img {
  border-radius: var(--raio);
  height: auto;
}
.botao {
  display: inline-flex;
  align-items: center;
  cursor: pointer;
}
.botao:focus-within {
  outline: 3px solid var(--cor-primaria);
  outline-offset: 2px;
}
.oculto {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
}
.suave {
  color: var(--cor-texto-suave);
  margin: 0;
}
.erro {
  color: var(--cor-erro);
}
small {
  color: var(--cor-texto-suave);
}
</style>
