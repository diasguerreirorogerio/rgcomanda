<script setup lang="ts">
/** Pedidos já enviados neste ponto e o total da conta. */
import { formatarHora, formatarReais, quandoAbre } from '@/shared/formato'
import { deCentavos, formatarQuantidade, paraCentavos } from './centavos'
import { porPessoa } from './porPessoa'
import { STATUS_PEDIDO, type Pedido, type Sessao } from './tipos'

defineProps<{ sessao: Sessao; fuso?: string; atualizando: boolean; podeRepetir?: boolean }>()
const emit = defineEmits<{ atualizar: []; repetir: [p: Pedido] }>()
</script>

<template>
  <section class="conta" aria-labelledby="titulo-conta">
    <header>
      <h2 id="titulo-conta">Pedidos enviados</h2>
      <button type="button" :disabled="atualizando" @click="emit('atualizar')">
        {{ atualizando ? 'Atualizando…' : 'Atualizar' }}
      </button>
    </header>
    <p v-if="sessao.entrega" class="entrega">
      <template v-if="sessao.entrega.modalidade === 'entrega'">
        🛵 Entrega para {{ sessao.entrega.nome }}: {{ sessao.entrega.endereco }}
        <template v-if="sessao.entrega.complemento">, {{ sessao.entrega.complemento }}</template>
        · {{ sessao.entrega.bairro }}
      </template>
      <template v-else>🛍 Retirada no balcão · {{ sessao.entrega.nome }}</template>
      <template v-if="sessao.entrega.agendado_para">
        <br />🕒 Marcado para {{ quandoAbre(sessao.entrega.agendado_para, fuso) }}
      </template>
    </p>
    <ol class="pedidos">
      <li v-for="p in sessao.pedidos" :key="p.id" class="pedido">
        <div class="linha">
          <strong>
            Pedido {{ String(p.numero).padStart(3, '0') }}<template v-if="p.nome_cliente"> · {{ p.nome_cliente }}</template>
          </strong>
          <span class="status" :class="p.status">{{ STATUS_PEDIDO[p.status] ?? p.status }}</span>
        </div>
        <small>{{ formatarHora(p.criado_em, fuso) }}</small>
        <ul>
          <li v-for="i in p.itens" :key="i.id" :class="{ cancelado: i.status === 'cancelado' }">
            {{ formatarQuantidade(i.quantidade, i.unidade) }}× {{ i.nome }}
            <small v-if="i.adicionais.length">({{ i.adicionais.map((a) => a.nome).join(', ') }})</small>
            <small v-if="i.observacao">· {{ i.observacao }}</small>
            <span class="valor">{{ i.cortesia ? 'Cortesia' : i.rodizio && Number(i.total) === 0 ? 'Rodízio' : formatarReais(i.total) }}</span>
          </li>
        </ul>
        <button
          v-if="podeRepetir && p.itens.some((i) => i.status !== 'cancelado')"
          type="button"
          class="repetir"
          @click="emit('repetir', p)"
        >
          ↻ Pedir de novo
        </button>
      </li>
    </ol>
    <section v-if="porPessoa(sessao.pedidos).length" class="por-pessoa" aria-label="Por pessoa">
      <h3>Por pessoa</h3>
      <ul>
        <li v-for="g in porPessoa(sessao.pedidos)" :key="g.nome">
          <span>{{ g.nome }}</span><span>{{ formatarReais(g.total) }}</span>
        </li>
      </ul>
      <small>Só os itens de cada um, sem taxas nem descontos.</small>
    </section>
    <dl class="totais">
      <div><dt>Subtotal</dt><dd>{{ formatarReais(sessao.subtotal) }}</dd></div>
      <div v-if="sessao.rodizio">
        <dt>
          Rodízio {{ sessao.rodizio.nome }} ({{ sessao.rodizio.adultos }}
          {{ sessao.rodizio.adultos === 1 ? 'adulto' : 'adultos'
          }}<template v-if="sessao.rodizio.criancas">
            e {{ sessao.rodizio.criancas }}
            {{ sessao.rodizio.criancas === 1 ? 'criança' : 'crianças' }}</template
          >)
        </dt>
        <dd>{{ formatarReais(sessao.rodizio.valor) }}</dd>
      </div>
      <div v-if="paraCentavos(sessao.couvert ?? '0') !== 0">
        <dt>Couvert artístico</dt>
        <dd>{{ formatarReais(sessao.couvert!) }}</dd>
      </div>
      <div v-if="paraCentavos(sessao.consumacao_complemento ?? '0') !== 0">
        <dt>Consumação mínima (complemento)</dt>
        <dd>{{ formatarReais(sessao.consumacao_complemento!) }}</dd>
      </div>
      <div v-if="paraCentavos(sessao.taxa_servico) !== 0">
        <dt>Taxa de serviço (opcional)</dt>
        <dd>{{ formatarReais(sessao.taxa_servico) }}</dd>
      </div>
      <div v-if="paraCentavos(sessao.taxa_entrega ?? '0') !== 0">
        <dt>Taxa de entrega</dt>
        <dd>{{ formatarReais(sessao.taxa_entrega!) }}</dd>
      </div>
      <div v-if="paraCentavos(sessao.desconto) !== 0">
        <dt>Desconto</dt>
        <dd>− {{ formatarReais(sessao.desconto) }}</dd>
      </div>
      <div v-if="paraCentavos(sessao.cupom_desconto ?? '0') !== 0">
        <dt>Cupom {{ sessao.cupom_codigo }}</dt>
        <dd>− {{ formatarReais(sessao.cupom_desconto!) }}</dd>
      </div>
      <div v-if="paraCentavos(sessao.cashback_usado ?? '0') !== 0">
        <dt>Cashback usado</dt>
        <dd>− {{ formatarReais(sessao.cashback_usado!) }}</dd>
      </div>
      <div class="total"><dt>Total</dt><dd>{{ formatarReais(sessao.total) }}</dd></div>
      <template v-if="paraCentavos(sessao.total_pago) > 0">
        <div class="pago"><dt>Já pago</dt><dd>− {{ formatarReais(sessao.total_pago) }}</dd></div>
        <div class="falta">
          <dt>Falta pagar</dt>
          <dd>
            {{
              formatarReais(
                deCentavos(Math.max(0, paraCentavos(sessao.total) - paraCentavos(sessao.total_pago))),
              )
            }}
          </dd>
        </div>
      </template>
    </dl>
  </section>
