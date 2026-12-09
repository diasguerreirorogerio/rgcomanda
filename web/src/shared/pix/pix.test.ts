import { describe, expect, it } from 'vitest'
import { formatarContagem, segundosRestantes } from './pix'

describe('contagem do Pix', () => {
  it('conta os segundos até expirar', () => {
    const agora = Date.parse('2026-12-09T12:00:00Z')
    expect(segundosRestantes('2026-12-09T12:10:00Z', agora)).toBe(600)
    expect(segundosRestantes('2026-12-09T12:00:00.900Z', agora)).toBe(0)
    expect(segundosRestantes('2026-12-09T11:59:00Z', agora)).toBe(0)
    expect(segundosRestantes(null, agora)).toBe(0)
  })

  it('formata mm:ss', () => {
    expect(formatarContagem(605)).toBe('10:05')
    expect(formatarContagem(59)).toBe('00:59')
    expect(formatarContagem(-3)).toBe('00:00')
  })
})
