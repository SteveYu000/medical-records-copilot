// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { createApp } from 'vue'
import App from './App.vue'
import MobileApp from './mobile/MobileApp.vue'
import './style.css'

const mobileEntry = window.location.pathname.startsWith('/mobile') || window.location.hostname.startsWith('mobile.')
const Root = mobileEntry ? MobileApp : App
createApp(Root).mount('#app')
