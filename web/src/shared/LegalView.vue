<script setup lang="ts">
/**
 * Termos de uso e política de privacidade do cardápio digital (/termos e
 * /privacidade). Texto-base: cada loja é a controladora dos dados dos seus
 * clientes; a RG Connect opera o sistema em nome dela.
 */
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import RodapeMarca from './components/RodapeMarca.vue'
import { BRAND } from './brand'

const props = defineProps<{ tipo: 'termos' | 'privacidade' }>()
const router = useRouter()
const titulo = computed(() => (props.tipo === 'termos' ? 'Termos de uso' : 'Política de privacidade'))
const ATUALIZADO = '09/12/2026'

function voltar(): void {
  if (window.history.length > 1) router.back()
  else router.push('/')
}
</script>

<template>
  <main class="legal">
    <button type="button" class="link voltar" @click="voltar">← Voltar</button>
    <h1>{{ titulo }}</h1>
    <p class="data">Atualizado em {{ ATUALIZADO }}</p>

    <template v-if="tipo === 'termos'">
      <p>
        O {{ BRAND.produto }} é o cardápio digital usado pelo estabelecimento onde você está. Ele é
        fornecido pela {{ BRAND.empresa }} e operado por cada estabelecimento (a "loja").
      </p>
      <h2>1. O que o cardápio faz</h2>
      <p>
        Pelo QR Code você consulta produtos e preços, envia pedidos para a loja, acompanha o
        preparo, chama o atendente, pede a conta e, quando a loja oferece, paga por Pix.
      </p>
      <h2>2. Pedidos e preços</h2>
      <ul>
        <li>O pedido só vale depois de aparecer como enviado, com número.</li>
        <li>
          Preços, disponibilidade e taxa de serviço são definidos pela loja. Vale o preço mostrado
          no momento do envio, calculado pelo sistema da loja.
        </li>
        <li>A loja pode recusar ou cancelar pedidos, por exemplo se um produto acabar.</li>
        <li>Envie pedidos só para a mesa ou balcão onde você está.</li>
      </ul>
      <h2>3. Pagamento</h2>
      <p>
        O Pix é processado pelo banco ou instituição de pagamento da loja. Um pagamento só é
        considerado feito quando o banco confirma. Dúvidas sobre cobrança, troco, nota fiscal ou
        devolução devem ser tratadas com a loja. A conferência de conta exibida no sistema
        <strong>não é documento fiscal</strong>.
      </p>
      <h2>4. Uso adequado</h2>
      <p>
        É proibido enviar pedidos falsos, tentar acessar dados de outras mesas ou lojas, ou
        sobrecarregar o sistema. Abusos podem ser bloqueados.
      </p>
      <h2>5. Responsabilidade</h2>
      <p>
        Produtos, atendimento e preços são responsabilidade da loja. A {{ BRAND.empresa }}
        responde pelo funcionamento do sistema e se esforça para mantê-lo disponível, mas falhas de
        internet do seu aparelho ou da loja podem impedir o uso; nesse caso, peça ao atendente.
      </p>
      <h2>6. Privacidade</h2>
      <p>
        O tratamento de dados está descrito na
        <RouterLink to="/privacidade">Política de privacidade</RouterLink>.
      </p>
    </template>

    <template v-else>
      <p>
        Esta política explica, de acordo com a Lei Geral de Proteção de Dados (Lei 13.709/2018),
        quais dados o cardápio digital trata quando você o usa.
      </p>
      <h2>1. Quem é responsável</h2>
      <p>
        A <strong>loja</strong> onde você está é a controladora dos dados dos seus pedidos. A
        {{ BRAND.empresa }}, que fornece o {{ BRAND.produto }}, trata esses dados apenas em nome da
        loja (operadora), para fazer o sistema funcionar.
      </p>
      <h2>2. Dados tratados</h2>
      <ul>
        <li>
          <strong>Não pedimos cadastro, e-mail ou CPF.</strong> Telefone só quando você escolhe:
        </li>
        <li>
          <strong>Pedido online (retirada ou entrega):</strong> nome, telefone e, na entrega,
          endereço, usados só para preparar e entregar o pedido. São apagados 30 dias após o
          fechamento; fica apenas a modalidade e o bairro, para estatística.
        </li>
        <li>
          <strong>Cashback (opcional):</strong> se você aceitar participar, a loja guarda seu
          celular e o saldo do programa. Peça à loja para apagar o cadastro a qualquer momento.
        </li>
        <li>
          <strong>Nome (opcional):</strong> se você informar, serve só para a loja chamar você. É
          apagado automaticamente 30 dias após o fechamento da conta.
        </li>
        <li>
          <strong>Pedidos:</strong> itens, observações, valores e horários. Ficam com a loja para
          controle de vendas, caixa e obrigações legais.
        </li>
        <li>
          <strong>Dados técnicos:</strong> endereço IP e tipo de navegador, usados para segurança
          (evitar pedidos falsos e abusos). Guardamos apenas um código derivado deles junto do
          pedido, não o IP em si; os registros técnicos do servidor são mantidos pelo tempo
          necessário à segurança e à investigação de falhas.
        </li>
        <li>
          <strong>Pagamento Pix:</strong> os dados do pagador são tratados pelo banco. O sistema
          recebe apenas a confirmação e o valor.
        </li>
      </ul>
      <h2>3. Armazenamento no seu aparelho</h2>
      <p>
        O carrinho e o acompanhamento do seu pedido ficam guardados no próprio navegador, apenas
        para funcionar. Não usamos cookies de publicidade, rastreamento ou redes sociais.
      </p>
      <h2>4. Compartilhamento</h2>
      <p>
        Os dados não são vendidos nem usados para publicidade. São compartilhados só com quem
        precisa para o serviço funcionar: a loja, o banco do Pix e os provedores de hospedagem do
        sistema.
      </p>
      <h2>5. Segurança</h2>
      <p>
        A comunicação é cifrada (HTTPS), os dados de cada loja ficam isolados e o acesso da equipe
        exige login com perfil.
      </p>
      <h2>6. Seus direitos</h2>
      <p>
        Você pode pedir confirmação, acesso, correção ou exclusão dos seus dados, entre outros
        direitos da LGPD. Fale com a loja onde fez o pedido; ela responde pelo tratamento e conta
        com o apoio da {{ BRAND.empresa }} para atender ao pedido.
      </p>
      <h2>7. Mudanças</h2>
      <p>Esta política pode ser atualizada. A data no topo indica a versão em vigor.</p>
    </template>

    <RodapeMarca discreto />
  </main>
</template>

<style scoped>
.legal {
  max-width: 720px;
  margin: 0 auto;
  padding: 1rem 1.25rem 2rem;
  line-height: 1.55;
}
h1 {
  margin: 0.5rem 0 0;
}
h2 {
  font-size: 1.05rem;
  margin: 1.4rem 0 0.3rem;
}
.data {
  color: var(--cor-texto-suave);
  margin-top: 0.2rem;
}
.voltar {
  min-height: 44px;
}
ul {
  padding-left: 1.2rem;
}
li + li {
  margin-top: 0.35rem;
}
</style>
