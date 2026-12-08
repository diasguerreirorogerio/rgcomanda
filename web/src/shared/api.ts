/** Cliente HTTP da API. Erros seguem o formato {erro, mensagem, detalhes}. */

export class ErroApi extends Error {
  constructor(
    public readonly status: number,
    public readonly codigo: string,
    mensagem: string,
    public readonly detalhes: Record<string, unknown> = {},
  ) {
    super(mensagem)
    this.name = 'ErroApi'
  }
}

const BASE = '/api'

export async function api<T>(caminho: string, init: RequestInit = {}): Promise<T> {
  let resp: Response
  try {
    resp = await fetch(`${BASE}${caminho}`, {
      credentials: 'include',
      ...init,
      headers: { Accept: 'application/json', ...(init.headers ?? {}) },
    })
  } catch {
    throw new ErroApi(0, 'sem_conexao', 'Sem conexão com o servidor. Verifique sua internet.')
  }

  const texto = await resp.text()
  const corpo = texto ? safeJson(texto) : null

  if (!resp.ok) {
    const c = (corpo ?? {}) as { erro?: string; mensagem?: string; detalhes?: Record<string, unknown> }
    throw new ErroApi(
      resp.status,
      c.erro ?? 'erro_http',
      c.mensagem ?? 'Ocorreu um erro. Tente novamente.',
      c.detalhes ?? {},
    )
  }
  return corpo as T
}

function safeJson(texto: string): unknown {
  try {
    return JSON.parse(texto)
  } catch {
    return null
  }
}
