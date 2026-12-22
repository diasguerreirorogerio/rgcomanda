<script setup lang="ts">
/** Programa de fidelidade: o cliente informa o celular e ganha cashback nesta conta. */
import { ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { formatarReais } from '@/shared/formato'
import type { ConfigFidelidade, Sessao } from './tipos'

const props = defineProps<{
  token: string
  config: ConfigFidelidade
  sessao: Sessao
  cabecalhos: Record<string, string>
}>()
const emit = defineEmits<{ atualizada: [sessao: Sessao] }>()

const telefone = ref('')
const nascimento = ref('')
const codigoAmigo = ref('')
const copiado = ref(false)
const aceite = ref(false)
const enviando = ref(false)
const erro = ref<string | null>(null)

async function participar(): Promise<void> {
  if (enviando.value) return
  erro.value = null
  if (telefone.value.replace(/\D/g, '').length < 10) {
    erro.value = 'Informe o celular com DDD.'
    return
  }
  if (!aceite.value) {
    erro.value = 'Marque que concorda em participar.'
    return
  }
  enviando.value = true
  try {
    const s = await api<Sessao>(`/publico/${encodeURIComponent(props.token)}/fidelidade`, {
      method: 'POST',
      json: {
        telefone: telefone.value,
        aceite: true,
        ...(nascimento.value ? { nascimento: nascimento.value } : {}),
        ...(codigoAmigo.value.trim() ? { codigo_indicacao: codigoAmigo.value.trim() } : {}),
      },
      headers: props.cabecalhos,
    })
    emit('atualizada', s)
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível agora. Tente de novo.'
  } finally {
    enviando.value = false
  }
}

function temBonus(valor: string | undefined): boolean {
  return Number(valor ?? '0') > 0
}

async function copiarCodigo(codigo: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(codigo)
    copiado.value = true
  } catch {
    copiado.value = false
  }
}
</script>

<template>
  <section class="fidelidade" aria-labelledby="t-fidelidade">
    <template v-if="sessao.fidelidade">
      <h3 id="t-fidelidade">⭐ Cashback</h3>
      <p>
        Celular {{ sessao.fidelidade.telefone }} · saldo
        <strong>{{ formatarReais(sessao.fidelidade.saldo) }}</strong>
      </p>
      <p v-if="Number(sessao.fidelidade.previsto) > 0">
        Você ganha {{ formatarReais(sessao.fidelidade.previsto) }} quando a conta fechar.
      </p>
      <p v-if="sessao.fidelidade.pode_usar" class="dica">Para usar o saldo, peça no caixa.</p>
      <p v-if="sessao.fidelidade.codigo_indicacao" class="indicacao">
        Indique um amigo: no primeiro pedido dele você ganha
        {{ formatarReais(sessao.fidelidade.indicacao_bonus ?? '0') }}. Seu código é
        <strong>{{ sessao.fidelidade.codigo_indicacao }}</strong>
        <button type="button" class="link" @click="copiarCodigo(sessao.fidelidade.codigo_indicacao)">
          {{ copiado ? 'Copiado' : 'Copiar' }}
        </button>
      </p>
    </template>
    <form v-else @submit.prevent="participar">
      <h3 id="t-fidelidade">
        ⭐ Ganhe {{ config.pct.replace('.00', '').replace('.', ',') }}% de cashback
      </h3>
      <p class="dica">
        Informe seu celular e o valor volta como desconto na próxima visita.
        <template v-if="config.validade_dias">
          O saldo vale {{ config.validade_dias }} dias depois da última compra.
        </template>
      </p>
      <label class="campo">
        <span>Celular com DDD</span>
        <input
          v-model="telefone"
          type="tel"
          inputmode="tel"
          autocomplete="tel"
          maxlength="20"
          placeholder="(62) 99999-0000"
        />
      </label>
      <label v-if="config.aniversario" class="campo">
        <span>Data de nascimento (opcional, para ganhar um cupom no mês do aniversário)</span>
        <input v-model="nascimento" type="date" autocomplete="bday" />
      </label>
      <label v-if="temBonus(config.indicacao_bonus)" class="campo">
        <span>Código de quem indicou você (opcional)</span>
        <input v-model="codigoAmigo" maxlength="12" autocapitalize="characters" autocomplete="off" />
      </label>
      <label class="aceite">
        <input v-model="aceite" type="checkbox" />
        <span>
          Concordo em guardar meu celular para o programa de cashback desta loja (<RouterLink
            to="/privacidade"
            >privacidade</RouterLink
          >).
        </span>
      </label>
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
      <button type="submit" :disabled="enviando">
        {{ enviando ? 'Enviando…' : 'Participar' }}
      </button>
    </form>
  </section>
</template>

<style scoped>
.fidelidade {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 0.75rem 1rem;
  margin: 1rem 0;
}
h3 {
  margin: 0 0 0.25rem;
  font-size: 1.05rem;
}
.campo {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  margin: 0.5rem 0;
}
.campo input {
  min-height: 44px;
  font: inherit;
}
.aceite {
  display: flex;
  gap: 0.5rem;
  align-items: flex-start;
  margin: 0.5rem 0;
}
.aceite input {
  margin-top: 0.25rem;
  min-width: 20px;
  min-height: 20px;
}
.dica {
  color: var(--cor-texto-suave);
  margin: 0.25rem 0;
}
.erro {
  color: var(--cor-erro);
}
button {
  min-height: 44px;
}
</style>
