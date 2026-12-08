import { createPinia } from 'pinia'
import { createApp } from 'vue'
import App from './App.vue'
import { criarRouter } from './router'
import './shared/estilo.css'

createApp(App).use(createPinia()).use(criarRouter()).mount('#app')
