import { createApp } from 'vue'
import { createPinia } from 'pinia'
import Antd from 'ant-design-vue'
import dayjs from 'dayjs'
import 'dayjs/locale/tr'
import 'ant-design-vue/dist/reset.css'
import './theme/variables.css'
import App from './App.vue'
import router from './router'
import './style.css'
import { tr } from './locales/tr'

dayjs.locale(tr.dayjsLocale)

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(Antd)
app.mount('#app')
