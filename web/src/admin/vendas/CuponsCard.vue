<script setup lang="ts">
/** Cupons de desconto que o cliente digita no celular ou o caixa aplica na conta. */
import { ref } from 'vue'
import { api } from '@/shared/api'
import { paraDecimal } from '@/shared/dinheiro'
import { formatarDataHora, formatarReais } from '@/shared/formato'
import { mensagem } from '../integracoes/util'

interface Cupom {
  id: string
  codigo: string
  descricao: string | null
  tipo: 'percentual' | 'valor'
  valor: string
  pedido_minimo: string
  valido_ate: string | null
  limite_usos: number | null
  usos: number
  ativo: boolean
}

const lista = ref<Cupom[]>([])
const erro = ref('')
const novo = ref({ codigo: '', descricao: '', tipo: 'percentual' as Cupom['tipo'], valor: '', minimo: '', ate: '', limite: '' })

async function carregar(): Promise<void> {
  try {
    lista.value = await api<Cupom[]>('/admin/cupons')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function criar(): Promise<void> {
  const n = novo.value
  const valor = paraDecimal(n.valor)
  if (!valor) {
    erro.value = 'Informe o valor do desconto.'
    return
  }
  erro.value = ''
  try {
    await api('/admin/cupons', {
      method: 'POST',
      json: {
        codigo: n.codigo,
        descricao: n.descricao || null,
        tipo: n.tipo,
        valor,
        pedido_minimo: paraDecimal(n.minimo) ?? '0.00',
        valido_ate: n.ate ? new Date(`${n.ate}T23:59:59`).toISOString() : null,
        limite_usos: n.limite ? Number(n.limite) : null,
        ativo: true,
      },
    })
    novo.value = { codigo: '', descricao: '', tipo: 'percentual', valor: '', minimo: '', ate: '', limite: '' }
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function alternar(c: Cupom): Promise<void> {
  try {
    const { id: _i, usos: _u, ...corpo } = c
    await api(`/admin/cupons/${c.id}`, { method: 'PUT', json: { ...corpo, ativo: !c.ativo } })
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function apagar(c: Cupom): Promise<void> {
  if (!window.confirm(`Apagar o cupom ${c.codigo}? Se já foi usado, ele só é desativado.`)) return
  try {
    await api(`/admin/cupons/${c.id}`, { method: 'DELETE' })
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

void carregar()
</script>

<template>
  <section class="cartao" aria-labelledby="t-cupons">
    <h3 id="t-cupons">Cupons</h3>
    <p class="dica">Um cupom por conta. O desconto vale sobre o subtotal dos itens.</p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <table v-if="lista.length" class="tabela">
      <tbody>
        <tr v-for="c in lista" :key="c.id" :class="{ inativo: !c.ativo }">
          <td><strong>{{ c.codigo }}</strong></td>
          <td>{{ c.tipo === 'percentual' ? `${c.valor.replace('.', ',')}%` : formatarReais(c.valor) }}</td>
          <td>
            <small v-if="Number(c.pedido_minimo)">mínimo {{ formatarReais(c.pedido_minimo) }} · </small>
            <small v-if="c.valido_ate">até {{ formatarDataHora(c.valido_ate) }} · </small>
            <small>{{ c.usos }}{{ c.limite_usos ? ` de ${c.limite_usos}` : '' }} usos</small>
          </td>
          <td>
            <button type="button" class="link" @click="alternar(c)">{{ c.ativo ? 'pausar' : 'ativar' }}</button>
            <button type="button" class="link" @click="apagar(c)">apagar</button>
          </td>
        </tr>
      </tbody>
    </table>
    <form class="campos novo-cupom" @submit.prevent="criar">
      <label>Código <input v-model="novo.codigo" maxlength="30" required placeholder="BEMVINDO10" /></label>
      <label>Descrição <input v-model="novo.descricao" maxlength="120" placeholder="opcional" /></label>
      <label>
        Tipo
        <select v-model="novo.tipo">
          <option value="percentual">Percentual</option>
          <option value="valor">Valor em R$</option>
        </select>
      </label>
      <label>{{ novo.tipo === 'percentual' ? 'Percentual' : 'Valor (R$)' }} <input v-model="novo.valor" inputmode="decimal" required /></label>
      <label>Pedido mínimo (R$) <input v-model="novo.minimo" inputmode="decimal" placeholder="0,00" /></label>
      <label>Válido até <input v-model="novo.ate" type="date" /></label>
      <label>Limite de usos <input v-model="novo.limite" type="number" min="1" placeholder="sem limite" /></label>
      <button type="submit" class="primario">Criar cupom</button>
    </form>
  </section>
</template>
