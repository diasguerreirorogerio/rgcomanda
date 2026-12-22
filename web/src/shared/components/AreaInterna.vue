<script setup lang="ts">
/**
 * Moldura das áreas internas (painel, atendente, caixa, admin, plataforma),
 * no mesmo desenho do painel do RG Connect: cabeçalho branco com a marca à
 * esquerda e as ações da conta à direita, fundo cinza claro e o conteúdo em
 * cartões brancos.
 *
 * - `lateral`: o menu vira uma coluna à esquerda (no celular, uma faixa de
 *   abas que rola para o lado). Sem ele, o menu é uma linha de abas.
 * - `cartao`: o conteúdo fica dentro de um cartão branco.
 * - `largo`: usa a largura toda da tela (cozinha na TV).
 */
import { nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuth } from '@/shared/auth'
import { BRAND } from '@/shared/brand'
import { NOME_PERFIL } from '@/shared/perfis'
import { textoVersao } from '@/shared/versao'
import RecadoEquipe from '@/shared/RecadoEquipe.vue'
import RodapeMarca from './RodapeMarca.vue'

defineProps<{ titulo: string; lateral?: boolean; cartao?: boolean; largo?: boolean }>()

const auth = useAuth()
const router = useRouter()
const route = useRoute()

/** "RG Comanda" vira "RG" + "Comanda" (a segunda parte em azul, como no RG Connect). */
const [marcaInicio, ...marcaResto] = BRAND.produto.split(' ')
const marcaFim = marcaResto.join(' ')

const menu = ref<HTMLElement | null>(null)

/** No celular o menu rola para o lado: mantém a aba da tela atual à vista. */
function mostrarAbaAtiva() {
  void nextTick(() => {
    const ativa = menu.value?.querySelector<HTMLElement>('.ativa')
    ativa?.scrollIntoView?.({ block: 'nearest', inline: 'center' })
  })
}
onMounted(mostrarAbaAtiva)
watch(() => route?.fullPath, mostrarAbaAtiva)

async function sair() {
  await auth.sair()
  await router.replace({ name: 'entrar' })
}
</script>

<template>
  <div class="area-interna" :class="{ 'com-lateral': lateral && $slots.menu }">
    <header class="topo">
      <div class="marca">
        <img :src="BRAND.logo" alt="" width="28" height="28" />
        <span class="logo"
          >{{ marcaInicio }} <span>{{ marcaFim }}</span></span
        >
        <span class="area">{{ titulo }}</span>
      </div>
      <div v-if="auth.usuario" class="ferramentas">
        <span class="quem">
          <strong>{{ auth.usuario.nome }}</strong>
          <span>
            {{ NOME_PERFIL[auth.usuario.perfil] }}<template v-if="auth.usuario.loja">
              · {{ auth.usuario.loja.nome }}</template
            >
          </span>
        </span>
        <RouterLink v-if="auth.usuario.loja" to="/checklist" class="btn-topo">Checklist</RouterLink>
        <RouterLink v-if="auth.usuario.loja" to="/ponto" class="btn-topo">Ponto</RouterLink>
        <RouterLink to="/minha-senha" class="btn-topo">Minha senha</RouterLink>
        <RouterLink
          v-if="['gerente', 'dono', 'superadmin'].includes(auth.usuario.perfil)"
          to="/duas-etapas"
          class="btn-topo"
          >Duas etapas</RouterLink
        >
        <button type="button" class="btn-topo" @click="sair">Sair</button>
      </div>
    </header>

    <RecadoEquipe v-if="auth.usuario?.loja" />

    <nav v-if="$slots.menu && !lateral" ref="menu" class="abas" aria-label="Seções">
      <slot name="menu" />
    </nav>

    <div class="corpo" :class="{ largo }">
      <aside v-if="$slots.menu && lateral" class="lateral">
        <nav ref="menu" aria-label="Seções"><slot name="menu" /></nav>
      </aside>
      <main class="conteudo" :class="{ 'em-cartao': cartao }">
        <slot />
      </main>
    </div>
    <RodapeMarca :versao="textoVersao()" />
  </div>
</template>

<style scoped>
.area-interna {
  flex: 1;
  display: flex;
  flex-direction: column;
}

