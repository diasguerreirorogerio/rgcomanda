<script setup lang="ts">
/** Resultado do período: o que entrou menos taxas, custos, equipe e contas. */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarReais } from '@/shared/formato'
import { isoLocal, mensagem, pct } from './util'

interface Resultado {
  linhas: { codigo: string; nome: string; valor: string }[]
  resultado: string
  resultado_pct: string | null
  produtos_sem_custo: number
  despesas: { descricao: string; vencimento: string; valor: string; status: string }[]
}

const hoje = new Date()
const de = ref(isoLocal(new Date(hoje.getFullYear(), hoje.getMonth(), 1)))
const ate = ref(isoLocal(hoje))
const dados = ref<Resultado | null>(null)
const erro = ref('')

async function carregar(): Promise<void> {
  erro.value = ''
  try {
    dados.value = await api<Resultado>(`/admin/resultado?de=${de.value}&ate=${ate.value}`)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function mesPassado(): void {
  const h = new Date()
  de.value = isoLocal(new Date(h.getFullYear(), h.getMonth() - 1, 1))
  ate.value = isoLocal(new Date(h.getFullYear(), h.getMonth(), 0))
  void carregar()
}

const diaCurto = (iso: string) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`

onMounted(carregar)
</script>

<template>
  <section class="bloco">
    <h3>Resultado do período</h3>
    <p class="dica">
      Estimativa para acompanhar a loja; não substitui a contabilidade. O custo dos produtos usa a
      ficha técnica com o custo de hoje, e as taxas vêm da aba Cartões e repasses. As contas a pagar
      entram pela data de vencimento; notas de compra de insumos ficam fora, porque já estão no CMV.
    </p>
    <form class="filtro" @submit.prevent="carregar">
      <label>De <input v-model="de" type="date" required /></label>
      <label>Até <input v-model="ate" type="date" required /></label>
      <button type="submit" class="primario">Ver</button>
      <button type="button" @click="mesPassado">Mês passado</button>
    </form>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <template v-if="dados">
      <p v-if="dados.produtos_sem_custo" class="aviso" role="status">
        {{ dados.produtos_sem_custo }} produto(s) vendido(s) sem custo completo na ficha técnica: o
        resultado real é menor que o mostrado.
      </p>
      <div class="rolagem">
        <table>
          <tbody>
            <tr v-for="l in dados.linhas" :key="l.codigo">
              <td>{{ l.nome }}</td>
              <td class="num">{{ formatarReais(l.valor) }}</td>
            </tr>
          </tbody>
          <tfoot>
            <tr>
              <td><strong>Resultado</strong></td>
              <td class="num" data-teste="resultado">
                <strong>{{ formatarReais(dados.resultado) }}</strong>
                <small v-if="dados.resultado_pct">({{ pct(dados.resultado_pct) }} da receita)</small>
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
      <details v-if="dados.despesas.length">
        <summary>Maiores contas do período</summary>
        <ul>
          <li v-for="(c, i) in dados.despesas" :key="i">
            {{ diaCurto(c.vencimento) }} · {{ c.descricao }}: {{ formatarReais(c.valor) }}
            {{ c.status === 'paga' ? '(paga)' : '(em aberto)' }}
          </li>
        </ul>
      </details>
    </template>
  </section>
</template>

<style scoped>
summary {
  min-height: var(--toque-min);
  cursor: pointer;
  padding-top: 0.75rem;
}
</style>
