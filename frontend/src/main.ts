import { createApp } from 'vue'
import App from './App.vue'
import MobileApp from './mobile/MobileApp.vue'
import './style.css'

const mobileEntry = window.location.pathname.startsWith('/mobile') || window.location.hostname.startsWith('mobile.')
const Root = mobileEntry ? MobileApp : App
createApp(Root).mount('#app')
