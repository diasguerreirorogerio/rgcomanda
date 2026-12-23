<script setup lang="ts">
/** Revisão do carrinho e envio. Erros por item vindos do servidor ficam em destaque. */
import { computed, reactive, ref, watch } from 'vue'
import { formatarReais } from '@/shared/formato'
import { paraDecimal } from '@/shared/dinheiro'
import { useCarrinho } from './carrinho'
import { deCentavos, formatarQuantidade, paraCentavos } from './centavos'
import HorarioPedido from './HorarioPedido.vue'
import type { ConfigOnline, DadosEntrega } from './tipos'

const props = defineProps<{
  enviando: boolean
  erro: string | null
  /** chave do item do carrinho → mensagem do servidor */
  errosItens: Record<string, string>
  pedeNome: boolean
  /** Pedido online: retirada ou entrega, com os dados de contato. */
  online?: ConfigOnline | null
  token?: string
  /** Loja fechada ou cozinha pausada: só dá para pedir com hora marcada. */
  soAgendado?: boolean
  fuso?: string
}>()
const emit = defineEmits<{ fechar: []; enviar: [entrega: DadosEntrega | null] }>()
const carrinho = useCarrinho()

// Dados de contato guardados só nesta aba (sessionStorage), para não
// redigitar se a pessoa voltar ao cardápio.
const CHAVE_CONTATO = 'rgc:contato'
function lerContato(): Partial<DadosEntrega> {
  try {
    return JSON.parse(sessionStorage.getItem(CHAVE_CONTATO) ?? '{}') ?? {}
  } catch {
    return {}
  }
}
const salvo = lerContato()
const form = reactive({
  modalidade: (salvo.modalidade ??
    (props.online?.retirada === false ? 'entrega' : 'retirada')) as DadosEntrega['modalidade'],
  nome: salvo.nome ?? '',
  telefone: salvo.telefone ?? '',
  endereco: salvo.endereco ?? '',
  complemento: salvo.complemento ?? '',
  bairro: salvo.bairro ?? '',
  referencia: salvo.referencia ?? '',
  pagar_com: (salvo.pagar_com ?? '') as '' | NonNullable<DadosEntrega['pagar_com']>,
})
const troco = ref('')
if (props.online && !props.online[form.modalidade]) {
  form.modalidade = props.online.retirada ? 'retirada' : 'entrega'
}
watch(form, () => {
  try {
    sessionStorage.setItem(CHAVE_CONTATO, JSON.stringify(form))
  } catch {
    /* modo privado: segue sem guardar */
  }
})

const taxaCentavos = computed(() => {
  if (!props.online || form.modalidade !== 'entrega') return 0
  const b = props.online.bairros.find((x) => x.nome === form.bairro)
  return b ? paraCentavos(b.taxa) : 0
})
const minimoCentavos = computed(() =>
  props.online ? paraCentavos(props.online.pedido_minimo) : 0,
)
const abaixoDoMinimo = computed(() => paraCentavos(carrinho.total) < minimoCentavos.value)
const totalComEntrega = computed(() =>
  deCentavos(paraCentavos(carrinho.total) + taxaCentavos.value),
)
const pagaNaHora = computed(() => props.online?.pagamento === 'na_entrega')
const trocoDecimal = computed(() =>
  pagaNaHora.value && form.pagar_com === 'dinheiro' && troco.value.trim()
    ? paraDecimal(troco.value)
    : null,
)
/** null = o quanto antes; '' = escolheu marcar e falta a hora. */
const horario = ref<string | null>(null)
const digitos = computed(() => form.telefone.replace(/\D/g, ''))
const faltando = computed<string | null>(() => {
  if (!props.online) return null
  if (form.nome.trim().length < 2) return 'Informe seu nome.'
  if (digitos.value.length < 10 || digitos.value.length > 13)
    return 'Informe um telefone com DDD.'
  if (form.modalidade === 'entrega') {
    if (!form.bairro) return 'Escolha o bairro.'
    if (form.endereco.trim().length < 3) return 'Informe o endereço.'
  }
  if (horario.value === '') return 'Escolha o horário.'
  if (pagaNaHora.value && form.pagar_com === 'dinheiro' && troco.value.trim()) {
    // Com cupom o total ainda pode cair: quem confere o valor é o servidor.
    if (trocoDecimal.value === null || Number(trocoDecimal.value) <= 0)
      return 'Informe o troco só com números, ex.: 50,00.'
  }
  return null
})
const prazo = computed(() =>
  form.modalidade === 'entrega'
    ? props.online?.tempo_entrega_min
    : props.online?.tempo_retirada_min,
)

