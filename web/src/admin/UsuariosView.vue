<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { useAuth } from '@/shared/auth'
import { paraDecimal } from '@/shared/dinheiro'
import { formatarDataHora } from '@/shared/formato'
import { NOME_PERFIL, perfisGerenciaveis, type PerfilLoja } from '@/shared/perfis'

interface Usuario {
  id: string
  nome: string
  email: string
  perfil: PerfilLoja
  ativo: boolean
  ultimo_login: string | null
  totp_ativo?: boolean
  comissao_percentual?: string | null
}

const auth = useAuth()
const usuarios = ref<Usuario[]>([])
const carregando = ref(true)
const erro = ref('')
const permitidos = computed(() => perfisGerenciaveis(auth.usuario!.perfil))
const novo = reactive({ nome: '', email: '', senha: '', perfil: 'atendente' as PerfilLoja })
const salvando = ref(false)

function mensagem(e: unknown) {
  return e instanceof ErroApi ? e.message : 'Algo deu errado. Tente novamente.'
}

async function carregar() {
  carregando.value = true
  try {
    usuarios.value = await api<Usuario[]>('/admin/usuarios')
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    carregando.value = false
  }
}

async function criar() {
  erro.value = ''
  salvando.value = true
  try {
    const u = await api<Usuario>('/admin/usuarios', { method: 'POST', json: { ...novo } })
    usuarios.value = [...usuarios.value, u].sort((a, b) => a.nome.localeCompare(b.nome))
    Object.assign(novo, { nome: '', email: '', senha: '' })
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    salvando.value = false
  }
}

async function mudarComissao(u: Usuario, texto: string) {
  const limpo = texto.trim()
  const valor = limpo ? paraDecimal(limpo) : null
  if (limpo && valor === null) {
    erro.value = 'Comissão inválida.'
    return
  }
  if ((valor ?? null) === (u.comissao_percentual ?? null)) return
  await atualizar(u, { comissao_percentual: valor })
}

async function atualizar(u: Usuario, dados: Partial<Usuario>) {
  erro.value = ''
  try {
    const atualizado = await api<Usuario>(`/admin/usuarios/${u.id}`, {
      method: 'PATCH',
      json: dados,
    })
    Object.assign(u, atualizado)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function desligar2fa(u: Usuario) {
  if (!confirm(`Desligar o login em duas etapas de ${u.nome}? Use só se a pessoa perdeu o celular.`)) return
  erro.value = ''
  try {
    await api(`/admin/usuarios/${u.id}/2fa`, { method: 'DELETE' })
    u.totp_ativo = false
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function editavel(u: Usuario) {
  return permitidos.value.includes(u.perfil) && u.id !== auth.usuario!.id
}

onMounted(carregar)
</script>

<template>
  <section>
    <h2>Usuários</h2>
    <p v-if="erro" class="erro" role="alert">{{ erro }}</p>
    <p v-if="carregando">Carregando…</p>
    <table v-else class="tabela">
      <thead>
        <tr>
          <th>Nome</th>
          <th>E-mail</th>
          <th>Perfil</th>
          <th>Comissão (%)</th>
          <th>Último acesso</th>
          <th>Situação</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="u in usuarios" :key="u.id" :class="{ inativo: !u.ativo }">
          <td>{{ u.nome }}</td>
          <td>{{ u.email }}</td>
          <td>
            <select
              v-if="editavel(u)"
              :value="u.perfil"
              :aria-label="`Perfil de ${u.nome}`"
              @change="atualizar(u, { perfil: ($event.target as HTMLSelectElement).value as PerfilLoja })"
            >
              <option v-for="p in permitidos" :key="p" :value="p">{{ NOME_PERFIL[p] }}</option>
            </select>
            <template v-else>{{ NOME_PERFIL[u.perfil] }}</template>
          </td>
          <td>
            <input
              v-if="editavel(u) && (u.perfil === 'atendente' || u.perfil === 'gerente')"
              class="pct"
              inputmode="decimal"
              placeholder="padrão"
              :value="u.comissao_percentual ?? ''"
              :aria-label="`Comissão de ${u.nome}`"
              @change="mudarComissao(u, ($event.target as HTMLInputElement).value)"
            />
            <template v-else>{{ u.comissao_percentual ?? '' }}</template>
          </td>
          <td>{{ u.ultimo_login ? formatarDataHora(u.ultimo_login) : 'Nunca' }}</td>
          <td>
            <button v-if="editavel(u)" type="button" @click="atualizar(u, { ativo: !u.ativo })">
              {{ u.ativo ? 'Ativo · desativar' : 'Inativo · reativar' }}
            </button>
            <template v-else>{{ u.ativo ? 'Ativo' : 'Inativo' }}</template>
            <template v-if="u.totp_ativo">
              <br />
              <small>🔐 Duas etapas</small>
              <button v-if="editavel(u)" type="button" class="link" @click="desligar2fa(u)">
                Desligar duas etapas
              </button>
            </template>
          </td>
        </tr>
      </tbody>
    </table>

    <form class="novo" @submit.prevent="criar">
      <h3>Novo usuário</h3>
      <input v-model="novo.nome" placeholder="Nome" aria-label="Nome" required />
      <input v-model="novo.email" type="email" placeholder="E-mail" aria-label="E-mail" required />
      <input
        v-model="novo.senha"
        type="password"
        placeholder="Senha (mín. 8)"
        aria-label="Senha"
        minlength="8"
        autocomplete="new-password"
        required
      />
      <select v-model="novo.perfil" aria-label="Perfil">
        <option v-for="p in permitidos" :key="p" :value="p">{{ NOME_PERFIL[p] }}</option>
      </select>
      <button type="submit" class="primario" :disabled="salvando">Adicionar</button>
    </form>
  </section>
</template>

<style scoped>
.tabela {
  width: 100%;
  border-collapse: collapse;
}
.tabela th,
.tabela td {
  text-align: left;
  padding: 0.5rem;
  border-bottom: 1px solid var(--cor-borda);
}
.pct {
  width: 5rem;
}
.inativo td {
  color: var(--cor-texto-suave);
}
.novo {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-top: 1.5rem;
  align-items: center;
}
.novo h3 {
  width: 100%;
  margin: 0;
}
.erro {
  color: var(--cor-erro);
}
</style>
