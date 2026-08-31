import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
import './styles/tokens.css'
import './styles/app.css'
import App from './App.vue'

createApp(App)
  .use(createPinia())
  .use(ElementPlus, { locale: zhCn, size: 'small' })
  .mount('#app')

