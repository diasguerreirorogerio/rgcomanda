<script setup lang="ts">
/**
 * Cupom de aniversário: no começo de cada mês, quem faz aniversário ganha um
 * cupom e recebe por WhatsApp (se a loja usa o aviso por WhatsApp).
 */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { mensagem } from './integracoes/util'

interface Config {
  ativo: boolean
  tipo: 'percentual' | 'valor'
  valor: string
  pedido_minimo: string
  texto: string
}

const cfg = ref<Config | null>(null)
const erro = ref('')
const ok = ref('')
const salvando = ref(false)

async function carregar(): Promise<void> {
  try {
    cfg.value = await api<Config>('/admin/fidelidade/aniversario')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function salvar(): Promise<void> {
  if (!cfg.value) return
  erro.value = ''
  ok.value = ''
  salvando.value = true
  try {
    const r = await api<Config & { cupons_gerados: number }>('/admin/fidelidade/aniversario', {
      method: 'PUT',
      json: {
        ...cfg.value,
        valor: cfg.value.valor.replace(',', '.'),
        pedido_minimo: (cfg.value.pedido_minimo || '0').replace(',', '.'),
      },
    })
    const { cupons_gerados, ...resto } = r
    cfg.value = resto
    ok.value = cupons_gerados
      ? `Salvo. ${cupons_gerados} aniversariante(s) deste mês já ganharam o cupom.`
      : 'Salvo.'
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    salvando.value = false
  }
}

onMounted(carregar)
</script>

<template>
  <form v-if="cfg" class="bloco" @submit.prevent="salvar">
    <h3>🎂 Cupom de aniversário</h3>
    <p class="dica">
      O cadastro de cashback passa a pedir a data de nascimento (opcional). No mês do aniversário o
      cliente ganha um cupom que vale até o fim do mês.
    </p>
    <label class="marca">
      <input v-model="cfg.ativo" type="checkbox" />
      <strong>Cupom de aniversário ligado</strong>
    </label>
    <div class="grade">
      <label>
        Tipo de desconto
        <select v-model="cfg.tipo">
          <option value="percentual">Porcentagem</option>
          <option value="valor">Valor em R$</option>
        </select>
      </label>
      <label>
        {{ cfg.tipo === 'percentual' ? 'Desconto (%)' : 'Desconto (R$)' }}
        <input v-model="cfg.valor" inputmode="decimal" />
      </label>
      <label>
        Pedido mínimo (R$)
        <input v-model="cfg.pedido_minimo" inputmode="decimal" />
      </label>
    </div>
    <label>
      Mensagem do WhatsApp
      <textarea v-model="cfg.texto" rows="3" maxlength="500" />
      <small class="dica">Use {nome}, {loja}, {cupom}, {desconto} e {validade}.</small>
    </label>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <div class="acoes">
      <button class="primario" type="submit" :disabled="salvando">
        {{ salvando ? 'Salvando…' : 'Salvar' }}
      </button>
      <span v-if="ok" class="ok" role="status">{{ ok }}</span>
    </div>
  </form>
</template>

<style scoped>
.bloco {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
  max-width: 760px;
  margin: 1.5rem 0;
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
.grade {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 0.75rem;
  align-items: end;
}
.acoes {
  display: flex;
  gap: 1rem;
  align-items: center;
}
.dica {
  color: var(--cor-texto-suave);
}
.erro {
  color: var(--cor-erro);
}
.ok {
  color: var(--cor-sucesso);
}
</style>
