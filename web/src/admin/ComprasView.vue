<script setup lang="ts">
/**
 * Compras: fornecedores, entrada de mercadoria (soma no estoque e cria a conta a
 * pagar), contas a pagar e sugestão de compra pelo consumo recente.
 */
import { computed, onMounted, reactive, ref } from 'vue'
import XmlNotaCard from './XmlNotaCard.vue'
import { api, apiArquivo } from '@/shared/api'
import { formatarDataHora, formatarReais } from '@/shared/formato'
import { hojeNoFuso, itensValidos, totalCompra, type ItemCompra } from './compras'
import { mensagem } from './integracoes/util'

interface Fornecedor {
  id: string
  nome: string
  documento: string | null
  telefone: string | null
  email: string | null
  observacao: string | null
  ativo: boolean
}
interface Insumo {
  id: string
  nome: string
  unidade: string
  ativo: boolean
  fornecedor_id: string | null
}
interface Conta {
  id: string
  descricao: string
  documento: string | null
  valor: string
  vencimento: string
  status: 'aberta' | 'paga' | 'cancelada'
  vencida: boolean
  pago_em: string | null
  forma_pagamento: string | null
  fornecedor: { id: string; nome: string } | null
}
interface Totais {
  em_aberto: string
  vencido: string
  proximos_7_dias: string
}
interface Sugestao {
  semanas: number
  dias: number
  custo_estimado: string
  itens: {
    insumo_id: string
    insumo: string
    unidade: string
    saldo: string
    consumo_dia: string
    dias_restantes: string | null
    sugerido: string
    custo_estimado: string | null
    fornecedor: string | null
  }[]
}

const aba = ref<'compra' | 'xml' | 'contas' | 'sugestao' | 'fornecedores'>('compra')
const erro = ref('')
const ok = ref('')
const fornecedores = ref<Fornecedor[]>([])
const insumos = ref<Insumo[]>([])
const ativos = computed(() => fornecedores.value.filter((f) => f.ativo))

const FORMAS: Record<string, string> = {
  dinheiro: 'Dinheiro',
  pix: 'Pix',
  boleto: 'Boleto',
  cartao: 'Cartão',
  transferencia: 'Transferência',
}

function limpar(): void {
  erro.value = ''
  ok.value = ''
}

