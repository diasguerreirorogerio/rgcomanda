/**
 * Sessão da equipe. O access token fica só em memória; o refresh token fica
 * num cookie httpOnly que o JavaScript não lê. Ao recarregar a página,
 * `renovar()` recupera a sessão pelo cookie.
 */
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api } from './api'
import type { Perfil } from './perfis'

export interface LojaResumo {
  id: string
  nome: string
  slug: string
  cor_primaria: string
  logo_url: string | null
}

export interface UsuarioSessao {
  id: string
  nome: string
  email: string
  perfil: Perfil
  loja: LojaResumo | null
}

export interface TokenSaida {
  access_token: string
  expira_em: string
  usuario: UsuarioSessao
}

export const useAuth = defineStore('auth', () => {
  const token = ref<string | null>(null)
  const usuario = ref<UsuarioSessao | null>(null)
  const autenticado = computed(() => token.value !== null && usuario.value !== null)
  let renovando: Promise<boolean> | null = null

  function aplicar(t: TokenSaida) {
    token.value = t.access_token
    usuario.value = t.usuario
  }

  function limpar() {
    token.value = null
    usuario.value = null
  }

  async function entrar(loja: string | null, email: string, senha: string) {
    const t = await api<TokenSaida>('/auth/login', {
      method: 'POST',
      json: { loja: loja || null, email, senha },
    })
    aplicar(t)
  }

  /** Renova pelo cookie. Chamadas simultâneas compartilham a mesma requisição. */
  function renovar(): Promise<boolean> {
    renovando ??= api<TokenSaida>('/auth/refresh', { method: 'POST' })
      .then((t) => {
        aplicar(t)
        return true
      })
      .catch(() => {
        limpar()
        return false
      })
      .finally(() => {
        renovando = null
      })
    return renovando
  }

  async function sair() {
    try {
      await api('/auth/logout', { method: 'POST' })
    } catch {
      // Mesmo offline, a sessão local é descartada.
    } finally {
      limpar()
    }
  }

  /** Troca a própria senha. As outras sessões caem; esta continua com um token novo. */
  async function trocarSenha(senhaAtual: string, novaSenha: string) {
    const t = await api<TokenSaida>('/auth/senha', {
      method: 'POST',
      json: { senha_atual: senhaAtual, nova_senha: novaSenha },
    })
    aplicar(t)
  }

  return {
    token,
    usuario,
    autenticado,
    entrar,
    renovar,
    sair,
    limpar,
    trocarSenha,
    aplicarToken: aplicar,
  }
})
