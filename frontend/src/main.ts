import { createApp } from 'vue'
import App from './App.vue'
import MobileApp from './mobile/MobileApp.vue'
import './style.css'

const Root = window.location.pathname.startsWith('/mobile') ? MobileApp : App
createApp(Root).mount('#app')