</template>

<style scoped>
.por-pessoa {
  background: var(--cor-fundo-suave);
  border-radius: var(--raio);
  padding: 0.5rem 0.75rem;
  margin: 0.75rem 0;
}
.por-pessoa h3 {
  margin: 0;
  font-size: 1rem;
}
.por-pessoa ul {
  list-style: none;
  margin: 0.25rem 0;
  padding: 0;
}
.por-pessoa li {
  display: flex;
  justify-content: space-between;
  gap: 0.5rem;
}
.entrega {
  background: var(--cor-fundo-suave);
  border-radius: var(--raio);
  padding: 0.5rem 0.75rem;
  margin: 0.5rem 0;
}
.totais .pago {
  color: var(--cor-sucesso);
}
.totais .falta {
  font-weight: 700;
}
.conta header {
  margin-top: 1rem;
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.conta h2 {
  font-size: 1.125rem;
  margin: 0;
}
.pedidos {
  list-style: none;
  padding: 0;
}
.pedido {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 0.75rem;
  margin-bottom: 0.5rem;
}
.linha {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.status {
  font-size: 0.8125rem;
  font-weight: 600;
  padding: 0.125rem 0.5rem;
  border-radius: 999px;
  background: var(--cor-fundo-suave);
}
.status.pronto,
.status.entregue {
  background: var(--cor-sucesso-fundo);
  color: var(--cor-sucesso);
}
.status.aguardando_confirmacao,
.status.aguardando_pagamento {
  background: var(--cor-aviso-fundo);
  color: var(--cor-aviso);
}
.status.cancelado {
  background: var(--cor-erro-fundo);
  color: var(--cor-erro);
}
.pedido ul {
  list-style: none;
  padding: 0;
  margin: 0.5rem 0 0;
}
.pedido li {
  display: flex;
  gap: 0.25rem;
  flex-wrap: wrap;
}
.pedido li small {
  color: var(--cor-texto-suave);
}
.repetir {
  margin-top: 0.5rem;
}
.valor {
  margin-left: auto;
}
.cancelado {
  text-decoration: line-through;
  color: var(--cor-texto-suave);
}
.totais div {
  display: flex;
  justify-content: space-between;
}
.totais dd {
  margin: 0;
}
.totais .total {
  font-weight: 700;
  font-size: 1.125rem;
  border-top: 1px solid var(--cor-borda);
  padding-top: 0.5rem;
  margin-top: 0.25rem;
}
</style>