/* ---------- cabeçalho ---------- */
.topo {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 20px;
  background: var(--cor-fundo);
  border-bottom: 1px solid var(--cor-borda);
}
.marca {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.logo {
  font-weight: 700;
  font-size: 18px;
  letter-spacing: 0.2px;
  white-space: nowrap;
}
.logo span {
  color: var(--cor-primaria);
}
.area {
  font-size: 13px;
  color: var(--cor-texto-suave);
  white-space: nowrap;
}
.ferramentas {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
.quem {
  display: grid;
  text-align: right;
  line-height: 1.25;
  font-size: 13px;
  color: var(--cor-texto-suave);
  margin-right: 4px;
}
.quem strong {
  color: var(--cor-texto);
  font-weight: 600;
}
.btn-topo {
  display: inline-flex;
  align-items: center;
  min-height: 34px;
  min-width: 0;
  padding: 0 12px;
  border: 1px solid var(--cor-primaria);
  border-radius: 8px;
  background: transparent;
  color: var(--cor-primaria);
  font-size: 13px;
  font-weight: 600;
  text-decoration: none;
  white-space: nowrap;
  cursor: pointer;
}
.btn-topo:hover {
  background: color-mix(in srgb, var(--cor-primaria) 10%, transparent);
}
.btn-topo.router-link-active {
  background: color-mix(in srgb, var(--cor-primaria) 14%, transparent);
}

/* ---------- menu em abas (atendente e outras áreas com poucas seções) ---------- */
.abas {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 0 20px;
  background: var(--cor-fundo);
  border-bottom: 1px solid var(--cor-borda);
  overflow-x: auto;
  scrollbar-width: thin;
}
.abas :slotted(*) {
  flex-shrink: 0;
  white-space: nowrap;
}
.abas :slotted(.aba) {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: var(--toque-min);
  padding: 0 14px;
  border-bottom: 2px solid transparent;
  color: var(--cor-texto-suave);
  font-weight: 600;
  text-decoration: none;
  white-space: nowrap;
}
.abas :slotted(.aba:hover) {
  color: var(--cor-texto);
}
.abas :slotted(.ativa) {
  color: var(--cor-primaria);
  border-bottom-color: var(--cor-primaria);
}

/* ---------- corpo ---------- */
.corpo {
  flex: 1;
  width: 100%;
  max-width: 1280px;
  margin: 0 auto;
  padding: 20px;
}
.corpo.largo {
  max-width: none;
}
.com-lateral .corpo {
  display: grid;
  grid-template-columns: 220px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.conteudo {
  min-width: 0;
}
.conteudo.em-cartao {
  background: var(--cor-fundo);
  border: 1px solid var(--cor-borda);
  border-radius: 10px;
  padding: 18px 20px;
}

/* ---------- menu lateral (admin) ---------- */
.lateral {
  position: sticky;
  top: 16px;
  max-height: calc(100dvh - 32px);
  overflow-y: auto;
  background: var(--cor-fundo);
  border: 1px solid var(--cor-borda);
  border-radius: 10px;
  padding: 10px;
}
.lateral nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.lateral :slotted(.grupo-menu) {
  margin: 12px 12px 4px;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.4px;
  text-transform: uppercase;
  color: var(--cor-texto-suave);
}
.lateral :slotted(.grupo-menu:first-child) {
  margin-top: 4px;
}
.lateral :slotted(.aba) {
  display: flex;
  align-items: center;
  gap: 6px;
  min-height: 38px;
  padding: 7px 12px;
  border-radius: 8px;
  color: var(--cor-texto);
  text-decoration: none;
  line-height: 1.3;
}
.lateral :slotted(.aba:hover) {
  background: var(--cor-fundo-suave);
}
.lateral :slotted(.ativa) {
  background: color-mix(in srgb, var(--cor-primaria) 14%, transparent);
  color: var(--cor-primaria-escura);
  font-weight: 600;
}

/* ---------- tablet e celular ---------- */
@media (max-width: 900px) {
  .com-lateral .corpo {
    display: block;
  }
  /* o menu lateral vira uma faixa de abas que rola para o lado */
  .lateral {
    position: static;
    max-height: none;
    margin-bottom: 12px;
    padding: 0 6px;
    overflow-x: auto;
    overflow-y: hidden;
    scrollbar-width: thin;
  }
  .lateral nav {
    flex-direction: row;
    gap: 2px;
  }
  .lateral :slotted(.grupo-menu) {
    display: none;
  }
  .lateral :slotted(.aba) {
    min-height: var(--toque-min);
    padding: 0 12px;
    border-radius: 0;
    border-bottom: 2px solid transparent;
    color: var(--cor-texto-suave);
    font-weight: 600;
    white-space: nowrap;
  }
  .lateral :slotted(.aba:hover) {
    background: transparent;
    color: var(--cor-texto);
  }
  .lateral :slotted(.ativa) {
    background: transparent;
    color: var(--cor-primaria);
    border-bottom-color: var(--cor-primaria);
  }
}
@media (max-width: 640px) {
  .topo {
    flex-wrap: wrap;
    padding: 8px 12px;
    row-gap: 6px;
  }
  .ferramentas {
    width: 100%;
    justify-content: flex-start;
    gap: 6px;
  }
  .quem {
    width: 100%;
    display: block;
    text-align: left;
    margin: 0;
  }
  .quem span::before {
    content: ' · ';
  }
  .abas {
    padding: 0 8px;
  }
  .corpo {
    padding: 12px;
  }
  .conteudo.em-cartao {
    padding: 14px;
  }
}
@media (pointer: coarse) {
  .btn-topo {
    min-height: 40px;
  }
}
</style>
