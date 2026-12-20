<script setup lang="ts">
/**
 * Estoque com ficha técnica: insumos com saldo e mínimo, entrada de mercadoria,
 * perda e contagem, histórico, e quanto cada produto ou opção consome.
 * Produto cujo insumo acabou sai do cardápio sozinho e volta na reposição.
 */
import { computed, onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { formatarDataHora } from '@/shared/formato'
import type { Grupo, Produto } from './tipos'

interface Insumo {
  id: string
  nome: string
  unidade: string
  saldo: string
  estoque_minimo: string
  baixo: boolean
  ativo: boolean
  em_uso?: boolean
}
interface Movimento {
  id: string
  insumo: string
  unidade: string
  tipo: string
  quantidade: string
  saldo_apos: string
  motivo: string | null
  usuario: string | null
  criado_em: string
}
interface LinhaFicha {
  insumo_id: string
  nome?: string
  unidade?: string
  quantidade: string
}
type Alvo = { tipo: 'produto' | 'opcao'; id: string; nome: string; unidade?: string }

const UNIDADES: Record<string, string> = {
  un: 'unidade',
  kg: 'kg',
  g: 'grama',
  l: 'litro',
  ml: 'ml',
}
const TIPOS: Record<string, string> = {
  entrada: 'Entrada',
  perda: 'Perda',
  contagem: 'Contagem',
  baixa: 'Pedido',
  estorno: 'Cancelamento',
}

const aba = ref<'insumos' | 'fichas' | 'historico' | 'validades'>('insumos')
interface LoteVencendo {
  id: string
  insumo: string
  unidade: string
  codigo: string | null
  validade: string
  dias_para_vencer: number
  vencido: boolean
  saldo: string
}
const validades = ref<LoteVencendo[]>([])
const avisoDias = ref(3)
const movValidade = ref('')
const movLote = ref('')

async function carregarValidades(): Promise<void> {
  aba.value = 'validades'
  try {
    const r = await api<{ aviso_validade_dias: number; lotes: LoteVencendo[] }>('/admin/estoque/validades')
    validades.value = r.lotes
    avisoDias.value = r.aviso_validade_dias
  } catch (e) {
    erro.value = msg(e)
  }
}

async function salvarAvisoDias(): Promise<void> {
  try {
    await api('/admin/estoque/validades/config', {
      method: 'PUT',
      json: { aviso_validade_dias: avisoDias.value },
    })
    await carregarValidades()
  } catch (e) {
    erro.value = msg(e)
  }
}

async function descartar(l: LoteVencendo): Promise<void> {
  if (!window.confirm(`Jogar fora ${br(l.saldo)} de ${l.insumo}? Vira perda no estoque.`)) return
  try {
    await api(`/admin/estoque/lotes/${l.id}/descartar`, { method: 'POST' })
    ok.value = `✓ Lote de ${l.insumo} descartado.`
    await carregarValidades()
  } catch (e) {
    erro.value = msg(e)
  }
}

function quando(l: LoteVencendo): string {
  if (l.vencido) return `venceu há ${-l.dias_para_vencer} dia(s)`
  return l.dias_para_vencer === 0 ? 'vence hoje' : `vence em ${l.dias_para_vencer} dia(s)`
}
const insumos = ref<Insumo[]>([])
const produtos = ref<Produto[]>([])
const grupos = ref<Grupo[]>([])
const comFicha = ref<{ produtos: string[]; opcoes: string[] }>({ produtos: [], opcoes: [] })
const movimentos = ref<Movimento[]>([])
const erro = ref('')
const ok = ref('')
const ocupado = ref(false)

const novo = ref({ nome: '', unidade: 'un', estoque_minimo: '' })
const movendo = ref<{ insumo: Insumo; tipo: 'entrada' | 'perda' | 'contagem' } | null>(null)
const movQtd = ref('')
const movMotivo = ref('')

const alvo = ref<Alvo | null>(null)
const ficha = ref<LinhaFicha[]>([])

const baixos = computed(() => insumos.value.filter((i) => i.baixo))
const ativos = computed(() => insumos.value.filter((i) => i.ativo))

function msg(e: unknown, padrao = 'Não foi possível concluir.'): string {
  return e instanceof ErroApi ? e.message : padrao
}
/** "1,5" → "1.5" */
function numero(v: string): string | null {
  const t = String(v).trim().replace(',', '.')
  return /^\d+(\.\d{1,3})?$/.test(t) ? t : null
}
function br(v: string): string {
  return v.replace('.', ',')
}

async function carregar(): Promise<void> {
  try {
    const [i, p, g, f] = await Promise.all([
      api<Insumo[]>('/admin/estoque/insumos'),
      api<Produto[]>('/admin/produtos'),
      api<Grupo[]>('/admin/adicionais'),
      api<{ produtos: string[]; opcoes: string[] }>('/admin/estoque/fichas'),
    ])
    insumos.value = i
    produtos.value = p
    grupos.value = g
    comFicha.value = f
  } catch (e) {
    erro.value = msg(e, 'Não foi possível carregar o estoque.')
  }
}

async function carregarHistorico(): Promise<void> {
  aba.value = 'historico'
  try {
    movimentos.value = await api<Movimento[]>('/admin/estoque/movimentos?limite=200')
  } catch (e) {
    erro.value = msg(e)
  }
}

async function criar(): Promise<void> {
  const minimo = numero(novo.value.estoque_minimo || '0')
  if (novo.value.nome.trim().length < 2 || minimo === null) {
    erro.value = 'Informe o nome e o mínimo (ex.: 10 ou 1,5).'
    return
  }
  ocupado.value = true
  erro.value = ''
  try {
    await api('/admin/estoque/insumos', {
      method: 'POST',
      json: { nome: novo.value.nome, unidade: novo.value.unidade, estoque_minimo: minimo },
    })
    novo.value = { nome: '', unidade: novo.value.unidade, estoque_minimo: '' }
    await carregar()
  } catch (e) {
    erro.value = msg(e)
  } finally {
    ocupado.value = false
  }
}

async function alterar(i: Insumo, campos: Partial<Insumo>): Promise<void> {
  try {
    const r = await api<Insumo>(`/admin/estoque/insumos/${i.id}`, { method: 'PATCH', json: campos })
    Object.assign(i, r)
  } catch (e) {
    erro.value = msg(e)
  }
}

async function editarMinimo(i: Insumo): Promise<void> {
  const v = window.prompt(
    `Estoque mínimo de ${i.nome} (${UNIDADES[i.unidade]}):`,
    br(i.estoque_minimo),
  )
  if (v === null) return
  const n = numero(v)
  if (n === null) {
    erro.value = 'Valor inválido.'
    return
  }
  await alterar(i, { estoque_minimo: n })
}

async function excluir(i: Insumo): Promise<void> {
  if (!window.confirm(`Excluir ${i.nome}?`)) return
  try {
    await api(`/admin/estoque/insumos/${i.id}`, { method: 'DELETE' })
    await carregar()
  } catch (e) {
    erro.value = msg(e)
  }
}

function abrirMovimento(insumo: Insumo, tipo: 'entrada' | 'perda' | 'contagem'): void {
  movendo.value = { insumo, tipo }
  movQtd.value = ''
  movMotivo.value = ''
  movValidade.value = ''
  movLote.value = ''
  erro.value = ''
}

async function confirmarMovimento(): Promise<void> {
  if (!movendo.value) return
  const q = numero(movQtd.value)
  if (q === null) {
    erro.value = 'Informe a quantidade (ex.: 10 ou 2,5).'
    return
  }
  ocupado.value = true
  try {
    const r = await api<Insumo>(`/admin/estoque/insumos/${movendo.value.insumo.id}/movimentos`, {
      method: 'POST',
      json: {
        tipo: movendo.value.tipo,
        quantidade: q,
        motivo: movMotivo.value || null,
        ...(movendo.value.tipo === 'entrada' && movValidade.value
          ? { validade: movValidade.value, lote: movLote.value.trim() || null }
          : {}),
      },
    })
    Object.assign(movendo.value.insumo, r)
    ok.value = `✓ ${TIPOS[movendo.value.tipo]} registrada: ${r.nome} agora com ${br(r.saldo)}.`
    movendo.value = null
  } catch (e) {
    erro.value = msg(e)
  } finally {
    ocupado.value = false
  }
}

async function abrirFicha(a: Alvo): Promise<void> {
  alvo.value = a
  erro.value = ''
  ok.value = ''
  const caminho = a.tipo === 'produto' ? 'produtos' : 'opcoes'
  try {
    ficha.value = await api<LinhaFicha[]>(`/admin/estoque/${caminho}/${a.id}/ficha`)
  } catch (e) {
    erro.value = msg(e)
  }
}

function adicionarLinha(): void {
  const livre = ativos.value.find((i) => !ficha.value.some((l) => l.insumo_id === i.id))
  if (livre) ficha.value.push({ insumo_id: livre.id, quantidade: '1' })
}

async function salvarFicha(): Promise<void> {
  if (!alvo.value) return
  const linhas = ficha.value.map((l) => ({
    insumo_id: l.insumo_id,
    quantidade: numero(l.quantidade),
  }))
  if (linhas.some((l) => l.quantidade === null || Number(l.quantidade) <= 0)) {
    erro.value = 'Confira as quantidades da ficha (ex.: 1 ou 0,150).'
    return
  }
  ocupado.value = true
  erro.value = ''
  const caminho = alvo.value.tipo === 'produto' ? 'produtos' : 'opcoes'
  try {
    ficha.value = await api<LinhaFicha[]>(`/admin/estoque/${caminho}/${alvo.value.id}/ficha`, {
      method: 'PUT',
      json: linhas,
    })
    ok.value = `✓ Ficha de ${alvo.value.nome} salva.`
    await carregar()
  } catch (e) {
    erro.value = msg(e)
  } finally {
    ocupado.value = false
  }
}

function unidadeDe(id: string): string {
  return UNIDADES[insumos.value.find((i) => i.id === id)?.unidade ?? 'un']
}

onMounted(carregar)
</script>

<template>
  <section class="estoque">
    <h2>Estoque</h2>
    <p class="dica">
      Cadastre os insumos e diga quanto cada produto usa. Cada pedido baixa o estoque, o
      cancelamento devolve, e o produto sai do cardápio sozinho quando um insumo acaba. Produtos sem
      ficha técnica não mexem no estoque.
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">{{ ok }}</p>
    <p v-if="baixos.length" class="aviso" role="status">
      📦 Estoque baixo: {{ baixos.map((i) => `${i.nome} (${br(i.saldo)})`).join(', ') }}
    </p>

    <nav class="abas" aria-label="Seções do estoque">
      <button type="button" :class="{ ativa: aba === 'insumos' }" @click="aba = 'insumos'">
        Insumos
      </button>
      <button type="button" :class="{ ativa: aba === 'fichas' }" @click="aba = 'fichas'">
        Fichas técnicas
      </button>
      <button type="button" :class="{ ativa: aba === 'historico' }" @click="carregarHistorico">
        Histórico
      </button>
      <button type="button" :class="{ ativa: aba === 'validades' }" @click="carregarValidades">
        Validades
      </button>
    </nav>

    <template v-if="aba === 'validades'">
      <form class="novo" @submit.prevent="salvarAvisoDias">
        <label>
          Avisar com quantos dias de antecedência
          <input v-model.number="avisoDias" type="number" min="0" max="60" />
        </label>
        <button type="submit">Salvar</button>
      </form>
      <p v-if="!validades.length" class="dica">Nada vencido nem perto de vencer.</p>
      <table v-else class="tabela">
        <thead>
          <tr><th>Insumo</th><th>Lote</th><th>Saldo</th><th>Validade</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="l in validades" :key="l.id" :class="{ vencido: l.vencido }">
            <td>{{ l.insumo }}</td>
            <td>{{ l.codigo ?? '—' }}</td>
            <td>{{ br(l.saldo) }} {{ l.unidade }}</td>
            <td>{{ l.validade.split('-').reverse().join('/') }} · {{ quando(l) }}</td>
            <td><button type="button" @click="descartar(l)">Descartar</button></td>
          </tr>
        </tbody>
      </table>
    </template>

    <template v-else-if="aba === 'insumos'">
      <form class="novo" @submit.prevent="criar">
        <label>
          Insumo
          <input v-model="novo.nome" maxlength="80" placeholder="Ex.: Pão de hambúrguer" />
        </label>
        <label>
          Unidade
          <select v-model="novo.unidade">
            <option v-for="(n, u) in UNIDADES" :key="u" :value="u">{{ n }}</option>
          </select>
        </label>
        <label>
          Estoque mínimo
          <input v-model="novo.estoque_minimo" inputmode="decimal" placeholder="0" />
        </label>
        <button class="primario" type="submit" :disabled="ocupado">Adicionar</button>
      </form>

      <p v-if="!insumos.length" class="dica">Nenhum insumo cadastrado.</p>
      <table v-else class="tabela">
        <thead>
          <tr>
            <th>Insumo</th>
            <th>Saldo</th>
            <th>Mínimo</th>
            <th><span class="sr">Ações</span></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="i in insumos" :key="i.id" :class="{ baixo: i.baixo, inativo: !i.ativo }">
            <td>
              {{ i.nome }}
              <small v-if="!i.ativo"> (desativado)</small>
              <small v-else-if="i.baixo" class="selo">baixo</small>
            </td>
            <td>{{ br(i.saldo) }} {{ i.unidade }}</td>
            <td>
              <button type="button" class="link" @click="editarMinimo(i)">
                {{ br(i.estoque_minimo) }} {{ i.unidade }}
              </button>
            </td>
            <td class="acoes">
              <button type="button" @click="abrirMovimento(i, 'entrada')">+ Entrada</button>
              <button type="button" @click="abrirMovimento(i, 'perda')">Perda</button>
              <button type="button" @click="abrirMovimento(i, 'contagem')">Contagem</button>
              <button type="button" @click="alterar(i, { ativo: !i.ativo })">
                {{ i.ativo ? 'Desativar' : 'Ativar' }}
              </button>
              <button v-if="!i.em_uso" type="button" @click="excluir(i)">Excluir</button>
            </td>
          </tr>
        </tbody>
      </table>
    </template>

    <template v-else-if="aba === 'fichas'">
      <div class="fichas">
        <div class="lista-alvos">
          <h3>Produtos</h3>
          <ul>
            <li v-for="p in produtos" :key="p.id">
              <button
                type="button"
                :class="{ ativo: alvo?.id === p.id }"
                @click="abrirFicha({ tipo: 'produto', id: p.id, nome: p.nome, unidade: p.unidade })"
              >
                {{ p.nome }}
                <span v-if="comFicha.produtos.includes(p.id)" aria-label="tem ficha">✓</span>
                <small v-if="!p.disponivel"> · indisponível</small>
              </button>
            </li>
          </ul>
          <template v-for="g in grupos" :key="g.id">
            <h3>{{ g.nome }}</h3>
            <ul>
              <li v-for="o in g.opcoes" :key="o.id">
                <button
                  type="button"
                  :class="{ ativo: alvo?.id === o.id }"
                  @click="abrirFicha({ tipo: 'opcao', id: o.id, nome: o.nome })"
                >
                  {{ o.nome }}
                  <span v-if="comFicha.opcoes.includes(o.id)" aria-label="tem ficha">✓</span>
                </button>
              </li>
            </ul>
          </template>
        </div>

        <div v-if="alvo" class="editor">
          <h3>Ficha de {{ alvo.nome }}</h3>
          <p class="dica">
            Quanto sai do estoque
            {{
              alvo.tipo === 'opcao'
                ? 'por item com esta opção'
                : alvo.unidade === 'kg'
                  ? 'por kg vendido'
                  : 'por unidade vendida'
            }}.
          </p>
          <p v-if="!ativos.length" class="dica">Cadastre os insumos na aba Insumos.</p>
          <ul class="linhas">
            <li v-for="(l, n) in ficha" :key="n">
              <select v-model="l.insumo_id" :aria-label="`Insumo ${n + 1}`">
                <option v-for="i in ativos" :key="i.id" :value="i.id">{{ i.nome }}</option>
              </select>
              <input
                v-model="l.quantidade"
                inputmode="decimal"
                :aria-label="`Quantidade de insumo ${n + 1}`"
              />
              <span>{{ unidadeDe(l.insumo_id) }}</span>
              <button type="button" @click="ficha.splice(n, 1)">Remover</button>
            </li>
          </ul>
          <div class="acoes">
            <button type="button" :disabled="!ativos.length" @click="adicionarLinha">
              + Insumo
            </button>
            <button class="primario" type="button" :disabled="ocupado" @click="salvarFicha">
              Salvar ficha
            </button>
          </div>
        </div>
        <p v-else class="dica">Escolha um produto ou opção.</p>
      </div>
    </template>

    <template v-else>
      <p v-if="!movimentos.length" class="dica">Nenhum movimento ainda.</p>
      <table v-else class="tabela">
        <thead>
          <tr>
            <th>Quando</th>
            <th>Insumo</th>
            <th>Tipo</th>
            <th>Quantidade</th>
            <th>Saldo</th>
            <th>Motivo / por</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="m in movimentos" :key="m.id">
            <td>{{ formatarDataHora(m.criado_em) }}</td>
            <td>{{ m.insumo }}</td>
            <td>{{ TIPOS[m.tipo] ?? m.tipo }}</td>
            <td>{{ br(m.quantidade) }} {{ m.unidade }}</td>
            <td>{{ br(m.saldo_apos) }}</td>
            <td>{{ [m.motivo, m.usuario].filter(Boolean).join(' · ') }}</td>
          </tr>
        </tbody>
      </table>
    </template>

    <div v-if="movendo" class="fundo" @click.self="movendo = null">
      <form class="dialogo" role="dialog" aria-modal="true" @submit.prevent="confirmarMovimento">
        <h3>{{ TIPOS[movendo.tipo] }}: {{ movendo.insumo.nome }}</h3>
        <p class="dica">
          Saldo atual: {{ br(movendo.insumo.saldo) }} {{ movendo.insumo.unidade }}.
          <template v-if="movendo.tipo === 'contagem'"
            >Informe quanto há de fato; o saldo passa a ser esse.</template
          >
        </p>
        <label>
          {{ movendo.tipo === 'contagem' ? 'Quantidade contada' : 'Quantidade' }} ({{
            UNIDADES[movendo.insumo.unidade]
          }})
          <input v-model="movQtd" inputmode="decimal" autofocus />
        </label>
        <label>
          Motivo {{ movendo.tipo === 'perda' ? '' : '(opcional)' }}
          <input
            v-model="movMotivo"
            maxlength="200"
            :placeholder="
              movendo.tipo === 'entrada'
                ? 'Ex.: NF 1234, fornecedor'
                : movendo.tipo === 'perda'
                  ? 'Ex.: vencido, quebrou'
                  : ''
            "
          />
        </label>
        <template v-if="movendo.tipo === 'entrada'">
          <label>Validade (opcional, cria um lote) <input v-model="movValidade" type="date" /></label>
          <label>Número do lote (opcional) <input v-model="movLote" maxlength="30" /></label>
        </template>
        <div class="acoes">
          <button type="button" @click="movendo = null">Cancelar</button>
          <button class="primario" type="submit" :disabled="ocupado">Registrar</button>
        </div>
      </form>
    </div>
  </section>
</template>

<style scoped>
.abas {
  display: flex;
  gap: 0.5rem;
  margin: 1rem 0;
}
.abas button.ativa {
  border-color: var(--cor-primaria);
  font-weight: 600;
}
label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.novo {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: end;
  margin-bottom: 1rem;
}
.tabela {
  width: 100%;
  border-collapse: collapse;
}
.tabela th,
.tabela td {
  text-align: left;
  padding: 0.5rem;
  border-bottom: 1px solid var(--cor-borda);
  vertical-align: middle;
}
.tabela tr.baixo td:first-child {
  border-left: 4px solid var(--cor-aviso-borda);
}
.tabela tr.inativo {
  color: var(--cor-texto-suave);
}
.selo {
  background: var(--cor-aviso-fundo);
  color: var(--cor-aviso);
  border-radius: 999px;
  padding: 0 0.5rem;
  margin-left: 0.25rem;
}
.acoes {
  display: flex;
  flex-wrap: wrap;
  gap: 0.375rem;
}
.link {
  background: none;
  border: none;
  text-decoration: underline;
  cursor: pointer;
  padding: 0;
  min-height: 0;
}
.fichas {
  display: grid;
  grid-template-columns: minmax(200px, 280px) 1fr;
  gap: 1.5rem;
}
@media (max-width: 720px) {
  .fichas {
    grid-template-columns: 1fr;
  }
}
.lista-alvos ul {
  list-style: none;
  padding: 0;
  margin: 0 0 1rem;
}
.lista-alvos button {
  width: 100%;
  text-align: left;
  background: none;
  border: 1px solid transparent;
}
.lista-alvos button.ativo {
  border-color: var(--cor-primaria);
  font-weight: 600;
}
.linhas {
  list-style: none;
  padding: 0;
}
.linhas li {
  display: flex;
  gap: 0.5rem;
  align-items: center;
  margin-bottom: 0.5rem;
}
.linhas input {
  width: 6rem;
}
.fundo {
  position: fixed;
  inset: 0;
  background: rgb(0 0 0 / 45%);
  display: grid;
  place-items: center;
  z-index: 30;
}
.dialogo {
  background: var(--cor-fundo);
  border-radius: var(--raio);
  padding: 1.25rem;
  width: min(420px, 92vw);
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.sr {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}
.dica {
  color: var(--cor-texto-suave);
}
.aviso {
  background: var(--cor-aviso-fundo);
  color: var(--cor-aviso);
  padding: 0.5rem 0.75rem;
  border-radius: var(--raio);
}
.erro {
  color: var(--cor-erro);
}
.ok {
  color: var(--cor-sucesso);
}
</style>
