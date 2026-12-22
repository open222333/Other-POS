/**
 * 付款方式顯示名稱：優先用「付款設定」自訂的名稱（/pos/payment-methods），其次內建對照。
 * 名稱清單整個 App 只抓一次（模組層快取）。
 */
import { ref } from 'vue'
import http from '@/api'
import { payLabel } from '@/utils/format'

const custom = ref<Record<string, string>>({})
let loading: Promise<void> | null = null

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
  load()
  return { payLabel: (type: string | null | undefined) => payLabel(type, custom.value) }
}
