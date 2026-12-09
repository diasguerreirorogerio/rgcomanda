<script setup lang="ts">
/** Revisão do carrinho e envio. Erros por item vindos do servidor ficam em destaque. */
import { formatarReais } from '@/shared/formato'
import { useCarrinho } from './carrinho'
import { formatarQuantidade } from './centavos'

defineProps<{
  enviando: boolean
  erro: string | null
  /** chave do item do carrinho → mensagem do servidor */
  errosItens: Record<string, string>
  pedeNome: boolean
}>()
const emit = defineEmits<{ fechar: []; enviar: [] }>()
const carrinho = useCarrinho()
</script>

<template>
  <div class="fundo" @click.self="emit('fechar')">
    <section class="folha" role="dialog" aria-modal="true" aria-label="Seu pedido">
      <header class="topo">
        <h2>Seu pedido</h2>
        <button type="button" aria-label="Fechar" @click="emit('fechar')">✕</button>
      </header>
      <div class="corpo">
        <p v-if="!carrinho.itens.length" class="vazio">Seu carrinho está vazio.</p>
        <ul class="itens">
          <li
            v-for="i in carrinho.itens"
            :key="i.chave"
            class="item"
            :class="{ 'com-erro': errosItens[i.chave] }"
          >
            <div class="descricao">
              <strong>{{ i.nome }}</strong>
              <small v-if="i.opcoes_nomes.length">{{ i.opcoes_nomes.join(', ') }}</small>
              <small v-if="i.observacao" class="obs">Obs.: {{ i.observacao }}</small>
              <p v-if="errosItens[i.chave]" class="erro" role="alert">
                ⚠ {{ errosItens[i.chave] }}
              </p>
            </div>
            <div class="direita">
              <span>{{ formatarReais(i.preco_unitario) }}</span>
              <div class="contador" role="group" :aria-label="`Quantidade de ${i.nome}`">
                <button
                  type="button"
                  :aria-label="i.quantidade === '1' || i.unidade === 'kg' ? 'Remover' : 'Diminuir'"
                  @click="carrinho.alterarQuantidade(i.chave, -1)"
                >
                  {{ i.quantidade === '1' || i.unidade === 'kg' ? '🗑' : '−' }}
                </button>
                <output>{{ formatarQuantidade(i.quantidade, i.unidade) }}</output>
                <button
                  v-if="i.unidade === 'un'"
                  type="button"
                  aria-label="Aumentar"
                  @click="carrinho.alterarQuantidade(i.chave, 1)"
                >
                  +
                </button>
              </div>
            </div>
          </li>
        </ul>

        <template v-if="carrinho.itens.length">
          <label class="campo">
            <span>Observação para o pedido</span>
            <textarea
              :value="carrinho.observacao"
              maxlength="300"
              rows="2"
              @input="carrinho.definirObservacao(($event.target as HTMLTextAreaElement).value)"
            />
          </label>
          <label class="campo">
            <span>Seu nome {{ pedeNome ? '(para chamarmos você)' : '(opcional)' }}</span>
            <input
              :value="carrinho.nomeCliente"
              maxlength="60"
              autocomplete="given-name"
              @input="carrinho.definirNome(($event.target as HTMLInputElement).value)"
            />
          </label>
        </template>
      </div>
      <footer v-if="carrinho.itens.length" class="acoes">
        <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
        <p class="total">
          <span>Total</span>
          <strong>{{ formatarReais(carrinho.total) }}</strong>
        </p>
        <p class="nota">O valor é conferido pela loja ao enviar.</p>
        <button class="primario" type="button" :disabled="enviando" @click="emit('enviar')">
          {{ enviando ? 'Enviando…' : 'Enviar pedido' }}
        </button>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.fundo {
  position: fixed;
  inset: 0;
  background: rgb(0 0 0 / 45%);
  display: flex;
  align-items: flex-end;
  justify-content: center;
  z-index: 20;
}
.folha {
  background: var(--cor-fundo);
  width: 100%;
  max-width: 560px;
  max-height: 92dvh;
  border-radius: 16px 16px 0 0;
  display: flex;
  flex-direction: column;
}
.topo {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0.5rem 0.5rem 0.5rem 1rem;
  border-bottom: 1px solid var(--cor-borda);
}
.topo h2 {
  margin: 0;
  font-size: 1.25rem;
}
.corpo {
  overflow-y: auto;
  padding: 0 1rem;
  flex: 1;
}
.vazio {
  text-align: center;
  color: var(--cor-texto-suave);
  padding: 2rem 0;
}
.itens {
  list-style: none;
  padding: 0;
}
.item {
  display: flex;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 0.75rem 0;
  border-bottom: 1px solid var(--cor-borda);
}
.item.com-erro {
  border: 2px solid #b91c1c;
  border-radius: var(--raio);
  padding: 0.75rem;
  margin: 0.5rem 0;
}
.descricao {
  display: flex;
  flex-direction: column;
  gap: 0.125rem;
}
.descricao small {
  color: var(--cor-texto-suave);
}
.direita {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 0.25rem;
}
.contador {
  display: flex;
  align-items: center;
  gap: 0.25rem;
}
.contador output {
  min-width: 2ch;
  text-align: center;
  font-weight: 700;
}
.campo {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  margin: 1rem 0 0;
}
textarea {
  font: inherit;
  padding: 0.5rem 0.75rem;
  border-radius: var(--raio);
  border: 1px solid #a8a29e;
}
.erro {
  color: #b91c1c;
  font-weight: 600;
  margin: 0.25rem 0;
}
.acoes {
  padding: 0.75rem 1rem calc(0.75rem + env(safe-area-inset-bottom));
  border-top: 1px solid var(--cor-borda);
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.total {
  display: flex;
  justify-content: space-between;
  font-size: 1.125rem;
  margin: 0;
}
.nota {
  margin: 0;
  font-size: 0.8125rem;
  color: var(--cor-texto-suave);
}
</style>
