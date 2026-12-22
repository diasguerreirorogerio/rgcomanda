<script setup lang="ts">
/** Ponto do funcionário: marcar entrada e saída e ver as marcações de hoje. */
import { onMounted, ref } from 'vue'
import AreaInterna from '@/shared/components/AreaInterna.vue'
import { api, ErroApi } from '@/shared/api'

interface Registro {
  id: string
  tipo: 'entrada' | 'saida'
  hora_local: string
  origem: 'app' | 'ajuste'
  cancelado: boolean
}

interface Situacao {
  proximo: 'entrada' | 'saida'
  trabalhando: boolean
  hoje: Registro[]
}

const situacao = ref<Situacao | null>(null)
const erro = ref<string | null>(null)
const ok = ref<string | null>(null)
const ocupado = ref(false)

async function carregar(): Promise<void> {
  try {
    situacao.value = await api<Situacao>('/ponto')
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível carregar o ponto.'
  }
}

async function marcar(): Promise<void> {
  if (!situacao.value || ocupado.value) return
  ocupado.value = true
  erro.value = null
  ok.value = null
  try {
    const r = await api<Situacao & { registro: Registro }>('/ponto', {
      method: 'POST',
      json: { tipo: situacao.value.proximo },
    })
    situacao.value = r
    ok.value = `${r.registro.tipo === 'entrada' ? 'Entrada' : 'Saída'} marcada às ${r.registro.hora_local.slice(-5)}.`
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível marcar. Tente de novo.'
    await carregar()
  } finally {
    ocupado.value = false
  }
}

onMounted(carregar)
</script>

<template>
  <AreaInterna titulo="Ponto" cartao>
    <section class="ponto">
      <template v-if="situacao">
        <p class="estado">{{ situacao.trabalhando ? 'Você está trabalhando.' : 'Você está fora do turno.' }}</p>
        <button type="button" class="primario grande" :disabled="ocupado" @click="marcar">
          Marcar {{ situacao.proximo === 'entrada' ? 'entrada' : 'saída' }}
        </button>
        <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
        <h3>Hoje</h3>
        <p v-if="!situacao.hoje.length" class="vazio">Nenhuma marcação hoje.</p>
        <ul v-else>
          <li v-for="r in situacao.hoje" :key="r.id" :class="{ cancelado: r.cancelado }">
            {{ r.tipo === 'entrada' ? 'Entrada' : 'Saída' }} · {{ r.hora_local.slice(-5) }}
            <small v-if="r.origem === 'ajuste'">(ajuste do gerente)</small>
            <small v-if="r.cancelado">(cancelada)</small>
          </li>
        </ul>
        <p class="dica">Esqueceu de marcar? Fale com o gerente para lançar o ajuste.</p>
      </template>
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    </section>
  </AreaInterna>
</template>

<style scoped>
.ponto {
  max-width: 28rem;
  margin: 1rem auto;
  text-align: center;
}
.grande {
  font-size: 1.25rem;
  padding: 1rem 2rem;
  min-height: 56px;
}
ul {
  list-style: none;
  padding: 0;
}
.cancelado {
  text-decoration: line-through;
  opacity: 0.7;
}
.erro {
  color: var(--cor-erro);
}
.dica,
.vazio {
  color: var(--cor-texto-suave, #555);
}
</style>
