import { ErroApi } from '@/shared/api'

export function mensagem(e: unknown): string {
  return e instanceof ErroApi ? e.message : 'Não foi possível concluir.'
}
