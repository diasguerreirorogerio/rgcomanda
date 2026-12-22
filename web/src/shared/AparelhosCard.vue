<script setup lang="ts">
/** Onde a conta do usuário está aberta, com opção de encerrar os outros acessos. */
import { computed, onMounted, ref } from 'vue'
import { api, ErroApi } from './api'
import { formatarDataHora } from './formato'

interface Aparelho {
  id: string
  aparelho: string | null
  entrou_em: string
  ultimo_uso_em: string
  atual: boolean
}

const lista = ref<Aparelho[]>([])
const erro = ref('')
const ok = ref('')
const ocupado = ref(false)
const outros = computed(() => lista.value.filter((a) => !a.atual))

async function carregar(): Promise<void> {
  lista.value = await api<Aparelho[]>('/auth/aparelhos')
}

async function executar(fn: () => Promise<void>): Promise<void> {
  erro.value = ''
  ok.value = ''
  ocupado.value = true
  try {
    await fn()
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível concluir.'
  } finally {
    ocupado.value = false
  }
}

const encerrar = (a: Aparelho) =>
  executar(async () => {
    await api(`/auth/aparelhos/${a.id}`, { method: 'DELETE' })
    ok.value = 'Acesso encerrado.'
    await carregar()
  })

const encerrarOutros = () =>
  executar(async () => {
    await api('/auth/aparelhos/encerrar-outros', { method: 'POST' })
    ok.value = 'Os outros acessos foram encerrados.'
    await carregar()
  })

onMounted(() => executar(carregar))
</script>

<template>
  <section class="aparelhos" aria-labelledby="t-aparelhos">
    <h2 id="t-aparelhos">Aparelhos conectados</h2>
    <p v-if="erro" class="erro" role="alert">{{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
    <ul>
      <li v-for="a in lista" :key="a.id">
        <span>
          <strong>{{ a.aparelho ?? 'Aparelho não identificado' }}</strong>
          <small v-if="a.atual">Este aparelho</small>
          <small>Entrou em {{ formatarDataHora(a.entrou_em) }}</small>
          <small>Último uso em {{ formatarDataHora(a.ultimo_uso_em) }}</small>
        </span>
        <button v-if="!a.atual" type="button" :disabled="ocupado" @click="encerrar(a)">
          Encerrar
        </button>
      </li>
    </ul>
    <button v-if="outros.length > 1" type="button" :disabled="ocupado" @click="encerrarOutros">
      Encerrar todos os outros
    </button>
    <p class="dica">
      Não reconhece algum? Encerre o acesso e troque a senha. O aparelho encerrado pode levar até 30
      minutos para sair.
    </p>
  </section>
</template>

<style scoped>
.aparelhos {
  display: grid;
  gap: 0.5rem;
  width: min(360px, 100%);
  margin-top: 1.5rem;
}
h2 {
  margin: 0;
  font-size: 1.1rem;
}
ul {
  list-style: none;
  margin: 0;
  padding: 0;
}
li {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.75rem;
  padding: 0.5rem 0;
  border-bottom: 1px solid var(--cor-borda);
}
li span {
  display: grid;
}
small,
.dica {
  color: var(--cor-texto-suave);
}
p {
  margin: 0;
}
.erro {
  color: var(--cor-erro);
}
.ok {
  color: var(--cor-sucesso);
}
</style>
