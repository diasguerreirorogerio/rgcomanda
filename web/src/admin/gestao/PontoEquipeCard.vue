<script setup lang="ts">
/** Ponto da equipe: horas por pessoa e dia, ajuste de marcação esquecida e cancelamento. */
import { computed, onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { baixarCsv, diasAtras, isoLocal, mensagem } from './util'

interface Dia {
  data: string
  marcacoes: string[]
  horas: string
  pendencias: number
}
interface Funcionario {
  usuario_id: string
  usuario: string
  dias: Dia[]
  total_horas: string
  pendencias: number
}
interface Registro {
  id: string
  usuario_id: string
  usuario: string | null
  tipo: 'entrada' | 'saida'
  hora_local: string
  origem: 'app' | 'ajuste'
  motivo: string | null
  cancelado: boolean
}
interface Relatorio {
  funcionarios: Funcionario[]
  registros: Registro[]
}

const de = ref(diasAtras(6))
const ate = ref(isoLocal(new Date()))
const dados = ref<Relatorio | null>(null)
const equipe = ref<{ id: string; nome: string }[]>([])
const erro = ref('')
const ok = ref('')
const aberto = ref<string | null>(null)
const ajuste = ref({ usuario_id: '', tipo: 'entrada' as 'entrada' | 'saida', quando: '', motivo: '' })
const q = computed(() => `de=${de.value}&ate=${ate.value}`)

async function carregar(): Promise<void> {
  erro.value = ''
  try {
    const [d, u] = await Promise.all([
      api<Relatorio>(`/admin/ponto?${q.value}`),
      api<{ id: string; nome: string; ativo: boolean }[]>('/admin/usuarios'),
    ])
    dados.value = d
    equipe.value = u.filter((x) => x.ativo)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function ajustar(): Promise<void> {
  erro.value = ''
  if (!ajuste.value.usuario_id || !ajuste.value.quando) {
    erro.value = 'Escolha a pessoa e o horário.'
    return
  }
  try {
    await api('/admin/ponto/ajustes', {
      method: 'POST',
      json: {
        usuario_id: ajuste.value.usuario_id,
        tipo: ajuste.value.tipo,
        // datetime-local vem sem fuso: o navegador converte do horário local.
        registrado_em: new Date(ajuste.value.quando).toISOString(),
        motivo: ajuste.value.motivo,
      },
    })
    ok.value = 'Ajuste lançado.'
    ajuste.value.motivo = ''
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function cancelar(r: Registro): Promise<void> {
  const motivo = window.prompt(`Motivo para cancelar a ${r.tipo} de ${r.hora_local}:`)
  if (!motivo || motivo.trim().length < 3) return
  try {
    await api(`/admin/ponto/${r.id}/cancelar`, { method: 'POST', json: { motivo } })
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function csv(): Promise<void> {
  try {
    await baixarCsv(`/admin/ponto.csv?${q.value}`, `rgcomanda-ponto-${de.value}-a-${ate.value}.csv`)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

const registrosDe = (uid: string) => dados.value?.registros.filter((r) => r.usuario_id === uid) ?? []

onMounted(carregar)
</script>

<template>
  <section class="bloco">
    <h3>Ponto da equipe</h3>
    <p class="dica">
      Cada pessoa marca o ponto em "Ponto", no alto da tela. Controle interno da loja: não substitui o
      relógio de ponto certificado (REP) exigido para empresas obrigadas a ele.
    </p>
    <form class="filtro" @submit.prevent="carregar">
      <label>De <input v-model="de" type="date" required /></label>
      <label>Até <input v-model="ate" type="date" required /></label>
      <button type="submit" class="primario">Ver</button>
      <button type="button" @click="csv">Baixar CSV</button>
    </form>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
    <template v-if="dados">
      <p v-if="!dados.funcionarios.length" class="vazio">Nenhuma marcação no período.</p>
      <table v-else>
        <thead>
          <tr><th>Pessoa</th><th class="num">Horas</th><th class="num">Pendências</th><th></th></tr>
        </thead>
        <tbody>
          <template v-for="f in dados.funcionarios" :key="f.usuario_id">
            <tr>
              <td>{{ f.usuario }}</td>
              <td class="num">{{ f.total_horas }}</td>
              <td class="num" :class="{ pendente: f.pendencias }">{{ f.pendencias }}</td>
              <td>
                <button type="button" class="link" @click="aberto = aberto === f.usuario_id ? null : f.usuario_id">
                  {{ aberto === f.usuario_id ? 'fechar' : 'ver dias' }}
                </button>
              </td>
            </tr>
            <tr v-if="aberto === f.usuario_id">
              <td colspan="4">
                <ul class="dias">
                  <li v-for="d in f.dias" :key="d.data">
                    {{ d.data.split('-').reverse().join('/') }}: {{ d.marcacoes.join(' · ') }} → {{ d.horas }}
                    <strong v-if="d.pendencias" class="pendente"> ({{ d.pendencias }} sem par)</strong>
                  </li>
                </ul>
                <ul class="dias">
                  <li v-for="r in registrosDe(f.usuario_id)" :key="r.id" :class="{ cancelado: r.cancelado }">
                    {{ r.hora_local }} {{ r.tipo }}
                    <small v-if="r.origem === 'ajuste'">(ajuste: {{ r.motivo }})</small>
                    <button v-if="!r.cancelado" type="button" class="link" @click="cancelar(r)">cancelar</button>
                  </li>
                </ul>
              </td>
            </tr>
          </template>
        </tbody>
      </table>

      <h4>Lançar marcação esquecida</h4>
      <form class="filtro" @submit.prevent="ajustar">
        <label>
          Pessoa
          <select v-model="ajuste.usuario_id" required>
            <option value="" disabled>Escolha</option>
            <option v-for="u in equipe" :key="u.id" :value="u.id">{{ u.nome }}</option>
          </select>
        </label>
        <label>
          Tipo
          <select v-model="ajuste.tipo">
            <option value="entrada">Entrada</option>
            <option value="saida">Saída</option>
          </select>
        </label>
        <label>Quando <input v-model="ajuste.quando" type="datetime-local" required /></label>
        <label>Motivo <input v-model="ajuste.motivo" required minlength="3" maxlength="200" /></label>
        <button type="submit" class="primario">Lançar</button>
      </form>
    </template>
  </section>
</template>

<style scoped>
.pendente {
  color: var(--cor-erro);
}
.dias {
  margin: 0.25rem 0;
  padding-left: 1rem;
}
.cancelado {
  text-decoration: line-through;
  opacity: 0.7;
}
</style>
