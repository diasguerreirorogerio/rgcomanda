<script setup lang="ts">
/** Pedido online: retirada no balcão e entrega, com taxa por bairro e link de divulgação. */
import { computed, onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { copiarTexto } from '@/shared/pix/pix'

interface Bairro {
  nome: string
  taxa: string
}
interface ConfigOnline {
  ativo: boolean
  retirada: boolean
  entrega: boolean
  bairros: Bairro[]
  pedido_minimo: string
  tempo_retirada_min: number
  tempo_entrega_min: number
  pagamento: 'pix' | 'na_entrega'
  cartao: boolean
  agendamento: boolean
  agendamento_dias: number
  link?: string
  pix_ativo?: boolean
  cartao_ativo?: boolean
}

const cfg = ref<ConfigOnline | null>(null)
const erro = ref('')
const ok = ref('')
const salvando = ref(false)
const copiado = ref(false)
const novoNome = ref('')
const novaTaxa = ref('')

const semPix = computed(
  () =>
    cfg.value?.pagamento === 'pix' &&
    !cfg.value.pix_ativo &&
    !(cfg.value.cartao && cfg.value.cartao_ativo),
)

function mensagem(e: unknown): string {
  return e instanceof ErroApi ? e.message : 'Não foi possível salvar. Tente de novo.'
}

/** "5" ou "5,50" → "5.50" */
function normalizarValor(v: string): string | null {
  const bruto = v.trim()
  // "1.234,56" (digitado) ou "5.50" (vindo da API)
  const t = bruto.includes(',') ? bruto.replace(/\./g, '').replace(',', '.') : bruto
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return null
  return Number(t).toFixed(2)
}

async function carregar(): Promise<void> {
  try {
    cfg.value = await api<ConfigOnline>('/admin/online')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function adicionarBairro(): void {
  if (!cfg.value) return
  const nome = novoNome.value.trim()
  const taxa = normalizarValor(novaTaxa.value || '0')
  if (nome.length < 2 || taxa === null) {
    erro.value = 'Informe o nome do bairro e a taxa (ex.: 5,00).'
    return
  }
  if (cfg.value.bairros.some((b) => b.nome.toLowerCase() === nome.toLowerCase())) {
    erro.value = 'Esse bairro já está na lista.'
    return
  }
  erro.value = ''
  cfg.value.bairros.push({ nome, taxa })
  cfg.value.bairros.sort((a, b) => a.nome.localeCompare(b.nome, 'pt-BR'))
  novoNome.value = ''
  novaTaxa.value = ''
}

function removerBairro(i: number): void {
  cfg.value?.bairros.splice(i, 1)
}

async function salvar(): Promise<void> {
  if (!cfg.value) return
  const minimo = normalizarValor(String(cfg.value.pedido_minimo || '0'))
  const bairros = cfg.value.bairros.map((b) => ({ ...b, taxa: normalizarValor(String(b.taxa)) }))
  if (minimo === null || bairros.some((b) => b.taxa === null)) {
    erro.value = 'Confira os valores: use o formato 5,00.'
    return
  }
  salvando.value = true
  erro.value = ''
  ok.value = ''
  try {
    const { link: _l, pix_ativo: _p, cartao_ativo: _c, ...corpo } = cfg.value
    cfg.value = await api<ConfigOnline>('/admin/online', {
      method: 'PUT',
      json: { ...corpo, pedido_minimo: minimo, bairros },
    })
    ok.value = '✓ Pedido online salvo.'
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    salvando.value = false
  }
}

async function copiarLink(): Promise<void> {
  if (!cfg.value?.link) return
  copiado.value = await copiarTexto(cfg.value.link)
  setTimeout(() => (copiado.value = false), 2000)
}

onMounted(carregar)
</script>

<template>
  <section class="online">
    <h2>Pedido online</h2>
    <p class="dica">
      Clientes pedem pelo link da loja, sem estar na mesa: retiram no balcão ou recebem em casa. Os
      pedidos aparecem na cozinha, no atendente e no caixa como “Pedido online”.
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>

    <form v-if="cfg" class="bloco" @submit.prevent="salvar">
      <label class="marca">
        <input v-model="cfg.ativo" type="checkbox" />
        <strong>Receber pedidos online</strong>
      </label>

      <div v-if="cfg.ativo && cfg.link" class="link">
        <span>Link para divulgar (WhatsApp, Instagram, Google):</span>
        <code>{{ cfg.link }}</code>
        <button type="button" @click="copiarLink">
          {{ copiado ? '✓ Copiado' : 'Copiar link' }}
        </button>
      </div>

      <fieldset>
        <legend>Como o cliente recebe</legend>
        <label class="marca">
          <input v-model="cfg.retirada" type="checkbox" />
          Retirada no balcão
        </label>
        <label class="marca">
          <input v-model="cfg.entrega" type="checkbox" />
          Entrega (delivery)
        </label>
      </fieldset>

      <div class="grade">
        <label>
          Pedido mínimo (R$)
          <input v-model="cfg.pedido_minimo" inputmode="decimal" />
        </label>
        <label>
          Tempo para retirada (min)
          <input v-model.number="cfg.tempo_retirada_min" type="number" min="1" max="480" />
        </label>
        <label>
          Tempo de entrega (min)
          <input v-model.number="cfg.tempo_entrega_min" type="number" min="1" max="480" />
        </label>
        <label>
          Pagamento
          <select v-model="cfg.pagamento">
            <option value="pix">Pagar ao pedir (o pedido vai para a cozinha depois de pago)</option>
            <option value="na_entrega">Na retirada ou na entrega (a loja confirma o pedido)</option>
          </select>
        </label>
      </div>
      <label v-if="cfg.pagamento === 'pix'" class="linha">
        <input v-model="cfg.cartao" type="checkbox" />
        Aceitar também cartão online
        <small v-if="cfg.cartao && !cfg.cartao_ativo">(ligue o cartão em Integrações)</small>
      </label>
      <p v-if="semPix" class="aviso">
        Nem o Pix (Configurações e Pix) nem o cartão online (Integrações) estão prontos. Sem eles,
        os pedidos online esperam a confirmação da loja.
      </p>

      <label class="marca">
        <input v-model="cfg.agendamento" type="checkbox" name="agendamento" />
        Aceitar pedido com dia e hora marcados
      </label>
      <template v-if="cfg.agendamento">
        <label class="dias">
          Até quantos dias à frente (0 = só para hoje)
          <input v-model.number="cfg.agendamento_dias" type="number" min="0" max="14" />
        </label>
        <p class="dica">
          O cliente escolhe de 30 em 30 minutos, dentro do horário da loja, e pode pedir mesmo com a
          loja fechada. Na cozinha, o pedido fica em “Agendados” e entra na fila sozinho na hora de
          preparar.
        </p>
      </template>

      <fieldset v-if="cfg.entrega">
        <legend>Bairros atendidos e taxa de entrega</legend>
        <p v-if="!cfg.bairros.length" class="dica">Cadastre ao menos um bairro.</p>
        <ul class="bairros">
          <li v-for="(b, i) in cfg.bairros" :key="b.nome">
            <span>{{ b.nome }}</span>
            <label class="taxa">
              <span class="sr">Taxa de {{ b.nome }}</span>
              R$ <input v-model="b.taxa" inputmode="decimal" />
            </label>
            <button type="button" :aria-label="`Remover ${b.nome}`" @click="removerBairro(i)">
              Remover
            </button>
          </li>
        </ul>
        <div class="novo">
          <label>
            Bairro
            <input v-model="novoNome" maxlength="60" @keydown.enter.prevent="adicionarBairro" />
          </label>
          <label>
            Taxa (R$)
            <input
              v-model="novaTaxa"
              inputmode="decimal"
              placeholder="5,00"
              @keydown.enter.prevent="adicionarBairro"
            />
          </label>
          <button type="button" @click="adicionarBairro">Adicionar bairro</button>
        </div>
      </fieldset>

      <div class="acoes">
        <button class="primario" type="submit" :disabled="salvando">
          {{ salvando ? 'Salvando…' : 'Salvar' }}
        </button>
        <span v-if="ok" class="ok" role="status">{{ ok }}</span>
      </div>
    </form>
  </section>
</template>

<style scoped>
.bloco {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
  max-width: 760px;
}
label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.marca {
  flex-direction: row;
  align-items: center;
  gap: 0.5rem;
  min-height: var(--toque-min, 44px);
}
fieldset {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
}
.grade {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 0.75rem;
  align-items: end;
}
.link {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: center;
  background: var(--cor-primaria-fundo);
  border-radius: var(--raio);
  padding: 0.75rem;
}
.link code {
  word-break: break-all;
  font-weight: 600;
}
.bairros {
  list-style: none;
  padding: 0;
  margin: 0;
}
.bairros li {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  padding: 0.375rem 0;
  border-bottom: 1px solid var(--cor-borda);
}
.bairros li > span {
  flex: 1;
}
.taxa {
  flex-direction: row;
  align-items: center;
}
.taxa input {
  width: 6rem;
}
.novo {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: end;
  margin-top: 0.75rem;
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
  color: var(--cor-aviso);
}
.erro {
  color: var(--cor-erro);
}
.ok {
  color: var(--cor-sucesso);
}
.acoes {
  display: flex;
  gap: 1rem;
  align-items: center;
}
</style>
