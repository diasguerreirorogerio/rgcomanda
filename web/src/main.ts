import { createPinia } from 'pinia'
import { createApp } from 'vue'
import App from './App.vue'
import { criarRouter } from './router'
import { configurarAuth } from './shared/api'
import { manterAtualizado } from './shared/atualizacao'
import { useAuth } from './shared/auth'
import './shared/estilo.css'

const app = createApp(App)
app.use(createPinia())

const auth = useAuth()
configurarAuth({ token: () => auth.token, renovar: () => auth.renovar() })

app.use(criarRouter()).mount('#app')

manterAtualizado()
