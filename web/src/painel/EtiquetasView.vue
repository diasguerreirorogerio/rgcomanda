<script setup lang="ts">
/**
 * Etiquetas de produção: nome, preparo, validade, conservação, lote e
 * responsável. Saem na impressora térmica (agente local) ou no navegador.
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import AreaInterna from '@/shared/components/AreaInterna.vue'
import { formatarDataHora } from '@/shared/formato'
import { RODAPE } from '@/shared/brand'

interface Etiqueta {
  id: string
  nome: string
  preparo: string
  validade: string
  conservacao: string | null
  lote: string | null
  responsavel: string
  copias: number
  status: string
  impressa_em: string | null
}
interface ProdutoResumo {
  id: string
  nome: string
  validade_horas: number | null
}

const loja = ref('')
const etiquetas = ref<Etiqueta[]>([])
const impressoras = ref<{ id: string; nome: string }[]>([])
const produtos = ref<ProdutoResumo[]>([])
const erro = ref('')
const ok = ref('')
const ocupado = ref(false)
const paraImprimir = ref<(Etiqueta & { loja: string }) | null>(null)
const f = reactive({
  produto_id: '',
  nome: '',
  validade_horas: '' as number | '',
  conservacao: 'Refrigerado 0 a 5 °C',
  lote: '',
  copias: 1,
  destino: 'impressora',
  impressora_id: '',
})

const sugerida = computed(() => produtos.value.find((p) => p.id === f.produto_id)?.validade_horas ?? null)

async function carregar(): Promise<void> {
  try {
    const r = await api<{
      loja: string
      etiquetas: Etiqueta[]
      impressoras: { id: string; nome: string }[]
      produtos: ProdutoResumo[]
    }>('/painel/etiquetas')
    loja.value = r.loja
    etiquetas.value = r.etiquetas
    impressoras.value = r.impressoras
    produtos.value = r.produtos
    if (!impressoras.value.length) f.destino = 'navegador'
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível carregar.'
  }
}

async function criar(): Promise<void> {
  if (ocupado.value) return
  ocupado.value = true
  erro.value = ''
  ok.value = ''
  try {
    const navegador = f.destino === 'navegador'
    const e = await api<Etiqueta & { loja: string }>('/painel/etiquetas', {
      method: 'POST',
      json: {
        produto_id: f.produto_id || null,
        nome: f.nome.trim() || null,
        validade_horas: f.validade_horas || null,
        conservacao: f.conservacao.trim() || null,
        lote: f.lote.trim() || null,
        copias: f.copias,
        impressora_id: !navegador && f.impressora_id ? f.impressora_id : null,
        no_navegador: navegador,
      },
    })
    if (navegador) {
      paraImprimir.value = e
      setTimeout(() => window.print(), 50)
    } else {
      ok.value = 'Etiqueta enviada para a impressora.'
    }
    await carregar()
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível criar a etiqueta.'
  } finally {
    ocupado.value = false
  }
}

async function reimprimir(e: Etiqueta): Promise<void> {
  await api(`/painel/etiquetas/${e.id}/reimprimir`, { method: 'POST' })
  ok.value = `“${e.nome}” vai sair de novo na impressora.`
  await carregar()
}

onMounted(carregar)
</script>

<template>
  <AreaInterna titulo="Etiquetas" cartao>
    <section class="tela-etiquetas">
      <form class="campos" @submit.prevent="criar">
        <label>
          Produto do cardápio
          <select v-model="f.produto_id">
            <option value="">Outro (escrever o nome)</option>
            <option v-for="p in produtos" :key="p.id" :value="p.id">{{ p.nome }}</option>
          </select>
        </label>
        <label v-if="!f.produto_id">Nome <input v-model="f.nome" maxlength="80" placeholder="Ex.: molho de tomate" /></label>
        <label>
          Validade (horas)
          <input
            v-model.number="f.validade_horas"
            type="number"
            min="1"
            :placeholder="sugerida ? `${sugerida} (do cadastro)` : '72'"
          />
        </label>
        <label>Conservação <input v-model="f.conservacao" maxlength="40" /></label>
        <label>Lote <input v-model="f.lote" maxlength="30" /></label>
        <label>Cópias <input v-model.number="f.copias" type="number" min="1" max="50" /></label>
        <label>
          Imprimir em
          <select v-model="f.destino">
            <option v-if="impressoras.length" value="impressora">Impressora térmica</option>
            <option value="navegador">Este navegador</option>
          </select>
        </label>
        <label v-if="f.destino === 'impressora' && impressoras.length > 1">
          Qual impressora
          <select v-model="f.impressora_id">
            <option value="">A primeira que buscar</option>
            <option v-for="i in impressoras" :key="i.id" :value="i.id">{{ i.nome }}</option>
          </select>
        </label>
        <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
        <p v-if="ok" role="status">✓ {{ ok }}</p>
        <button type="submit" class="primario" :disabled="ocupado">Imprimir etiqueta</button>
      </form>

      <h3>Últimas etiquetas</h3>
      <ul class="lista">
        <li v-for="e in etiquetas" :key="e.id">
          <span>
            <strong>{{ e.nome }}</strong> · validade {{ e.validade }}
            <small>{{ e.responsavel }} · {{ e.status === 'impressa' && e.impressa_em ? `impressa ${formatarDataHora(e.impressa_em)}` : 'na fila da impressora' }}</small>
          </span>
          <button v-if="impressoras.length" type="button" class="link" @click="reimprimir(e)">Reimprimir</button>
        </li>
      </ul>
    </section>

    <div v-if="paraImprimir" class="impressao" aria-hidden="true">
      <div v-for="n in paraImprimir.copias" :key="n" class="etiqueta">
        <strong>{{ paraImprimir.nome }}</strong>
        <span>Preparo: {{ paraImprimir.preparo }}</span>
        <span class="validade">Validade: {{ paraImprimir.validade }}</span>
        <span v-if="paraImprimir.conservacao">{{ paraImprimir.conservacao }}</span>
        <span v-if="paraImprimir.lote">Lote: {{ paraImprimir.lote }}</span>
        <span>Resp.: {{ paraImprimir.responsavel }}</span>
        <small>{{ paraImprimir.loja }} · {{ RODAPE }}</small>
      </div>
    </div>
  </AreaInterna>
</template>

<style scoped>
.tela-etiquetas {
  max-width: 36rem;
}
.campos {
  display: grid;
  gap: 0.5rem;
}
.campos label {
  display: grid;
  gap: 0.25rem;
}
input,
select,
button {
  min-height: var(--toque-min, 44px);
}
.lista {
  list-style: none;
  padding: 0;
}
.lista li {
  display: flex;
  justify-content: space-between;
  gap: 0.5rem;
  padding: 0.5rem 0;
  border-bottom: 1px solid var(--cor-borda);
}
.lista small {
  display: block;
  color: var(--cor-texto-suave);
}
.erro {
  color: var(--cor-erro);
}
.link {
  background: none;
  border: 0;
  text-decoration: underline;
}
.impressao {
  display: none;
}
@media print {
  :global(body *) {
    visibility: hidden;
  }
  .impressao,
  .impressao * {
    visibility: visible;
  }
  .impressao {
    display: block;
    position: absolute;
    inset: 0;
  }
  .etiqueta {
    width: 60mm;
    min-height: 40mm;
    padding: 2mm;
    display: flex;
    flex-direction: column;
    font-size: 10pt;
    page-break-after: always;
  }
  .etiqueta strong {
    font-size: 13pt;
    text-transform: uppercase;
  }
  .validade {
    font-weight: 700;
  }
}
</style>
