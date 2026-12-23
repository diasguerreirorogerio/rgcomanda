/**
 * Pede ao navegador para não apagar a tela enquanto a página está aberta
 * (cozinha e TV de senhas). O navegador solta o pedido quando a aba some, então
 * pede de novo ao voltar. Sem suporte ou com bateria fraca, nada acontece.
 */
import { onBeforeUnmount, onMounted } from 'vue'

export function useTelaAcesa(): void {
  let trava: { release(): Promise<void> } | null = null
  let ativo = false

  async function pedir(): Promise<void> {
    if (!ativo || document.visibilityState !== 'visible' || !('wakeLock' in navigator)) return
    try {
      const nova = await navigator.wakeLock.request('screen')
      if (ativo) trava = nova
      else await nova.release()
    } catch {
      // recusado pelo aparelho
    }
  }
  const aoVoltar = () => void pedir()

  onMounted(() => {
    ativo = true
    document.addEventListener('visibilitychange', aoVoltar)
    void pedir()
  })
  onBeforeUnmount(() => {
    ativo = false
    document.removeEventListener('visibilitychange', aoVoltar)
    void trava?.release().catch(() => undefined)
  })
}
