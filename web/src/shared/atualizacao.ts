import { registerSW } from 'virtual:pwa-register'

/**
 * Mantém o app sempre na versão publicada.
 *
 * O service worker guarda as telas para abrir rápido. Sem isto, depois de
 * uma atualização no servidor o celular ainda mostrava a versão antiga até
 * a aba ser fechada. Aqui o navegador procura versão nova ao abrir, ao voltar
 * para a aba e a cada 30 min; quando acha, recarrega a página sozinho
 * (o carrinho fica no sessionStorage e não se perde).
 */
export function manterAtualizado(): void {
  if (!('serviceWorker' in navigator)) return
  registerSW({
    immediate: true,
    onRegisteredSW(_url, registro) {
      if (!registro) return
      const verificar = () => {
        if (navigator.onLine) registro.update().catch(() => {})
      }
      setInterval(verificar, 30 * 60 * 1000)
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') verificar()
      })
    },
  })
}
