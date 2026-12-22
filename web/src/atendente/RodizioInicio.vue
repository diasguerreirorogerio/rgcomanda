<script setup lang="ts">
/** Mesa livre: começa o rodízio (abre a conta) antes do primeiro pedido. */
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, ErroApi } from '@/shared/api'
import { formatarReais } from '@/shared/formato'

interface RodizioOpcao {
  id: string
  nome: string
  preco_adulto: string
  preco_crianca: string | null
}

const props = defineProps<{ pontoId: string }>()
const router = useRouter()
const aberto = ref(false)
const rodizios = ref<RodizioOpcao[]>([])
const sel = ref('')
const adultos = ref(2)
const criancas = ref(0)
const ocupado = ref(false)
const erro = ref<string | null>(null)
const escolhido = computed(() => rodizios.value.find((r) => r.id === sel.value))

async function abrir(): Promise<void> {
  aberto.value = !aberto.value
  if (!aberto.value) return
  try {
    rodizios.value = await api<RodizioOpcao[]>('/atendente/rodizios')
    sel.value = rodizios.value[0]?.id ?? ''
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível carregar os rodízios.'
  }
}

async function comecar(): Promise<void> {
  if (ocupado.value || !sel.value) return
  ocupado.value = true
  erro.value = null
  try {
    const s = await api<{ id: string }>(`/atendente/pontos/${props.pontoId}/rodizio`, {
      method: 'POST',
      json: { rodizio_id: sel.value, adultos: adultos.value || 0, criancas: criancas.value || 0 },
    })
    await router.push({ name: 'atendente-sessao', params: { id: s.id } })
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível começar o rodízio.'
  } finally {
    ocupado.value = false
  }
}
</script>

<template>
  <section class="rodizio">
    <button type="button" :aria-expanded="aberto" @click="abrir">Começar rodízio nesta mesa</button>
    <form v-if="aberto" @submit.prevent="comecar">
      <p v-if="!rodizios.length" class="vazio">Nenhum rodízio cadastrado (Admin › Gestão).</p>
      <template v-else>
        <label>
          Rodízio
          <select v-model="sel" required>
            <option v-for="r in rodizios" :key="r.id" :value="r.id">
              {{ r.nome }} · {{ formatarReais(r.preco_adulto) }}
            </option>
          </select>
        </label>
        <label>Adultos <input v-model.number="adultos" type="number" min="0" max="99" inputmode="numeric" /></label>
        <label v-if="escolhido?.preco_crianca !== null">
          Crianças <input v-model.number="criancas" type="number" min="0" max="99" inputmode="numeric" />
        </label>
        <button type="submit" class="primario" :disabled="ocupado">Começar</button>
      </template>
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    </form>
  </section>
</template>

<style scoped>
.rodizio {
  margin: 0.5rem 0 1rem;
}
form {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: flex-end;
  margin-top: 0.5rem;
}
.erro {
  color: var(--cor-erro);
}
</style>
