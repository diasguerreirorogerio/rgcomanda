<script setup lang="ts">
/** Últimas contas fechadas: ver, reimprimir a conferência ou reabrir (gerente). */
import { ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { formatarDataHora, formatarReais } from '@/shared/formato'

interface Fechada {
  id: string
  identificador: string
  nome_cliente: string | null
  total: string
  fechada_em: string | null
}

const emit = defineEmits<{ abrir: [id: string] }>()
const aberto = ref(false)
const contas = ref<Fechada[]>([])
const erro = ref('')

async function carregar(): Promise<void> {
  erro.value = ''
  try {
    contas.value = await api<Fechada[]>('/caixa/fechadas?limite=30')
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível carregar.'
  }
}

function alternar(): void {
  aberto.value = !aberto.value
  if (aberto.value) void carregar()
}
</script>

<template>
  <div class="fechadas">
    <button type="button" :aria-expanded="aberto" @click="alternar">
      {{ aberto ? 'Esconder contas fechadas' : 'Ver contas fechadas' }}
    </button>
    <template v-if="aberto">
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
      <p v-else-if="!contas.length" class="vazio">Nenhuma conta fechada.</p>
      <ul>
        <li v-for="c in contas" :key="c.id">
          <button type="button" class="linha" @click="emit('abrir', c.id)">
            <span>
              <strong>{{ c.identificador }}</strong>
              <small>
                {{ c.fechada_em ? formatarDataHora(c.fechada_em) : ''
                }}<template v-if="c.nome_cliente"> · {{ c.nome_cliente }}</template>
              </small>
            </span>
            <span>{{ formatarReais(c.total) }}</span>
          </button>
        </li>
      </ul>
    </template>
  </div>
</template>

<style scoped>
.fechadas {
  margin-top: 1rem;
}
ul {
  list-style: none;
  margin: 0.5rem 0 0;
  padding: 0;
  display: grid;
  gap: 0.25rem;
}
.linha {
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.5rem;
  text-align: left;
}
.linha > span:first-child {
  display: grid;
}
small,
.vazio {
  color: var(--cor-texto-suave);
}
.erro {
  color: var(--cor-erro);
}
</style>
