<script setup lang="ts">
/** Relatórios da loja: resumo, vendas por dia e hora, produtos, origem,
 * formas de pagamento e cancelamentos. Cada tabela exporta CSV. */
import { computed, onMounted, ref } from 'vue'
import { api, apiArquivo, ErroApi } from '@/shared/api'
import { formatarReais } from '@/shared/formato'
import { variacao } from './gestao/util'
import AbcCard, { type LinhaAbc } from './AbcCard.vue'
import MovimentoCard, { type Movimento } from './MovimentoCard.vue'

interface Linha {
  [k: string]: string | number | null
}
interface Resumo {
  de: string
  ate: string
  pedidos: number
  vendas: string
  contas_fechadas: number
  ticket_medio: string
  tempo_medio_preparo_min: number | null
  tempo_medio_mesa_min?: number | null
  tempo_medio_chamado_min?: number | null
  itens_cancelados: number
  valor_cancelado: string
}
interface Relatorios {
  resumo: Resumo
  /** Período de mesma duração, logo antes. */
  anterior?: Resumo
  dias: { dia: string; pedidos: number; total: string }[]
  horas: { hora: number; pedidos: number; total: string }[]
  movimento?: Movimento[]
  produtos: { produto: string; quantidade: string; total: string; vezes: number }[]
  origem: { origem: string; nome: string; pedidos: number; total: string }[]
  pagamentos: { metodo: string; nome: string; quantidade: number; total: string }[]
  cancelamentos: Linha[]
  cortesias?: Linha[]
  descontos?: Linha[]
  mesas?: Linha[]
  preparo?: Linha[]
  caixas?: Linha[]
  abc?: LinhaAbc[]
  garcons?: { garcom_id: string | null; garcom: string; contas: number; consumo: string; taxa_servico: string }[]
  comissoes?: { garcom_id: string; garcom: string; contas: number; consumo: string; percentual: string; comissao: string }[]
  entregadores?: {
    entregador_id: string
    entregador: string
    entregas: number
    taxas: string
    acertado: string
    a_acertar: string
  }[]
}

