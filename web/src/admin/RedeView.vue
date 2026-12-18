<script setup lang="ts">
/** Filiais: o dono vê as vendas somadas da rede e entra em outra loja sem novo login. */
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, ErroApi } from '@/shared/api'
import { useAuth, type TokenSaida } from '@/shared/auth'
import { formatarReais } from '@/shared/formato'
import { mensagem } from './integracoes/util'

interface LojaRede {
  id: string
  nome: string
  slug: string
  ativo: boolean
}
interface Resumo {
  vendas: string
  pedidos: number
  contas_fechadas: number
  ticket_medio: string
  itens_cancelados: number
  valor_cancelado: string
}
interface Relatorio {
  de: string
  ate: string
  total: Resumo
  lojas: ({ loja: { id: string; nome: string } } & Resumo)[]
}

const auth = useAuth()
const router = useRouter()
const rede = ref<{ id: string; nome: string; lojas: LojaRede[] } | null>(null)
const semRede = ref(false)
const relatorio = ref<Relatorio | null>(null)
const erro = ref('')

function isoLocal(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
const hoje = new Date()
const de = ref(isoLocal(new Date(hoje.getFullYear(), hoje.getMonth(), 1)))
const ate = ref(isoLocal(hoje))

async function carregarRelatorio(): Promise<void> {
  try {
    relatorio.value = await api<Relatorio>(`/admin/rede/relatorio?de=${de.value}&ate=${ate.value}`)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function entrar(l: LojaRede): Promise<void> {
  erro.value = ''
  try {
    const t = await api<TokenSaida>(`/admin/rede/entrar/${l.id}`, { method: 'POST' })
    auth.aplicarToken(t)
    await router.push({ name: 'admin' })
  } catch (e) {
    erro.value = mensagem(e)
  }
}

onMounted(async () => {
  try {
    rede.value = await api('/admin/rede')
    await carregarRelatorio()
  } catch (e) {
    if (e instanceof ErroApi && e.status === 404) semRede.value = true
    else erro.value = mensagem(e)
  }
})
</script>

<template>
  <div class="admin-cartoes">
    <h2>Filiais</h2>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <section v-if="semRede" class="cartao">
      <p>Esta loja não faz parte de uma rede.</p>
      <p class="dica">
        Para juntar suas lojas, peça à RG Connect para criar a rede na área da plataforma. Cada loja continua
        com seu cardápio, caixa e usuários; você passa a ver as vendas somadas e entra em qualquer uma.
      </p>
    </section>
    <template v-if="rede">
      <section class="cartao">
        <h3>{{ rede.nome }}</h3>
        <ul class="lista lojas">
          <li v-for="l in rede.lojas" :key="l.id">
            <strong>{{ l.nome }}</strong>
            <small v-if="!l.ativo"> (suspensa)</small>
            <small v-if="l.id === auth.usuario?.loja?.id"> · você está aqui</small>
            <button v-else-if="l.ativo" type="button" class="link" @click="entrar(l)">Entrar</button>
          </li>
        </ul>
      </section>
      <section class="cartao">
        <form class="linha" @submit.prevent="carregarRelatorio">
          <label>De <input v-model="de" type="date" /></label>
          <label>Até <input v-model="ate" type="date" /></label>
          <button type="submit">Ver</button>
        </form>
        <table v-if="relatorio" class="tabela">
          <thead>
            <tr>
              <th>Loja</th>
              <th>Vendas</th>
              <th>Pedidos</th>
              <th>Ticket médio</th>
              <th>Cancelado</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="l in relatorio.lojas" :key="l.loja.id">
              <td>{{ l.loja.nome }}</td>
              <td>{{ formatarReais(l.vendas) }}</td>
              <td>{{ l.pedidos }}</td>
              <td>{{ formatarReais(l.ticket_medio) }}</td>
              <td>{{ formatarReais(l.valor_cancelado) }}</td>
            </tr>
          </tbody>
          <tfoot>
            <tr class="total">
              <th>Rede</th>
              <th>{{ formatarReais(relatorio.total.vendas) }}</th>
              <th>{{ relatorio.total.pedidos }}</th>
              <th>{{ formatarReais(relatorio.total.ticket_medio) }}</th>
              <th>{{ formatarReais(relatorio.total.valor_cancelado) }}</th>
            </tr>
          </tfoot>
        </table>
      </section>
    </template>
  </div>
</template>
