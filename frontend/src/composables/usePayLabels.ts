/**
 * 付款方式顯示名稱：優先用「付款設定」自訂的名稱（/pos/payment-methods），其次內建對照。
 * 名稱清單整個 App 只抓一次（模組層快取）；未登入時不抓（POS 未登入畫面也會掛載這些元件，
 * 呼叫需登入的 API 會觸發 401 →「登入已過期」），登入後才載入。
 */
import { ref, watch } from 'vue'
import http from '@/api'
import { useAuthStore } from '@/stores/auth'
import { payLabel } from '@/utils/format'

const custom = ref<Record<string, string>>({})
let loading: Promise<void> | null = null
let watching = false

function load() {
  if (!loading) {
    loading = http.get('/pos/payment-methods')
      .then(r => {
        const map: Record<string, string> = {}
        for (const m of (r.data?.data || [])) if (m?.id && m?.label) map[m.id] = m.label
        custom.value = map
      })
      .catch(() => { loading = null })   // 失敗下次再試；先用內建名稱
  }
  return loading
}

export function usePayLabels() {
  const auth = useAuthStore()
  if (auth.token) load()
  if (!watching) {
    watching = true
    watch(() => auth.token, t => { if (t) load() })
  }
  return { payLabel: (type: string | null | undefined) => payLabel(type, custom.value) }
}