async function carregarBase(): Promise<void> {
  try {
    const [f, i] = await Promise.all([
      api<Fornecedor[]>('/admin/fornecedores'),
      api<Insumo[]>('/admin/estoque/insumos'),
    ])
    fornecedores.value = f
    insumos.value = i.filter((x) => x.ativo)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

// --- Registrar compra --------------------------------------------------------------
const compra = reactive({
  fornecedor_id: '',
  documento: '',
  vencimento: hojeNoFuso(),
  pago: false,
  forma_pagamento: 'pix',
  observacao: '',
  itens: [{ insumo_id: '', quantidade: '', custo: '' }] as ItemCompra[],
})
const total = computed(() => totalCompra(compra.itens))
const enviandoCompra = ref(false)

function unidade(id: string): string {
  return insumos.value.find((i) => i.id === id)?.unidade ?? ''
}

async function registrarCompra(): Promise<void> {
  limpar()
  const { itens, erro: problema } = itensValidos(compra.itens)
  if (problema) {
    erro.value = problema
    return
  }
  enviandoCompra.value = true
  try {
    const r = await api<{ conta: Conta | null }>('/admin/compras', {
      method: 'POST',
      json: {
        fornecedor_id: compra.fornecedor_id || null,
        documento: compra.documento.trim() || null,
        itens,
        vencimento: compra.pago ? null : compra.vencimento,
        pago: compra.pago,
        forma_pagamento: compra.pago ? compra.forma_pagamento : null,
        observacao: compra.observacao.trim() || null,
      },
    })
    ok.value = r.conta
      ? `Entrada registrada no estoque e conta de ${formatarReais(r.conta.valor)} ${compra.pago ? 'lançada como paga' : 'criada em contas a pagar'}.`
      : 'Entrada registrada no estoque.'
    compra.itens = [{ insumo_id: '', quantidade: '', custo: '' }]
    compra.documento = ''
    compra.observacao = ''
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    enviandoCompra.value = false
  }
}

// --- Contas a pagar ------------------------------------------------------------------
const filtro = ref<'aberta' | 'vencidas' | 'paga' | 'cancelada' | ''>('aberta')
const contas = ref<Conta[]>([])
const totais = ref<Totais | null>(null)
const nova = reactive({ descricao: '', fornecedor_id: '', valor: '', vencimento: hojeNoFuso(), documento: '' })
const formaPagar = ref('pix')

async function carregarContas(): Promise<void> {
  try {
    const q = filtro.value ? `?status=${filtro.value}` : ''
    const r = await api<{ contas: Conta[]; totais: Totais }>(`/admin/contas-pagar${q}`)
    contas.value = r.contas
    totais.value = r.totais
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function criarConta(): Promise<void> {
  limpar()
  try {
    await api('/admin/contas-pagar', {
      method: 'POST',
      json: {
        descricao: nova.descricao.trim(),
        fornecedor_id: nova.fornecedor_id || null,
        valor: nova.valor.replace(',', '.'),
        vencimento: nova.vencimento,
        documento: nova.documento.trim() || null,
      },
    })
    ok.value = 'Conta lançada.'
    Object.assign(nova, { descricao: '', valor: '', documento: '' })
    await carregarContas()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function pagar(c: Conta): Promise<void> {
  limpar()
  try {
    await api(`/admin/contas-pagar/${c.id}/pagar`, {
      method: 'POST',
      json: { forma_pagamento: formaPagar.value },
    })
    ok.value = `${c.descricao} marcada como paga.`
    await carregarContas()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function cancelar(c: Conta): Promise<void> {
  if (!confirm(`Cancelar a conta “${c.descricao}”? O estoque já lançado não muda.`)) return
  limpar()
  try {
    await api(`/admin/contas-pagar/${c.id}/cancelar`, { method: 'POST' })
    await carregarContas()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function dataCurta(d: string): string {
  const [a, m, dia] = d.split('-')
  return `${dia}/${m}/${a}`
}

// --- Sugestão ---------------------------------------------------------------------
const semanas = ref(4)
const cobertura = ref(7)
const sugestao = ref<Sugestao | null>(null)

async function carregarSugestao(): Promise<void> {
  limpar()
  try {
    sugestao.value = await api<Sugestao>(
      `/admin/estoque/sugestao-compra?semanas=${semanas.value}&dias=${cobertura.value}`,
    )
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function baixarSugestao(): Promise<void> {
  try {
    const blob = await apiArquivo(
      `/admin/estoque/sugestao-compra.csv?semanas=${semanas.value}&dias=${cobertura.value}`,
    )
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'sugestao-de-compra.csv'
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 60_000)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function usarSugestao(): void {
  if (!sugestao.value) return
  compra.itens = sugestao.value.itens.map((i) => ({
    insumo_id: i.insumo_id,
    quantidade: i.sugerido,
    custo: i.custo_estimado ?? '',
  }))
  aba.value = 'compra'
}

// --- Fornecedores -----------------------------------------------------------------
const vazio = { id: '', nome: '', documento: '', telefone: '', email: '', observacao: '', ativo: true }
const editando = reactive({ ...vazio })

function editar(f: Fornecedor | null): void {
  Object.assign(editando, f ? { ...vazio, ...f, documento: f.documento ?? '', telefone: f.telefone ?? '', email: f.email ?? '', observacao: f.observacao ?? '' } : vazio)
}

async function salvarFornecedor(): Promise<void> {
  limpar()
  const dados = {
    nome: editando.nome,
    documento: editando.documento.trim() || null,
    telefone: editando.telefone.trim() || null,
    email: editando.email.trim() || null,
    observacao: editando.observacao.trim() || null,
    ativo: editando.ativo,
  }
  try {
    if (editando.id) {
      await api(`/admin/fornecedores/${editando.id}`, { method: 'PUT', json: dados })
    } else {
      await api('/admin/fornecedores', { method: 'POST', json: dados })
    }
    ok.value = 'Fornecedor salvo.'
    editar(null)
    await carregarBase()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function trocar(nova: typeof aba.value): void {
  aba.value = nova
  limpar()
  if (nova === 'contas') void carregarContas()
  if (nova === 'sugestao' && !sugestao.value) void carregarSugestao()
}

function notaImportada(msg: string): void {
  ok.value = msg
  void carregarBase()
}

onMounted(carregarBase)
</script>

<template>
  <section class="admin-cartoes">
    <h2>Compras</h2>
    <nav class="abas" aria-label="Partes de compras">
      <button type="button" :class="{ ativa: aba === 'compra' }" @click="trocar('compra')">Registrar compra</button>
      <button type="button" :class="{ ativa: aba === 'xml' }" @click="trocar('xml')">Importar XML</button>
      <button type="button" :class="{ ativa: aba === 'contas' }" @click="trocar('contas')">Contas a pagar</button>
      <button type="button" :class="{ ativa: aba === 'sugestao' }" @click="trocar('sugestao')">Sugestão de compra</button>
      <button type="button" :class="{ ativa: aba === 'fornecedores' }" @click="trocar('fornecedores')">Fornecedores</button>
    </nav>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>

    <XmlNotaCard v-if="aba === 'xml'" :insumos="insumos" @importada="notaImportada" />

    <form v-if="aba === 'compra'" class="cartao" @submit.prevent="registrarCompra">
      <h3>Entrada de mercadoria</h3>
      <p class="dica">Os insumos entram no estoque e, com valor, a compra vira uma conta a pagar.</p>
      <div class="campos">
        <label>
          Fornecedor
          <select v-model="compra.fornecedor_id">
            <option value="">Sem fornecedor</option>
            <option v-for="f in ativos" :key="f.id" :value="f.id">{{ f.nome }}</option>
          </select>
        </label>
        <label>Nota ou documento <input v-model="compra.documento" maxlength="60" /></label>
      </div>
      <table class="tabela">
        <thead>
          <tr><th>Insumo</th><th>Quantidade</th><th>Custo total (R$)</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="(item, n) in compra.itens" :key="n">
            <td>
              <select v-model="item.insumo_id" :aria-label="`Insumo da linha ${n + 1}`">
                <option value="">Escolha…</option>
                <option v-for="i in insumos" :key="i.id" :value="i.id">{{ i.nome }}</option>
              </select>
            </td>
            <td>
              <input v-model="item.quantidade" inputmode="decimal" :aria-label="`Quantidade da linha ${n + 1}`" />
              {{ unidade(item.insumo_id) }}
            </td>
            <td><input v-model="item.custo" inputmode="decimal" :aria-label="`Custo da linha ${n + 1}`" /></td>
            <td>
              <button v-if="compra.itens.length > 1" type="button" class="link" @click="compra.itens.splice(n, 1)">
                Tirar
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <button type="button" class="link" @click="compra.itens.push({ insumo_id: '', quantidade: '', custo: '' })">
        + Outro insumo
      </button>
      <p><strong>Total: {{ formatarReais(total.toFixed(2)) }}</strong></p>
      <div class="campos">
        <label class="linha"><input v-model="compra.pago" type="checkbox" /> Já foi paga</label>
        <label v-if="compra.pago">
          Forma
          <select v-model="compra.forma_pagamento">
            <option v-for="(nome, k) in FORMAS" :key="k" :value="k">{{ nome }}</option>
          </select>
        </label>
        <label v-else>Vencimento <input v-model="compra.vencimento" type="date" /></label>
        <label>Observação <input v-model="compra.observacao" maxlength="200" /></label>
      </div>
      <button type="submit" class="primario" :disabled="enviandoCompra">Registrar entrada</button>
    </form>

    <div v-else-if="aba === 'contas'" class="cartao">
      <h3>Contas a pagar</h3>
      <div v-if="totais" class="totais">
        <span>Em aberto: <strong>{{ formatarReais(totais.em_aberto) }}</strong></span>
        <span>Vencido: <strong>{{ formatarReais(totais.vencido) }}</strong></span>
        <span>Próximos 7 dias: <strong>{{ formatarReais(totais.proximos_7_dias) }}</strong></span>
      </div>
      <div class="campos">
        <label>
          Mostrar
          <select v-model="filtro" @change="carregarContas">
            <option value="aberta">Em aberto</option>
            <option value="vencidas">Vencidas</option>
            <option value="paga">Pagas</option>
            <option value="cancelada">Canceladas</option>
            <option value="">Todas</option>
          </select>
        </label>
        <label>
          Pagar com
          <select v-model="formaPagar">
            <option v-for="(nome, k) in FORMAS" :key="k" :value="k">{{ nome }}</option>
          </select>
        </label>
      </div>
      <p v-if="!contas.length" class="dica">Nenhuma conta aqui.</p>
      <table v-else class="tabela">
        <thead>
          <tr><th>Vencimento</th><th>Descrição</th><th>Fornecedor</th><th>Valor</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="c in contas" :key="c.id" :class="{ vencida: c.vencida }">
            <td>{{ dataCurta(c.vencimento) }}<small v-if="c.vencida"> · vencida</small></td>
            <td>{{ c.descricao }}<small v-if="c.documento"> · {{ c.documento }}</small></td>
            <td>{{ c.fornecedor?.nome ?? '—' }}</td>
            <td>{{ formatarReais(c.valor) }}</td>
            <td>
              <template v-if="c.status === 'aberta'">
                <button type="button" @click="pagar(c)">Pagar</button>
                <button type="button" class="link" @click="cancelar(c)">Cancelar</button>
              </template>
              <small v-else-if="c.status === 'paga'">
                Paga {{ c.pago_em ? formatarDataHora(c.pago_em) : '' }} · {{ FORMAS[c.forma_pagamento ?? ''] ?? c.forma_pagamento }}
              </small>
              <small v-else>Cancelada</small>
            </td>
          </tr>
        </tbody>
      </table>
      <form @submit.prevent="criarConta">
        <h4>Lançar outra conta</h4>
        <div class="campos">
          <label>Descrição <input v-model="nova.descricao" required maxlength="120" /></label>
          <label>
            Fornecedor
            <select v-model="nova.fornecedor_id">
              <option value="">Sem fornecedor</option>
              <option v-for="f in ativos" :key="f.id" :value="f.id">{{ f.nome }}</option>
            </select>
          </label>
          <label>Valor (R$) <input v-model="nova.valor" inputmode="decimal" required /></label>
          <label>Vencimento <input v-model="nova.vencimento" type="date" required /></label>
          <label>Documento <input v-model="nova.documento" maxlength="60" /></label>
        </div>
        <button type="submit" class="primario">Lançar conta</button>
      </form>
    </div>

    <div v-else-if="aba === 'sugestao'" class="cartao">
      <h3>Sugestão de compra</h3>
      <p class="dica">Calculada pelo consumo do estoque nas últimas semanas, para durar os dias escolhidos.</p>
      <div class="campos">
        <label>
          Olhar as últimas
          <select v-model.number="semanas" @change="carregarSugestao">
            <option :value="2">2 semanas</option>
            <option :value="4">4 semanas</option>
            <option :value="8">8 semanas</option>
          </select>
        </label>
        <label>
          Comprar para
          <select v-model.number="cobertura" @change="carregarSugestao">
            <option :value="3">3 dias</option>
            <option :value="7">7 dias</option>
            <option :value="14">14 dias</option>
            <option :value="30">30 dias</option>
          </select>
        </label>
      </div>
      <template v-if="sugestao">
        <p v-if="!sugestao.itens.length" class="dica">Nada para repor agora.</p>
        <template v-else>
          <table class="tabela">
            <thead>
              <tr><th>Insumo</th><th>Saldo</th><th>Consumo por dia</th><th>Dura</th><th>Comprar</th><th>Custo estimado</th></tr>
            </thead>
            <tbody>
              <tr v-for="i in sugestao.itens" :key="i.insumo_id">
                <td>{{ i.insumo }}<small v-if="i.fornecedor"> · {{ i.fornecedor }}</small></td>
                <td>{{ i.saldo }} {{ i.unidade }}</td>
                <td>{{ i.consumo_dia }} {{ i.unidade }}</td>
                <td>{{ i.dias_restantes === null ? '—' : `${i.dias_restantes} dias` }}</td>
                <td><strong>{{ i.sugerido }} {{ i.unidade }}</strong></td>
                <td>{{ i.custo_estimado ? formatarReais(i.custo_estimado) : '—' }}</td>
              </tr>
            </tbody>
          </table>
          <p><strong>Custo estimado: {{ formatarReais(sugestao.custo_estimado) }}</strong></p>
          <div class="linha">
            <button type="button" class="primario" @click="usarSugestao">Usar na entrada de mercadoria</button>
            <button type="button" @click="baixarSugestao">Baixar CSV</button>
          </div>
        </template>
      </template>
    </div>

    <div v-else class="cartao">
      <h3>Fornecedores</h3>
      <table v-if="fornecedores.length" class="tabela">
        <thead>
          <tr><th>Nome</th><th>Telefone</th><th>E-mail</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="f in fornecedores" :key="f.id" :class="{ inativo: !f.ativo }">
            <td>{{ f.nome }}<small v-if="!f.ativo"> · inativo</small></td>
            <td>{{ f.telefone ?? '—' }}</td>
            <td>{{ f.email ?? '—' }}</td>
            <td><button type="button" class="link" @click="editar(f)">Editar</button></td>
          </tr>
        </tbody>
      </table>
      <form @submit.prevent="salvarFornecedor">
        <h4>{{ editando.id ? `Editar ${editando.nome}` : 'Novo fornecedor' }}</h4>
        <div class="campos">
          <label>Nome <input v-model="editando.nome" required maxlength="80" /></label>
          <label>CNPJ ou CPF <input v-model="editando.documento" inputmode="numeric" /></label>
          <label>Telefone <input v-model="editando.telefone" inputmode="tel" /></label>
          <label>E-mail <input v-model="editando.email" type="email" /></label>
          <label>Observação <input v-model="editando.observacao" maxlength="200" /></label>
          <label class="linha"><input v-model="editando.ativo" type="checkbox" /> Ativo</label>
        </div>
        <div class="linha">
          <button type="submit" class="primario">Salvar</button>
          <button v-if="editando.id" type="button" class="link" @click="editar(null)">Cancelar edição</button>
        </div>
      </form>
    </div>
  </section>
</template>

<style scoped>
.abas {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-bottom: 1rem;
}
.abas button {
  min-height: var(--toque-min);
}
.abas .ativa {
  font-weight: 600;
  background: var(--cor-fundo-suave);
}
.totais {
  display: flex;
  flex-wrap: wrap;
  gap: 1rem;
  margin-bottom: 0.75rem;
}
.vencida td:first-child {
  color: var(--cor-erro);
}
.inativo {
  opacity: 0.6;
}
small {
  color: var(--cor-texto-suave);
}
</style>