function isoLocal(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
const hoje = new Date()
const de = ref(isoLocal(new Date(hoje.getFullYear(), hoje.getMonth(), hoje.getDate() - 29)))
const ate = ref(isoLocal(hoje))
const dados = ref<Relatorios | null>(null)
const carregando = ref(false)
const erro = ref('')

const query = computed(() => `de=${de.value}&ate=${ate.value}`)

async function carregar(): Promise<void> {
  carregando.value = true
  erro.value = ''
  try {
    dados.value = await api<Relatorios>(`/admin/relatorios?${query.value}`)
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível carregar.'
  } finally {
    carregando.value = false
  }
}

function atalho(dias: number): void {
  const fim = new Date()
  ate.value = isoLocal(fim)
  de.value = isoLocal(new Date(fim.getFullYear(), fim.getMonth(), fim.getDate() - (dias - 1)))
  void carregar()
}

async function csv(nome: string): Promise<void> {
  try {
    const blob = await apiArquivo(`/admin/relatorios/${nome}.csv?${query.value}`)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `rgcomanda-${nome}-${de.value}-a-${ate.value}.csv`
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível exportar.'
  }
}

/** Altura relativa das barras (0 a 100%). */
function escala<T>(lista: T[], valor: (x: T) => number): (x: T) => number {
  const max = Math.max(0, ...lista.map(valor))
  return (x) => (max > 0 ? Math.round((valor(x) / max) * 100) : 0)
}
const alturaDia = computed(() => escala(dados.value?.dias ?? [], (d) => Number(d.total)))
const horasAbertas = computed(() => {
  const h = dados.value?.horas ?? []
  const com = h.filter((x) => x.pedidos > 0).map((x) => x.hora)
  if (!com.length) return []
  return h.filter((x) => x.hora >= Math.min(...com) && x.hora <= Math.max(...com))
})
const alturaHora = computed(() => escala(horasAbertas.value, (h) => h.pedidos))
/** "▲ 12% ante 01/11 a 30/11", ou vazio quando não há com o que comparar. */
function comparar(campo: 'vendas' | 'pedidos' | 'ticket_medio'): string {
  const d = dados.value
  if (!d?.anterior) return ''
  const v = variacao(d.resumo[campo], d.anterior[campo])
  return v ? `${v} ante ${diaCurto(d.anterior.de)} a ${diaCurto(d.anterior.ate)}` : ''
}
const diaCurto = (iso: string) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`

/** 95 -> "1h35", 40 -> "40 min". */
function duracao(min: number | null | undefined): string {
  if (min === null || min === undefined) return '—'
  return min < 60 ? `${min} min` : `${Math.floor(min / 60)}h${String(min % 60).padStart(2, '0')}`
}

/** A falta e a sobra aparecem escritas, não só pelo sinal. */
function diferenca(v: string): string {
  const n = Number(v)
  if (n === 0) return 'Bateu'
  return `${n < 0 ? 'Falta' : 'Sobra'} ${formatarReais(v.replace('-', ''))}`
}

onMounted(carregar)
</script>

<template>
  <h2>Relatórios</h2>
  <form class="filtro" @submit.prevent="carregar">
    <label>De <input v-model="de" type="date" name="de" required /></label>
    <label>Até <input v-model="ate" type="date" name="ate" required /></label>
    <button type="submit" class="primario" :disabled="carregando">Ver</button>
    <span class="atalhos">
      <button type="button" @click="atalho(1)">Hoje</button>
      <button type="button" @click="atalho(7)">7 dias</button>
      <button type="button" @click="atalho(30)">30 dias</button>
    </span>
  </form>
  <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
  <p v-if="carregando && !dados" role="status">Carregando…</p>

  <template v-if="dados">
    <section class="cartoes" aria-label="Resumo">
      <div><small>Vendas</small><strong data-teste="vendas">{{ formatarReais(dados.resumo.vendas) }}</strong><small v-if="comparar('vendas')">{{ comparar('vendas') }}</small></div>
      <div><small>Pedidos</small><strong>{{ dados.resumo.pedidos }}</strong><small v-if="comparar('pedidos')">{{ comparar('pedidos') }}</small></div>
      <div><small>Ticket médio por conta</small><strong>{{ formatarReais(dados.resumo.ticket_medio) }}</strong><small v-if="comparar('ticket_medio')">{{ comparar('ticket_medio') }}</small><small>{{ dados.resumo.contas_fechadas }} contas fechadas</small></div>
      <div>
        <small>Tempo médio de preparo</small>
        <strong>{{ dados.resumo.tempo_medio_preparo_min === null ? '—' : `${String(dados.resumo.tempo_medio_preparo_min).replace('.', ',')} min` }}</strong>
      </div>
      <div>
        <small>Tempo médio de mesa</small>
        <strong>{{ duracao(dados.resumo.tempo_medio_mesa_min) }}</strong>
        <small>da abertura ao fechamento</small>
      </div>
      <div>
        <small>Resposta ao chamar o garçom</small>
        <strong>{{ dados.resumo.tempo_medio_chamado_min == null ? '—' : `${String(dados.resumo.tempo_medio_chamado_min).replace('.', ',')} min` }}</strong>
        <small>do chamado até "Atendido"</small>
      </div>
      <div><small>Cancelamentos</small><strong>{{ dados.resumo.itens_cancelados }}</strong><small>{{ formatarReais(dados.resumo.valor_cancelado) }}</small></div>
    </section>

    <section class="bloco">
      <header><h3>Vendas por dia</h3><button type="button" @click="csv('dias')">CSV</button></header>
      <div class="barras" role="img" :aria-label="`Vendas por dia de ${diaCurto(dados.resumo.de)} a ${diaCurto(dados.resumo.ate)}`">
        <div v-for="d in dados.dias" :key="d.dia" class="barra" :title="`${diaCurto(d.dia)}: ${formatarReais(d.total)} (${d.pedidos} pedidos)`">
          <span :style="{ height: `${alturaDia(d)}%` }" />
          <small v-if="dados.dias.length <= 31">{{ d.dia.slice(8, 10) }}</small>
        </div>
      </div>
    </section>

    <section v-if="horasAbertas.length" class="bloco">
      <header><h3>Pedidos por hora</h3><button type="button" @click="csv('horas')">CSV</button></header>
      <div class="barras" role="img" aria-label="Pedidos por hora do dia">
        <div v-for="h in horasAbertas" :key="h.hora" class="barra" :title="`${h.hora}h: ${h.pedidos} pedidos, ${formatarReais(h.total)}`">
          <span :style="{ height: `${alturaHora(h)}%` }" />
          <small>{{ h.hora }}h</small>
        </div>
      </div>
    </section>

    <section class="bloco">
      <header><h3>Movimento por dia da semana</h3><button type="button" @click="csv('movimento')">CSV</button></header>
      <MovimentoCard :linhas="dados.movimento ?? []" />
    </section>

    <section class="bloco">
      <header><h3>Curva ABC dos produtos</h3><button type="button" @click="csv('abc')">CSV</button></header>
      <AbcCard :linhas="dados.abc ?? []" />
    </section>

    <div class="grade">
      <section class="bloco">
        <header><h3>Produtos mais vendidos</h3><button type="button" @click="csv('produtos')">CSV</button></header>
        <table v-if="dados.produtos.length">
          <thead><tr><th>Produto</th><th class="num">Qtd.</th><th class="num">Total</th></tr></thead>
          <tbody>
            <tr v-for="p in dados.produtos.slice(0, 15)" :key="p.produto">
              <td>{{ p.produto }}</td><td class="num">{{ p.quantidade.replace('.', ',') }}</td><td class="num">{{ formatarReais(p.total) }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else class="vazio">Nenhuma venda no período.</p>
      </section>

      <section class="bloco">
        <header><h3>Vendas por origem</h3><button type="button" @click="csv('origem')">CSV</button></header>
        <table>
          <thead><tr><th>Origem</th><th class="num">Pedidos</th><th class="num">Total</th></tr></thead>
          <tbody>
            <tr v-for="o in dados.origem" :key="o.origem">
              <td>{{ o.nome }}</td><td class="num">{{ o.pedidos }}</td><td class="num">{{ formatarReais(o.total) }}</td>
            </tr>
          </tbody>
        </table>
        <header><h3>Formas de pagamento</h3><button type="button" @click="csv('pagamentos')">CSV</button></header>
        <table v-if="dados.pagamentos.length">
          <tbody>
            <tr v-for="p in dados.pagamentos" :key="p.metodo">
              <td>{{ p.nome }}</td><td class="num">{{ p.quantidade }}×</td><td class="num">{{ formatarReais(p.total) }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else class="vazio">Nenhum pagamento no período.</p>
      </section>
    </div>

    <div class="grade">
      <section class="bloco">
        <header><h3>Gorjeta por garçom</h3><button type="button" @click="csv('garcons')">CSV</button></header>
        <table v-if="dados.garcons?.length">
          <thead><tr><th>Garçom</th><th class="num">Contas</th><th class="num">Consumo</th><th class="num">Taxa de serviço</th></tr></thead>
          <tbody>
            <tr v-for="g in dados.garcons" :key="g.garcom_id ?? 'sem'">
              <td>{{ g.garcom }}</td><td class="num">{{ g.contas }}</td><td class="num">{{ formatarReais(g.consumo) }}</td><td class="num">{{ formatarReais(g.taxa_servico) }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else class="vazio">Nenhuma conta fechada no período.</p>
      </section>

      <section class="bloco">
        <header><h3>Comissão por garçom</h3><button type="button" @click="csv('comissoes')">CSV</button></header>
        <table v-if="dados.comissoes?.length">
          <thead><tr><th>Garçom</th><th class="num">Consumo</th><th class="num">%</th><th class="num">Comissão</th></tr></thead>
          <tbody>
            <tr v-for="c in dados.comissoes" :key="c.garcom_id">
              <td>{{ c.garcom }}</td><td class="num">{{ formatarReais(c.consumo) }}</td><td class="num">{{ c.percentual.replace('.', ',') }}</td><td class="num">{{ formatarReais(c.comissao) }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else class="vazio">Nenhuma conta com garçom no período.</p>
      </section>

      <section class="bloco">
        <header><h3>Entregadores</h3><button type="button" @click="csv('entregadores')">CSV</button></header>
        <table v-if="dados.entregadores?.length">
          <thead><tr><th>Entregador</th><th class="num">Entregas</th><th class="num">Taxas</th><th class="num">A acertar</th></tr></thead>
          <tbody>
            <tr v-for="e in dados.entregadores" :key="e.entregador_id">
              <td>{{ e.entregador }}</td><td class="num">{{ e.entregas }}</td><td class="num">{{ formatarReais(e.taxas) }}</td><td class="num">{{ formatarReais(e.a_acertar) }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else class="vazio">Nenhuma entrega no período.</p>
      </section>
    </div>

    <section class="bloco">
      <header><h3>Cancelamentos</h3><button type="button" @click="csv('cancelamentos')">CSV</button></header>
      <table v-if="dados.cancelamentos.length">
        <thead><tr><th>Quando</th><th>Pedido</th><th>Item</th><th>Motivo</th><th>Por</th><th class="num">Valor</th></tr></thead>
        <tbody>
          <tr v-for="(c, i) in dados.cancelamentos" :key="i">
            <td>{{ String(c.quando).slice(8, 10) }}/{{ String(c.quando).slice(5, 7) }} {{ String(c.quando).slice(11, 16) }}</td>
            <td>{{ String(c.pedido).padStart(3, '0') }}</td>
            <td>{{ c.item }}</td><td>{{ c.motivo }}</td><td>{{ c.por }}</td>
            <td class="num">{{ formatarReais(String(c.valor)) }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="vazio">Nenhum cancelamento no período.</p>
    </section>

    <section class="bloco">
      <header><h3>Cortesias</h3><button type="button" @click="csv('cortesias')">CSV</button></header>
      <table v-if="dados.cortesias?.length">
        <thead><tr><th>Quando</th><th>Pedido</th><th>Item</th><th>Motivo</th><th>Por</th><th class="num">Valor</th></tr></thead>
        <tbody>
          <tr v-for="(c, i) in dados.cortesias" :key="i">
            <td>{{ String(c.quando).slice(8, 10) }}/{{ String(c.quando).slice(5, 7) }} {{ String(c.quando).slice(11, 16) }}</td>
            <td>{{ String(c.pedido).padStart(3, '0') }}</td>
            <td>{{ c.item }}</td><td>{{ c.motivo }}</td><td>{{ c.por }}</td>
            <td class="num">{{ formatarReais(String(c.valor)) }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="vazio">Nenhuma cortesia no período.</p>
    </section>

    <section class="bloco preparo">
      <header><h3>Tempo de preparo por produto</h3><button type="button" @click="csv('preparo')">CSV</button></header>
      <table v-if="dados.preparo?.length">
        <thead><tr><th>Produto</th><th class="num">Pedidos</th><th class="num">Tempo médio</th><th class="num">Maior tempo</th></tr></thead>
        <tbody>
          <tr v-for="(l, i) in dados.preparo.slice(0, 15)" :key="i">
            <td>{{ l.produto }}</td><td class="num">{{ l.pedidos }}</td>
            <td class="num">{{ l.tempo_medio_min }} min</td>
            <td class="num">{{ l.maior_tempo_min }} min</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="vazio">Nenhum pedido preparado pelo painel no período.</p>
      <small v-if="dados.preparo?.length">É o tempo do pedido inteiro em que o produto saiu.</small>
    </section>

    <section class="bloco mesas">
      <header><h3>Movimento por mesa</h3><button type="button" @click="csv('mesas')">CSV</button></header>
      <table v-if="dados.mesas?.length">
        <thead><tr><th>Mesa</th><th>Ambiente</th><th class="num">Contas</th><th class="num">Tempo médio</th><th class="num">Média por conta</th><th class="num">Total</th></tr></thead>
        <tbody>
          <tr v-for="(m, i) in dados.mesas" :key="i">
            <td>{{ m.mesa }}</td><td>{{ m.ambiente }}</td>
            <td class="num">{{ m.contas }}</td>
            <td class="num">{{ m.tempo_medio_min }} min</td>
            <td class="num">{{ formatarReais(String(m.ticket_medio)) }}</td>
            <td class="num">{{ formatarReais(String(m.total)) }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="vazio">Nenhuma conta de mesa fechada no período.</p>
    </section>

    <section class="bloco descontos">
      <header><h3>Descontos nas contas</h3><button type="button" @click="csv('descontos')">CSV</button></header>
      <table v-if="dados.descontos?.length">
        <thead><tr><th>Quando</th><th>Conta</th><th>Motivo</th><th>Por</th><th class="num">Valor</th></tr></thead>
        <tbody>
          <tr v-for="(d, i) in dados.descontos" :key="i">
            <td>{{ String(d.quando).slice(8, 10) }}/{{ String(d.quando).slice(5, 7) }} {{ String(d.quando).slice(11, 16) }}</td>
            <td>{{ d.conta }}</td><td>{{ d.motivo }}</td><td>{{ d.por }}</td>
            <td class="num">{{ formatarReais(String(d.valor)) }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="vazio">Nenhum desconto no período.</p>
    </section>

    <section class="bloco caixas">
      <header><h3>Fechamentos de caixa</h3><button type="button" @click="csv('caixas')">CSV</button></header>
      <table v-if="dados.caixas?.length">
        <thead><tr><th>Fechamento</th><th>Operador</th><th class="num">Recebido</th><th class="num">Esperado na gaveta</th><th class="num">Contado</th><th class="num">Diferença</th></tr></thead>
        <tbody>
          <tr v-for="(c, i) in dados.caixas" :key="i">
            <td>{{ String(c.fechamento).slice(8, 10) }}/{{ String(c.fechamento).slice(5, 7) }} {{ String(c.fechamento).slice(11, 16) }}</td>
            <td>{{ c.operador }}</td>
            <td class="num">{{ formatarReais(String(c.recebido)) }}</td>
            <td class="num">{{ formatarReais(String(c.esperado)) }}</td>
            <td class="num">{{ formatarReais(String(c.contado)) }}</td>
            <td class="num">{{ diferenca(String(c.diferenca)) }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="vazio">Nenhum caixa fechado no período.</p>
    </section>
  </template>
</template>

<style scoped>
.filtro {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  align-items: flex-end;
  margin-bottom: 1rem;
}
.filtro label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.atalhos {
  display: flex;
  gap: 0.5rem;
}
.cartoes {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(170px, 1fr));
  gap: 0.75rem;
  margin-bottom: 1rem;
}
.cartoes div {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 0.75rem;
  display: flex;
  flex-direction: column;
}
.cartoes strong {
  font-size: 1.375rem;
}
.cartoes small {
  color: var(--cor-texto-suave);
}
.bloco {
  margin-bottom: 1.5rem;
}
.bloco header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.5rem;
}
.bloco h3 {
  margin: 0.5rem 0;
}
.barras {
  display: flex;
  align-items: flex-end;
  justify-content: center;
  gap: 2px;
  height: 160px;
  border-bottom: 1px solid var(--cor-borda);
}
.barra {
  flex: 1;
  max-width: 48px;
  height: 100%;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  align-items: center;
  min-width: 0;
}
.barra span {
  width: 100%;
  background: var(--cor-primaria);
  border-radius: 3px 3px 0 0;
  min-height: 1px;
}
.barra small {
  font-size: 0.625rem;
  color: var(--cor-texto-suave);
}
.grade {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
  gap: 1.5rem;
}
table {
  width: 100%;
  border-collapse: collapse;
}
th,
td {
  text-align: left;
  padding: 0.375rem 0.25rem;
  border-bottom: 1px solid var(--cor-borda);
}
.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.vazio {
  color: var(--cor-texto-suave);
}
.erro {
  color: var(--cor-erro);
}
</style>
