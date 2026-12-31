<script setup lang="ts">
import AreaInterna from '@/shared/components/AreaInterna.vue'
import { useAuth } from '@/shared/auth'
import './cartoes.css'

const auth = useAuth()
</script>

<template>
  <AreaInterna titulo="Administração" lateral cartao>
    <template #menu>
      <span class="grupo-menu">Loja</span>
      <RouterLink :to="{ name: 'admin' }" class="aba" exact-active-class="ativa">Início</RouterLink>
      <RouterLink :to="{ name: 'admin-cardapio' }" class="aba" active-class="ativa">
        Cardápio
      </RouterLink>
      <RouterLink :to="{ name: 'admin-adicionais' }" class="aba" active-class="ativa">
        Adicionais
      </RouterLink>
      <RouterLink :to="{ name: 'admin-pontos' }" class="aba" active-class="ativa">
        Mesas e QR
      </RouterLink>
      <RouterLink :to="{ name: 'admin-usuarios' }" class="aba" active-class="ativa">
        Usuários
      </RouterLink>
      <span class="grupo-menu">Gestão</span>
      <RouterLink :to="{ name: 'admin-relatorios' }" class="aba" active-class="ativa">
        Relatórios
      </RouterLink>
      <RouterLink :to="{ name: 'admin-gestao' }" class="aba" active-class="ativa">
        Gestão
      </RouterLink>
      <RouterLink :to="{ name: 'admin-historico' }" class="aba" active-class="ativa">
        Histórico
      </RouterLink>
      <RouterLink :to="{ name: 'admin-estoque' }" class="aba" active-class="ativa">
        Estoque
      </RouterLink>
      <RouterLink :to="{ name: 'admin-compras' }" class="aba" active-class="ativa">
        Compras
      </RouterLink>
      <span class="grupo-menu">Clientes e vendas</span>
      <RouterLink :to="{ name: 'admin-fidelidade' }" class="aba" active-class="ativa">
        Fidelidade
      </RouterLink>
      <RouterLink :to="{ name: 'admin-vendas' }" class="aba" active-class="ativa">
        Promoções
      </RouterLink>
      <RouterLink :to="{ name: 'admin-fiado' }" class="aba" active-class="ativa">
        Fiado
      </RouterLink>
      <RouterLink :to="{ name: 'admin-vales' }" class="aba" active-class="ativa">
        Vale-presente
      </RouterLink>
      <RouterLink :to="{ name: 'admin-avaliacoes' }" class="aba" active-class="ativa">
        Avaliações
      </RouterLink>
      <RouterLink :to="{ name: 'admin-operacao' }" class="aba" active-class="ativa">
        Reservas, fila e entregas
      </RouterLink>
      <RouterLink :to="{ name: 'admin-idiomas' }" class="aba" active-class="ativa">
        Idiomas
      </RouterLink>
      <RouterLink :to="{ name: 'admin-online' }" class="aba" active-class="ativa">
        Pedido online
      </RouterLink>
      <span class="grupo-menu">Sistema</span>
      <RouterLink :to="{ name: 'admin-impressoras' }" class="aba" active-class="ativa">
        Impressoras
      </RouterLink>
      <RouterLink :to="{ name: 'admin-integracoes' }" class="aba" active-class="ativa">
        Integrações
      </RouterLink>
      <RouterLink
        v-if="auth.usuario?.perfil === 'dono'"
        :to="{ name: 'admin-rede' }"
        class="aba"
        active-class="ativa"
      >
        Filiais
      </RouterLink>
      <RouterLink :to="{ name: 'admin-config' }" class="aba" active-class="ativa">
        Configurações e Pix
      </RouterLink>
      <RouterLink :to="{ name: 'admin-assinatura' }" class="aba" active-class="ativa">
        Assinatura
      </RouterLink>
    </template>
    <RouterView />
  </AreaInterna>
</template>

