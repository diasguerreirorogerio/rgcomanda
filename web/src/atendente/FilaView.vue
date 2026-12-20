<script setup lang="ts">
/**
 * Lista de espera do salão: quem chegou pelo QR da porta (ou foi posto na fila
 * pela equipe), chamar com a mesa livre (o cliente recebe o WhatsApp), marcar
 * que sentou, desistiu ou não veio.
 */
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarHora } from '@/shared/formato'
import { mensagemDeErro } from './salao'

interface NaFila {
  id: string
  nome: string
  telefone: string | null
  pessoas: number
  status: 'aguardando' | 'chamado'
  posicao: number | null
  mesa: string | null
  observacao: string | null
  chamado_em: string | null
  criado_em: string
  vezes_chamado: number
}
interface Visao {
  ativo: boolean
  fila: NaFila[]
  mesas_livres: { id: string; identificador: string }[]
}

const visao = ref<Visao | null>(null)
const erro = ref<string | null>(null)
const ocupado = ref(false)
const mesaPara = reactive<Record<string, string>>({})
const novo = reactive({ nome: '', telefone: '', pessoas: 2 })
const novoAberto = ref(false)
let timer: ReturnType<typeof setInterval> | null = null

async function carregar(): Promise<void> {
  try {
    visao.value = await api<Visao>('/atendente/fila')
    erro.value = null
  } catch (e) {
    erro.value = mensagemDeErro(e)
  }
}

async function mudar(f: NaFila, status: string): Promise<void> {
  if (ocupado.value) return
  ocupado.value = true
  try {
    const json: Record<string, unknown> = { status }
    if (status === 'chamado' && mesaPara[f.id]) json.ponto_id = mesaPara[f.id]
    visao.value = await api<Visao>(`/atendente/fila/${f.id}`, { method: 'PATCH', json })
    erro.value = null
  } catch (e) {
    erro.value = mensagemDeErro(e)
  } finally {
    ocupado.value = false
  }
}

async function adicionar(): Promise<void> {
  if (ocupado.value) return
  ocupado.value = true
  try {
    await api('/atendente/fila', {
      method: 'POST',
      json: { nome: novo.nome.trim(), telefone: novo.telefone.trim() || null, pessoas: novo.pessoas },
    })
    Object.assign(novo, { nome: '', telefone: '', pessoas: 2 })
    novoAberto.value = false
    await carregar()
  } catch (e) {
    erro.value = mensagemDeErro(e)
  } finally {
    ocupado.value = false
  }
}

onMounted(() => {
  void carregar()
  timer = setInterval(carregar, 20_000)
})
onBeforeUnmount(() => timer && clearInterval(timer))
</script>

<template>
  <section class="fila" aria-labelledby="t-fila">
    <div class="cabeca">
      <h2 id="t-fila">Lista de espera</h2>
      <button type="button" class="primario" @click="novoAberto = !novoAberto">+ Pôr na fila</button>
    </div>
    <p v-if="visao && !visao.ativo" class="dica">A fila pelo QR da porta está desligada. Ainda dá para pôr na fila aqui.</p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <form v-if="novoAberto" class="painel" @submit.prevent="adicionar">
      <label>Nome <input v-model="novo.nome" maxlength="60" required /></label>
      <label>Celular (opcional) <input v-model="novo.telefone" type="tel" maxlength="20" /></label>
      <label>Pessoas <input v-model.number="novo.pessoas" type="number" min="1" max="99" required /></label>
      <button type="submit" class="primario" :disabled="ocupado">Pôr na fila</button>
    </form>
    <p v-if="visao && visao.mesas_livres.length" class="dica">
      Mesas livres: {{ visao.mesas_livres.map((m) => m.identificador).join(', ') }}
    </p>
    <p v-if="visao && !visao.fila.length" class="vazio">Ninguém esperando.</p>
    <ul v-if="visao" class="lista">
      <li v-for="f in visao.fila" :key="f.id" :class="f.status">
        <div>
          <strong>
            <template v-if="f.posicao">{{ f.posicao }}º · </template>{{ f.nome }} · {{ f.pessoas }} pessoa(s)
          </strong>
          <small>
            Chegou {{ formatarHora(f.criado_em) }}
            <template v-if="f.status === 'chamado'"> · chamado {{ formatarHora(f.chamado_em!) }}{{ f.mesa ? ` para ${f.mesa}` : '' }}</template>
            <template v-if="!f.telefone"> · sem WhatsApp, chame na porta</template>
          </small>
          <small v-if="f.observacao">{{ f.observacao }}</small>
        </div>
        <div class="acoes">
          <select v-model="mesaPara[f.id]" :aria-label="`Mesa para ${f.nome}`">
            <option value="">Sem mesa</option>
            <option v-for="m in visao.mesas_livres" :key="m.id" :value="m.id">{{ m.identificador }}</option>
          </select>
          <button type="button" class="primario" :disabled="ocupado" @click="mudar(f, 'chamado')">
            {{ f.status === 'chamado' ? 'Chamar de novo' : 'Chamar' }}
          </button>
          <button type="button" :disabled="ocupado" @click="mudar(f, 'sentou')">Sentou</button>
          <button v-if="f.status === 'chamado'" type="button" :disabled="ocupado" @click="mudar(f, 'nao_veio')">Não veio</button>
          <button type="button" class="link" :disabled="ocupado" @click="mudar(f, 'desistiu')">Desistiu</button>
        </div>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.cabeca {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: center;
  justify-content: space-between;
}
h2 {
  margin: 0;
  font-size: 1.125rem;
}
.painel {
  display: grid;
  gap: 0.5rem;
  margin: 0.75rem 0;
}
.painel label {
  display: grid;
  gap: 0.25rem;
}
input,
select,
button {
  min-height: var(--toque-min);
}
.lista {
  list-style: none;
  padding: 0;
  margin: 0.75rem 0 0;
}
.lista li {
  display: grid;
  gap: 0.5rem;
  padding: 0.75rem 0;
  border-bottom: 1px solid var(--cor-borda);
}
.lista li.chamado {
  background: var(--cor-aviso-fundo, #fff8c5);
}
.lista small {
  display: block;
  color: var(--cor-texto-suave);
}
.acoes {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
.dica,
.vazio {
  color: var(--cor-texto-suave);
}
.link {
  background: none;
  border: 0;
  text-decoration: underline;
}
</style>
