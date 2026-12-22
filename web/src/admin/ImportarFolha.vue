<script setup lang="ts">
/** Cardápio por planilha (CSV): baixar, editar no Excel e enviar com prévia. */
import { ref } from 'vue'
import { api } from '@/shared/api'
import { baixarCsv, mensagem } from './gestao/util'

interface Resultado {
  aplicado: boolean
  criar: number
  atualizar: number
  iguais: number
  categorias_novas: string[]
  erros: { linha: number; mensagem: string }[]
  total_erros: number
  mudancas: { linha: number; acao: 'criar' | 'atualizar'; nome: string; campos: string[] }[]
}

const emit = defineEmits<{ aplicado: [n: number]; fechar: [] }>()
const arquivo = ref<File | null>(null)
const previa = ref<Resultado | null>(null)
const erro = ref('')
const ocupado = ref(false)

async function baixar(): Promise<void> {
  erro.value = ''
  try {
    await baixarCsv('/admin/cardapio.csv', 'rgcomanda-cardapio.csv')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function escolher(e: Event): void {
  const campo = e.target as HTMLInputElement
  arquivo.value = campo.files?.[0] ?? null
  campo.value = '' // permite escolher de novo o mesmo arquivo, já corrigido
  previa.value = null
  if (arquivo.value) void enviar(false)
}

async function enviar(aplicar: boolean): Promise<void> {
  if (!arquivo.value) return
  erro.value = ''
  ocupado.value = true
  try {
    const corpo = new FormData()
    corpo.append('arquivo', arquivo.value)
    const r = await api<Resultado>(`/admin/cardapio/importar?aplicar=${aplicar}`, {
      method: 'POST',
      body: corpo,
    })
    if (r.aplicado) emit('aplicado', r.criar + r.atualizar)
    else previa.value = r
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    ocupado.value = false
  }
}
</script>

<template>
  <div class="fundo" @click.self="emit('fechar')" @keydown.esc="emit('fechar')">
    <section class="folha" role="dialog" aria-modal="true" aria-labelledby="t-planilha">
      <header>
        <h2 id="t-planilha">Cardápio por planilha</h2>
        <button type="button" aria-label="Fechar" @click="emit('fechar')">✕</button>
      </header>
      <ol>
        <li>
          <button type="button" @click="baixar">Baixar o cardápio atual (CSV)</button>
        </li>
        <li>Abra no Excel ou Google Planilhas, mude o que quiser e salve como CSV.</li>
        <li>
          <label>
            Envie o arquivo
            <input type="file" accept=".csv,text/csv" :disabled="ocupado" @change="escolher" />
          </label>
        </li>
      </ol>
      <p class="suave">
        Produto fora da planilha continua no cardápio. Para trocar o nome de um produto, use o
        código dele. Fotos e adicionais não mudam.
      </p>
      <p v-if="ocupado">Conferindo…</p>
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
      <template v-if="previa">
        <p>
          <strong>{{ arquivo?.name }}</strong>: {{ previa.criar }} para criar,
          {{ previa.atualizar }} para atualizar, {{ previa.iguais }} sem mudança.
          <template v-if="previa.categorias_novas.length">
            Categorias novas: {{ previa.categorias_novas.join(', ') }}.
          </template>
        </p>
        <div v-if="previa.total_erros" class="erro" role="alert">
          <p>Corrija {{ previa.total_erros }} linha(s) e envie de novo. Nada foi gravado.</p>
          <ul>
            <li v-for="e in previa.erros" :key="e.linha">Linha {{ e.linha }}: {{ e.mensagem }}</li>
          </ul>
        </div>
        <template v-else-if="previa.mudancas.length">
          <ul class="previa">
            <li v-for="m in previa.mudancas" :key="m.linha">
              <span>{{ m.nome }}</span>
              <span>{{ m.acao === 'criar' ? 'novo' : m.campos.join(', ') }}</span>
            </li>
          </ul>
          <button type="button" class="primario aplicar" :disabled="ocupado" @click="enviar(true)">
            Gravar no cardápio
          </button>
        </template>
        <p v-else>A planilha está igual ao cardápio.</p>
      </template>
    </section>
  </div>
</template>

<style scoped src="./folha.css"></style>
