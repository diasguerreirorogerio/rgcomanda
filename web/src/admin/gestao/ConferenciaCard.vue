<script setup lang="ts">
/** Conferência de cartões e repasses: previsto (vendas − taxa, no prazo) × recebido. */
import { computed, onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { paraDecimal, paraTexto } from '@/shared/dinheiro'
import { formatarReais } from '@/shared/formato'
import { baixarCsv, diasAtras, isoLocal, lerArquivo, mensagem, situacaoRepasse } from './util'

type Origem = 'credito' | 'debito' | 'voucher' | 'cartao_online' | 'ifood' | 'app_delivery'
interface Taxa {
  taxa_pct: string
  prazo_dias: number
  nome: string
}
interface Linha {
  data: string
  origem: Origem
  origem_nome: string
  vendas: number
  bruto: string
  taxa: string
  liquido_previsto: string
  recebido: string
  diferenca: string
  confere: boolean
}
interface Conferencia {
  linhas: Linha[]
  totais: { origem: Origem; origem_nome: string; bruto: string; taxa: string; liquido_previsto: string; recebido: string; diferenca: string }[]
  divergencias: number
  repasses: { id: string; data: string; origem: Origem; origem_nome: string; valor: string; descricao: string | null }[]
}

const de = ref(diasAtras(29))
const ate = ref(isoLocal(new Date()))
const dados = ref<Conferencia | null>(null)
const taxas = ref<Record<Origem, Taxa> | null>(null)
const taxaTexto = ref<Record<string, string>>({})
const editandoTaxas = ref(false)
const erro = ref('')
const ok = ref('')
const novo = ref({ data: isoLocal(new Date()), origem: 'credito' as Origem, valor: '', descricao: '' })
const origemCsv = ref<Origem | ''>('')
const q = computed(() => `de=${de.value}&ate=${ate.value}`)
const ORIGENS = computed(() => Object.entries(taxas.value ?? {}) as [Origem, Taxa][])

async function carregar(): Promise<void> {
  erro.value = ''
  try {
    const [d, t] = await Promise.all([
      api<Conferencia>(`/admin/conferencia?${q.value}`),
      api<Record<Origem, Taxa>>('/admin/conferencia/taxas'),
    ])
    dados.value = d
    taxas.value = t
    taxaTexto.value = Object.fromEntries(Object.entries(t).map(([o, v]) => [o, paraTexto(v.taxa_pct)]))
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function salvarTaxas(): Promise<void> {
  if (!taxas.value) return
  erro.value = ''
  const corpo: Record<string, { taxa_pct: string; prazo_dias: number }> = {}
  for (const [o, t] of ORIGENS.value) {
    const v = paraDecimal(taxaTexto.value[o] || '0')
    if (v === null) {
      erro.value = `Taxa inválida em ${t.nome}.`
      return
    }
    corpo[o] = { taxa_pct: v, prazo_dias: t.prazo_dias }
  }
  try {
    taxas.value = await api<Record<Origem, Taxa>>('/admin/conferencia/taxas', { method: 'PUT', json: corpo })
    editandoTaxas.value = false
    ok.value = 'Taxas salvas.'
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function lancar(): Promise<void> {
  erro.value = ''
  const valor = paraDecimal(novo.value.valor.replace(/^-/, ''))
  if (valor === null) {
    erro.value = 'Valor inválido.'
    return
  }
  try {
    await api('/admin/conferencia/repasses', {
      method: 'POST',
      json: {
        data: novo.value.data,
        origem: novo.value.origem,
        valor: novo.value.valor.trim().startsWith('-') ? `-${valor}` : valor,
        descricao: novo.value.descricao || null,
      },
    })
    novo.value.valor = ''
    novo.value.descricao = ''
    ok.value = 'Repasse lançado.'
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function importar(ev: Event): Promise<void> {
  const arq = (ev.target as HTMLInputElement).files?.[0]
  if (!arq) return
  erro.value = ''
  try {
    const csv = await lerArquivo(arq)
    const r = await api<{ importados: number }>('/admin/conferencia/repasses/csv', {
      method: 'POST',
      json: { csv, origem: origemCsv.value || null },
    })
    ok.value = `${r.importados} repasse(s) importado(s).`
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    ;(ev.target as HTMLInputElement).value = ''
  }
}

async function apagar(id: string): Promise<void> {
  try {
    await api(`/admin/conferencia/repasses/${id}`, { method: 'DELETE' })
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function csv(): Promise<void> {
  try {
    await baixarCsv(`/admin/conferencia.csv?${q.value}`, `rgcomanda-conferencia-${de.value}-a-${ate.value}.csv`)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

onMounted(carregar)
</script>

<template>
  <section class="bloco">
    <h3>Conferência de cartões e repasses</h3>
    <p class="dica">
      O previsto é o que foi vendido menos a taxa, na data em que deveria cair (pelo prazo). Lance o que
      caiu na conta, à mão ou pelo CSV do extrato.
    </p>
    <form class="filtro" @submit.prevent="carregar">
      <label>Repasses de <input v-model="de" type="date" required /></label>
      <label>até <input v-model="ate" type="date" required /></label>
      <button type="submit" class="primario">Ver</button>
      <button type="button" @click="csv">Baixar CSV</button>
      <button type="button" @click="editandoTaxas = !editandoTaxas">Taxas e prazos</button>
    </form>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>

    <form v-if="editandoTaxas && taxas" class="taxas" @submit.prevent="salvarTaxas">
      <div v-for="[o, t] in ORIGENS" :key="o" class="taxa">
        <strong>{{ t.nome }}</strong>
        <label>Taxa (%) <input v-model="taxaTexto[o]" inputmode="decimal" /></label>
        <label>Cai em (dias) <input v-model.number="t.prazo_dias" type="number" min="0" max="120" /></label>
      </div>
      <button type="submit" class="primario">Salvar taxas</button>
    </form>

    <template v-if="dados">
      <p v-if="dados.divergencias" class="aviso" role="status">
        {{ dados.divergencias }} dia(s) com diferença entre o previsto e o recebido.
      </p>
      <table v-if="dados.totais.length">
        <thead>
          <tr>
            <th>Forma</th><th class="num">Vendido</th><th class="num">Taxa</th>
            <th class="num">Previsto</th><th class="num">Recebido</th><th class="num">Diferença</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="t in dados.totais" :key="t.origem">
            <td>{{ t.origem_nome }}</td>
            <td class="num">{{ formatarReais(t.bruto) }}</td>
            <td class="num">{{ formatarReais(t.taxa) }}</td>
            <td class="num">{{ formatarReais(t.liquido_previsto) }}</td>
            <td class="num">{{ formatarReais(t.recebido) }}</td>
            <td class="num">{{ formatarReais(t.diferenca) }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="vazio">Nada previsto nem recebido no período.</p>

      <details v-if="dados.linhas.length">
        <summary>Dia a dia</summary>
        <div class="rolagem">
          <table>
            <thead>
              <tr>
                <th>Data</th><th>Forma</th><th class="num">Vendas</th><th class="num">Previsto</th>
                <th class="num">Recebido</th><th>Situação</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="l in dados.linhas" :key="`${l.data}-${l.origem}`">
                <td>{{ l.data.split('-').reverse().join('/') }}</td>
                <td>{{ l.origem_nome }}</td>
                <td class="num">{{ l.vendas }}</td>
                <td class="num">{{ formatarReais(l.liquido_previsto) }}</td>
                <td class="num">{{ formatarReais(l.recebido) }}</td>
                <td :class="situacaoRepasse(l.diferenca, l.confere)">
                  <template v-if="l.confere">✓ Confere</template>
                  <template v-else-if="Number(l.diferenca) < 0">Faltam {{ formatarReais(l.diferenca.slice(1)) }}</template>
                  <template v-else>Sobram {{ formatarReais(l.diferenca) }}</template>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </details>

      <h4>Lançar o que caiu na conta</h4>
      <form class="filtro" @submit.prevent="lancar">
        <label>Data <input v-model="novo.data" type="date" required /></label>
        <label>
          Forma
          <select v-model="novo.origem">
            <option v-for="[o, t] in ORIGENS" :key="o" :value="o">{{ t.nome }}</option>
          </select>
        </label>
        <label>Valor (R$) <input v-model="novo.valor" inputmode="decimal" required /></label>
        <label>Descrição <input v-model="novo.descricao" maxlength="120" /></label>
        <button type="submit" class="primario">Lançar</button>
      </form>
      <div class="filtro">
        <label>
          Forma das linhas sem forma
          <select v-model="origemCsv">
            <option value="">(o CSV informa)</option>
            <option v-for="[o, t] in ORIGENS" :key="o" :value="o">{{ t.nome }}</option>
          </select>
        </label>
        <label class="arquivo">
          Importar CSV (data; valor; forma; descrição)
          <input type="file" accept=".csv,text/csv,text/plain" @change="importar" />
        </label>
      </div>
      <ul v-if="dados.repasses.length" class="repasses">
        <li v-for="r in dados.repasses" :key="r.id">
          {{ r.data.split('-').reverse().join('/') }} · {{ r.origem_nome }} · {{ formatarReais(r.valor) }}
          <small v-if="r.descricao">{{ r.descricao }}</small>
          <button type="button" class="link" @click="apagar(r.id)">apagar</button>
        </li>
      </ul>
    </template>
  </section>
</template>

<style scoped>
.taxas {
  display: grid;
  gap: 0.5rem;
  margin: 0.75rem 0;
}
.taxa {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  align-items: flex-end;
}
.taxa strong {
  min-width: 8rem;
}
.falta {
  color: var(--cor-erro);
}
.sobra {
  color: var(--cor-aviso-texto, #8a5a00);
}
.confere {
  color: var(--cor-ok, #1a7f37);
}
.repasses {
  padding-left: 1rem;
}
</style>
