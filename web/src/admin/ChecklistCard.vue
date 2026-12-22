<script setup lang="ts">
/** O gerente vê o andamento do checklist de hoje e edita as listas. */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { mensagem } from './gestao/util'

interface Tarefa {
  id: string
  texto: string
  feito: boolean
}
type Situacao = { abertura: Tarefa[]; fechamento: Tarefa[] }

const situacao = ref<Situacao | null>(null)
const editando = ref(false)
const abertura = ref('')
const fechamento = ref('')
const erro = ref('')
const ok = ref('')
const ocupado = ref(false)

const feitas = (t: Tarefa[]) => t.filter((i) => i.feito).length
const linhas = (t: string) =>
  t
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean)

onMounted(async () => {
  try {
    const r = await api<Partial<Situacao>>('/painel/checklist')
    situacao.value = { abertura: r?.abertura ?? [], fechamento: r?.fechamento ?? [] }
  } catch (e) {
    erro.value = mensagem(e)
  }
})

function editar(): void {
  abertura.value = (situacao.value?.abertura ?? []).map((t) => t.texto).join('\n')
  fechamento.value = (situacao.value?.fechamento ?? []).map((t) => t.texto).join('\n')
  ok.value = ''
  editando.value = true
}

async function salvar(): Promise<void> {
  erro.value = ''
  ocupado.value = true
  try {
    situacao.value = await api<Situacao>('/admin/checklist', {
      method: 'PUT',
      json: { abertura: linhas(abertura.value), fechamento: linhas(fechamento.value) },
    })
    editando.value = false
    ok.value = 'Checklist salvo.'
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    ocupado.value = false
  }
}
</script>

<template>
  <section class="checklist-card" aria-labelledby="t-checklist">
    <h2 id="t-checklist">Checklist da equipe</h2>
    <template v-if="situacao && !editando">
      <p v-if="situacao.abertura.length || situacao.fechamento.length">
        Hoje: abertura
        <strong>{{ feitas(situacao.abertura) }}/{{ situacao.abertura.length }}</strong
        >, fechamento
        <strong>{{ feitas(situacao.fechamento) }}/{{ situacao.fechamento.length }}</strong
        >.
        <RouterLink :to="{ name: 'checklist' }">Ver quem marcou</RouterLink>
      </p>
      <p v-else class="dica">
        Tarefas para abrir e fechar a loja. A equipe marca pelo botão Checklist, no topo da tela.
      </p>
      <button type="button" @click="editar">Editar tarefas</button>
    </template>
    <form v-if="editando" @submit.prevent="salvar">
      <label>
        Abertura (uma tarefa por linha)
        <textarea v-model="abertura" name="abertura" rows="5" placeholder="Ligar o forno" />
      </label>
      <label>
        Fechamento (uma tarefa por linha)
        <textarea v-model="fechamento" name="fechamento" rows="5" placeholder="Fechar o gás" />
      </label>
      <div class="botoes">
        <button type="submit" class="primario" :disabled="ocupado">Salvar</button>
        <button type="button" @click="editando = false">Cancelar</button>
      </div>
    </form>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
  </section>
</template>

<style scoped>
.checklist-card {
  margin-top: 1.5rem;
}
form {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 0.75rem;
}
label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
textarea {
  font: inherit;
  padding: 0.5rem;
}
.botoes {
  grid-column: 1 / -1;
  display: flex;
  gap: 0.5rem;
}
.dica {
  color: var(--cor-texto-suave);
}
.ok {
  color: var(--cor-sucesso);
}
.erro {
  color: var(--cor-erro);
}
</style>
