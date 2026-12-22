<script setup lang="ts">
/** Reajuste de preços em lote: mostra de/para antes de gravar. */
import { ref, watch } from 'vue'
import { api } from '@/shared/api'
import { paraDecimal } from '@/shared/dinheiro'
import { formatarReais } from '@/shared/formato'
import { mensagem } from './gestao/util'
import type { Categoria } from './tipos'

interface Mudanca {
  produto_id: string
  nome: string
  de: string
  para: string
}

const props = defineProps<{ categorias: Categoria[]; categoriaId: string | null }>()
const emit = defineEmits<{ aplicado: [n: number]; fechar: [] }>()

const categoria = ref(props.categoriaId ?? '')
const direcao = ref<'aumentar' | 'baixar'>('aumentar')
const tipo = ref<'pct' | 'valor'>('pct')
const valor = ref('')
const arredondamento = ref('10c')
const previa = ref<Mudanca[] | null>(null)
const erro = ref('')
const ocupado = ref(false)

// Mudou o pedido: a prévia antiga não vale mais.
watch([categoria, direcao, tipo, valor, arredondamento], () => (previa.value = null))

async function enviar(aplicar: boolean): Promise<void> {
  erro.value = ''
  const v = paraDecimal(valor.value)
  if (!v || Number(v) <= 0) {
    erro.value = 'Informe quanto mudar, por exemplo 8 ou 1,50.'
    return
  }
  ocupado.value = true
  try {
    const r = await api<{ mudancas: Mudanca[] }>('/admin/produtos/reajuste', {
      method: 'POST',
      json: {
        categoria_ids: categoria.value ? [categoria.value] : [],
        tipo: tipo.value,
        valor: direcao.value === 'baixar' ? `-${v}` : v,
        arredondamento: arredondamento.value,
        aplicar,
      },
    })
    if (aplicar) emit('aplicado', r.mudancas.length)
    else previa.value = r.mudancas
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    ocupado.value = false
  }
}
</script>

<template>
  <div class="fundo" @click.self="emit('fechar')" @keydown.esc="emit('fechar')">
    <section class="folha" role="dialog" aria-modal="true" aria-labelledby="t-reajuste">
      <header>
        <h2 id="t-reajuste">Reajustar preços</h2>
        <button type="button" aria-label="Fechar" @click="emit('fechar')">✕</button>
      </header>
      <form @submit.prevent="enviar(false)">
        <label>
          Produtos
          <select v-model="categoria">
            <option value="">Todas as categorias</option>
            <option v-for="c in categorias" :key="c.id" :value="c.id">{{ c.nome }}</option>
          </select>
        </label>
        <div class="linha">
          <label>
            O que fazer
            <select v-model="direcao">
              <option value="aumentar">Aumentar</option>
              <option value="baixar">Baixar</option>
            </select>
          </label>
          <label>
            Quanto
            <input v-model="valor" name="valor" inputmode="decimal" placeholder="8" required />
          </label>
          <label>
            Em
            <select v-model="tipo">
              <option value="pct">%</option>
              <option value="valor">R$</option>
            </select>
          </label>
        </div>
        <label>
          Arredondar para
          <select v-model="arredondamento">
            <option value="centavo">Não arredondar</option>
            <option value="5c">Múltiplos de 5 centavos</option>
            <option value="10c">Múltiplos de 10 centavos</option>
            <option value="50c">Múltiplos de 50 centavos</option>
            <option value="real">Real cheio</option>
            <option value="final90">Terminar em ,90</option>
          </select>
        </label>
        <button type="submit" :class="{ primario: !previa }" :disabled="ocupado">Ver prévia</button>
      </form>
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
      <template v-if="previa">
        <p v-if="!previa.length">Nenhum preço muda com esse reajuste.</p>
        <template v-else>
          <ul class="previa">
            <li v-for="m in previa" :key="m.produto_id">
              <span>{{ m.nome }}</span>
              <span>{{ formatarReais(m.de) }} → <strong>{{ formatarReais(m.para) }}</strong></span>
            </li>
          </ul>
          <p class="suave">Adicionais e pedidos já feitos não mudam.</p>
          <button type="button" class="primario aplicar" :disabled="ocupado" @click="enviar(true)">
            Mudar {{ previa.length }} {{ previa.length === 1 ? 'preço' : 'preços' }}
          </button>
        </template>
      </template>
    </section>
  </div>
</template>

<style scoped src="./folha.css"></style>