function enviar(): void {
  if (!props.online) return emit('enviar', null)
  if (faltando.value || abaixoDoMinimo.value) return
  const entrega: DadosEntrega = {
    modalidade: form.modalidade,
    nome: form.nome.trim(),
    telefone: form.telefone.trim(),
  }
  if (form.modalidade === 'entrega') {
    Object.assign(entrega, {
      endereco: form.endereco.trim(),
      complemento: form.complemento.trim() || null,
      bairro: form.bairro,
      referencia: form.referencia.trim() || null,
    })
  }
  if (horario.value) entrega.agendado_para = horario.value
  if (pagaNaHora.value && form.pagar_com) entrega.pagar_com = form.pagar_com
  if (trocoDecimal.value) entrega.troco_para = trocoDecimal.value
  emit('enviar', entrega)
}
</script>

<template>
  <div class="fundo" @click.self="emit('fechar')">
    <section class="folha" role="dialog" aria-modal="true" aria-label="Seu pedido">
      <header class="topo">
        <h2>Seu pedido</h2>
        <button type="button" aria-label="Fechar" @click="emit('fechar')">✕</button>
      </header>
      <div class="corpo">
        <p v-if="!carrinho.itens.length" class="vazio">Seu carrinho está vazio.</p>
        <ul class="itens">
          <li
            v-for="i in carrinho.itens"
            :key="i.chave"
            class="item"
            :class="{ 'com-erro': errosItens[i.chave] }"
          >
            <div class="descricao">
              <strong>{{ i.nome }}</strong>
              <small v-if="i.opcoes_nomes.length">{{ i.opcoes_nomes.join(', ') }}</small>
              <small v-if="i.observacao" class="obs">Obs.: {{ i.observacao }}</small>
              <p v-if="errosItens[i.chave]" class="erro" role="alert">
                ⚠ {{ errosItens[i.chave] }}
              </p>
            </div>
            <div class="direita">
              <span>{{ formatarReais(i.preco_unitario) }}</span>
              <div class="contador" role="group" :aria-label="`Quantidade de ${i.nome}`">
                <button
                  type="button"
                  :aria-label="i.quantidade === '1' || i.unidade === 'kg' ? 'Remover' : 'Diminuir'"
                  @click="carrinho.alterarQuantidade(i.chave, -1)"
                >
                  {{ i.quantidade === '1' || i.unidade === 'kg' ? '🗑' : '−' }}
                </button>
                <output>{{ formatarQuantidade(i.quantidade, i.unidade) }}</output>
                <button
                  v-if="i.unidade === 'un'"
                  type="button"
                  aria-label="Aumentar"
                  @click="carrinho.alterarQuantidade(i.chave, 1)"
                >
                  +
                </button>
              </div>
            </div>
          </li>
        </ul>

        <template v-if="carrinho.itens.length">
          <label class="campo">
            <span>Observação para o pedido</span>
            <textarea
              :value="carrinho.observacao"
              maxlength="300"
              rows="2"
              @input="carrinho.definirObservacao(($event.target as HTMLTextAreaElement).value)"
            />
          </label>
          <fieldset v-if="online" class="online">
            <legend>Como você quer receber?</legend>
            <div class="modalidades" role="radiogroup">
              <label v-if="online.retirada" :class="{ ativo: form.modalidade === 'retirada' }">
                <input v-model="form.modalidade" type="radio" value="retirada" />
                🛍 Retirar no balcão
              </label>
              <label v-if="online.entrega" :class="{ ativo: form.modalidade === 'entrega' }">
                <input v-model="form.modalidade" type="radio" value="entrega" />
                🛵 Receber em casa
              </label>
            </div>
            <HorarioPedido
              v-if="online.agendamento && token"
              v-model="horario"
              :token="token"
              :modalidade="form.modalidade"
              :so-agendado="!!soAgendado"
              :fuso="fuso"
            />
            <p v-if="horario === null" class="nota">Fica pronto em cerca de {{ prazo }} min.</p>
            <label class="campo">
              <span>Seu nome</span>
              <input v-model="form.nome" maxlength="60" autocomplete="name" required />
            </label>
            <label class="campo">
              <span>Celular com DDD</span>
              <input
                v-model="form.telefone"
                type="tel"
                inputmode="tel"
                maxlength="20"
                autocomplete="tel"
                placeholder="(62) 99999-0000"
                required
              />
            </label>
            <template v-if="form.modalidade === 'entrega'">
              <label class="campo">
                <span>Bairro</span>
                <select v-model="form.bairro" required>
                  <option value="" disabled>Escolha o bairro</option>
                  <option v-for="b in online.bairros" :key="b.nome" :value="b.nome">
                    {{ b.nome }} · entrega {{ formatarReais(b.taxa) }}
                  </option>
                </select>
              </label>
              <label class="campo">
                <span>Endereço (rua e número)</span>
                <input
                  v-model="form.endereco"
                  maxlength="160"
                  autocomplete="street-address"
                  required
                />
              </label>
              <label class="campo">
                <span>Complemento (opcional)</span>
                <input v-model="form.complemento" maxlength="80" />
              </label>
              <label class="campo">
                <span>Ponto de referência (opcional)</span>
                <input v-model="form.referencia" maxlength="120" />
              </label>
            </template>
            <p class="nota">
              {{
                online.pagamento === 'pix'
                  ? online.aceita_cartao && online.aceita_pix
                    ? 'O pagamento é por Pix ou cartão, logo depois de enviar.'
                    : online.aceita_cartao
                      ? 'O pagamento é por cartão, logo depois de enviar.'
                      : 'O pagamento é por Pix, logo depois de enviar.'
                  : form.modalidade === 'entrega'
                    ? 'Você paga ao receber.'
                    : 'Você paga ao retirar.'
              }}
            </p>
            <template v-if="pagaNaHora">
              <label class="campo">
                <span>Como vai pagar? (opcional)</span>
                <select v-model="form.pagar_com" name="pagar-com">
                  <option value="">Decido na hora</option>
                  <option value="dinheiro">Dinheiro</option>
                  <option value="cartao">Cartão</option>
                  <option value="pix">Pix</option>
                </select>
              </label>
              <label v-if="form.pagar_com === 'dinheiro'" class="campo">
                <span>Troco para quanto? (vazio = não precisa)</span>
                <input
                  v-model="troco"
                  name="troco"
                  inputmode="decimal"
                  maxlength="8"
                  placeholder="Ex.: 50,00"
                />
              </label>
            </template>
          </fieldset>
          <label v-else class="campo">
            <span>Seu nome {{ pedeNome ? '(para chamarmos você)' : '(opcional)' }}</span>
            <input
              :value="carrinho.nomeCliente"
              maxlength="60"
              autocomplete="given-name"
              @input="carrinho.definirNome(($event.target as HTMLInputElement).value)"
            />
            <small v-if="!pedeNome">Com o nome, dá para ver quanto cada um pediu.</small>
          </label>
        </template>
      </div>
      <footer v-if="carrinho.itens.length" class="acoes">
        <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
        <template v-if="online && taxaCentavos">
          <p class="total parcial">
            <span>Itens</span>
            <span>{{ formatarReais(carrinho.total) }}</span>
          </p>
          <p class="total parcial">
            <span>Entrega</span>
            <span>{{ formatarReais(deCentavos(taxaCentavos)) }}</span>
          </p>
        </template>
        <p class="total">
          <span>Total</span>
          <strong>{{ formatarReais(online ? totalComEntrega : carrinho.total) }}</strong>
        </p>
        <p v-if="online && abaixoDoMinimo" class="erro" role="alert">
          O pedido mínimo é de {{ formatarReais(online.pedido_minimo) }}.
        </p>
        <p v-else-if="online && faltando" class="nota">{{ faltando }}</p>
        <p class="nota">O valor é conferido pela loja ao enviar.</p>
        <button
          class="primario"
          type="button"
          :disabled="enviando || (!!online && (!!faltando || abaixoDoMinimo))"
          @click="enviar"
        >
          {{ enviando ? 'Enviando…' : 'Enviar pedido' }}
        </button>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.online {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 0.5rem 0.75rem;
  margin: 0.75rem 0;
}
.online legend {
  font-weight: 600;
  padding: 0 0.25rem;
}
.modalidades {
  display: flex;
  gap: 0.5rem;
  flex-wrap: wrap;
}
.modalidades label {
  flex: 1;
  min-height: 44px;
  display: flex;
  align-items: center;
  gap: 0.5rem;
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 0.5rem 0.75rem;
  cursor: pointer;
}
.modalidades label.ativo {
  border: 2px solid var(--cor-primaria);
  font-weight: 600;
}
.campo select {
  min-height: 44px;
  font: inherit;
}
.total.parcial {
  font-size: 0.9rem;
  color: var(--cor-texto-suave);
  margin: 0;
}
.fundo {
  position: fixed;
  inset: 0;
  background: rgb(0 0 0 / 45%);
  display: flex;
  align-items: flex-end;
  justify-content: center;
  z-index: 20;
}
.folha {
  background: var(--cor-fundo);
  width: 100%;
  max-width: 560px;
  max-height: 92dvh;
  border-radius: 16px 16px 0 0;
  display: flex;
  flex-direction: column;
}
.topo {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0.5rem 0.5rem 0.5rem 1rem;
  border-bottom: 1px solid var(--cor-borda);
}
.topo h2 {
  margin: 0;
  font-size: 1.25rem;
}
.corpo {
  overflow-y: auto;
  padding: 0 1rem;
  flex: 1;
}
.vazio {
  text-align: center;
  color: var(--cor-texto-suave);
  padding: 2rem 0;
}
.itens {
  list-style: none;
  padding: 0;
}
.item {
  display: flex;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 0.75rem 0;
  border-bottom: 1px solid var(--cor-borda);
}
.item.com-erro {
  border: 2px solid var(--cor-erro);
  border-radius: var(--raio);
  padding: 0.75rem;
  margin: 0.5rem 0;
}
.descricao {
  display: flex;
  flex-direction: column;
  gap: 0.125rem;
}
.descricao small {
  color: var(--cor-texto-suave);
}
.direita {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 0.25rem;
}
.contador {
  display: flex;
  align-items: center;
  gap: 0.25rem;
}
.contador output {
  min-width: 2ch;
  text-align: center;
  font-weight: 700;
}
.campo {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  margin: 1rem 0 0;
}
textarea {
  font: inherit;
  padding: 0.5rem 0.75rem;
  border-radius: var(--raio);
  border: 1px solid var(--cor-borda-campo);
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
  margin: 0.25rem 0;
}
.acoes {
  padding: 0.75rem 1rem calc(0.75rem + env(safe-area-inset-bottom));
  border-top: 1px solid var(--cor-borda);
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.total {
  display: flex;
  justify-content: space-between;
  font-size: 1.125rem;
  margin: 0;
}
.nota {
  margin: 0;
  font-size: 0.8125rem;
  color: var(--cor-texto-suave);
}
</style>
