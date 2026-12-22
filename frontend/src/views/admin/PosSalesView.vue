<script setup lang="ts">
import { ORDER_TYPE_LABEL } from '@/components/pos/types'
import { ref, onMounted } from 'vue'
import http from '@/api'
import { useToastStore } from '@/stores/toast'
import { usePayLabels } from '@/composables/usePayLabels'
import { fmtDate, localDateStr, SALE_STATUS_LABEL, SALE_STATUS_COLOR, SALE_REFUNDABLE } from '@/utils/format'
import LoadMore from '@/components/LoadMore.vue'
import { appConfirm } from '@/composables/useConfirm'

const toast = useToastStore()

const exporting  = ref(false)
const importing  = ref(false)
const fileInput  = ref<HTMLInputElement>()

// ── 匯出 CSV ──────────────────────────────────────────
async function exportCsv() {
  exporting.value = true
  try {
    const params = new URLSearchParams()
    if (dateFrom.value)      params.set('date_from', dateFrom.value)
    if (dateTo.value)        params.set('date_to',   dateTo.value)
    if (cashierFilter.value) params.set('cashier',   cashierFilter.value)
    if (statusFilter.value)  params.set('status',    statusFilter.value)
    if (sourceFilter.value)  params.set('source',    sourceFilter.value)

    const token = localStorage.getItem('token')
    const res = await fetch(`/pos/sales/export?${params}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
    if (!res.ok) throw new Error('匯出失敗')
    const blob = await res.blob()
    const cd   = res.headers.get('Content-Disposition') || ''
    const match = cd.match(/filename="?([^"]+)"?/)
    const name  = match ? match[1] : `pos_sales_${localDateStr()}.csv`
    const url = URL.createObjectURL(blob)
    const a   = document.createElement('a')
    a.href = url; a.download = name; a.click()
    URL.revokeObjectURL(url)
    toast.show('已匯出銷售記錄', 'success')
  } catch (e: any) {
    toast.show(e?.message || '匯出失敗', 'danger')
  } finally {
    exporting.value = false
  }
}

// ── 匯入 CSV / JSON ────────────────────────────────────
function openImport() { fileInput.value?.click() }

async function onFileChange(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  importing.value = true
  try {
    const form = new FormData()
    form.append('file', file)
    const { data } = await http.post('/pos/sales/import', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    toast.show(`匯入完成：共 ${data.inserted} 筆`, 'success')
    await loadSales()
  } catch (e: any) {
    toast.show(e?.response?.data?.message || '匯入失敗', 'danger')
  } finally {
    importing.value = false
    if (fileInput.value) fileInput.value.value = ''
  }
}

interface PosItem {
  product_name: string   // 品項名稱（欄位名沿用 WMS 版）
  customizations_selected?: { group_name: string; choice_name: string; extra_price: number }[]
  quantity: number
  unit_price: number
  subtotal: number
}

interface PosSaleRecord {
  _id: string
  order_no: string
  source?: string
  order_type?: string   // [P11]
  cashier?: string
  items: PosItem[]
  subtotal: number
  discount: number
  total_amount: number
  payment_type: string
  cash_amount?: number
  change_amount?: number
  status: string
  payment_error?: string
  provider_txn_id?: string
  remark?: string
  created_at: string
}

const sales = ref<PosSaleRecord[]>([])
const loading = ref(false)
const dateFrom = ref('')
const dateTo = ref('')
const cashierFilter = ref('')
const statusFilter = ref('')
const sourceFilter = ref('')

const selectedSale = ref<PosSaleRecord | null>(null)
const showModal = ref(false)
const refundReason = ref('')
const refunding = ref(false)

const SOURCE_LABEL: Record<string, string> = {
  pos: 'POS 現場',
  cust_order: '掃碼點餐',
  ubereats: 'UberEats',
  foodpanda: 'foodpanda',
}
const SOURCE_COLOR: Record<string, string> = {
  pos: 'secondary',
  cust_order: 'info',
  ubereats: 'dark',
  foodpanda: 'danger',
}

const { payLabel } = usePayLabels()
function todayStr() {
  return localDateStr()
}

// [U3] 分頁：原本未帶 limit，只拿到後端預設最新 50 筆且無提示
const PAGE_SIZE = 100
const hasMore = ref(false)

async function loadSales(append = false) {
  loading.value = true
  try {
    const params: Record<string, string> = {
      limit: String(PAGE_SIZE), offset: String(append ? sales.value.length : 0),
    }
    if (dateFrom.value) params.date_from = dateFrom.value
    if (dateTo.value) params.date_to = dateTo.value
    if (cashierFilter.value) params.cashier = cashierFilter.value
    if (statusFilter.value) params.status = statusFilter.value
    if (sourceFilter.value) params.source = sourceFilter.value
    const res = await http.get('/pos/sales', { params })
    const page = res.data.data || []
    sales.value = append ? [...sales.value, ...page] : page
    hasMore.value = page.length === PAGE_SIZE
  } catch {
    toast.show('載入失敗', 'danger')
  } finally {
    loading.value = false
  }
}

function openDetail(sale: PosSaleRecord) {
  selectedSale.value = sale
  refundReason.value = ''
  showModal.value = true
}

function closeModal() {
  showModal.value = false
  selectedSale.value = null
}

async function doRefund() {
  if (!selectedSale.value) return
  if (!(await appConfirm('確定要退款此訂單？', { danger: true }))) return
  refunding.value = true
  try {
    await http.post(`/pos/sales/${selectedSale.value._id}/refund`, {
      reason: refundReason.value.trim(),
    })
    toast.show('退款成功', 'success')
    closeModal()
    await loadSales()
  } catch (e: any) {
    toast.show(e?.response?.data?.message || '退款失敗', 'danger')
  } finally {
    refunding.value = false
  }
}

onMounted(() => {
  dateFrom.value = todayStr()
  dateTo.value = todayStr()
  loadSales()
})
</script>

<template>
  <div>
    <div class="table-card">
      <div class="table-header">
        <h6><i class="bi bi-receipt me-1"></i>銷售記錄</h6>
        <div class="toolbar flex-wrap">
          <select v-model="sourceFilter" class="form-select form-select-sm wpx-120">
            <option value="">全部來源</option>
            <option value="pos">POS 現場</option>
            <option value="cust_order">掃碼點餐</option>
            <option value="ubereats">UberEats</option>
            <option value="foodpanda">foodpanda</option>
          </select>
          <div class="date-range">
            <input v-model="dateFrom" type="date" class="form-control form-control-sm wpx-140" aria-label="開始日期" />
            <span class="text-muted small">～</span>
            <input v-model="dateTo" type="date" class="form-control form-control-sm wpx-140" aria-label="結束日期" />
          </div>
          <input
            v-model="cashierFilter"
            type="text"
            class="form-control form-control-sm wpx-90"
            placeholder="收銀員"
          />
          <select v-model="statusFilter" class="form-select form-select-sm wpx-100">
            <option value="">全部狀態</option>
            <option v-for="(label, key) in SALE_STATUS_LABEL" :key="key" :value="key">{{ label }}</option>
          </select>
          <button class="btn btn-sm btn-outline-secondary" :disabled="loading" @click="loadSales()" aria-label="查詢" title="查詢">
            <i class="bi bi-search"></i>
          </button>
          <!-- 匯出 -->
          <button
            class="btn btn-sm btn-outline-success"
            :disabled="exporting"
            @click="exportCsv"
            title="依目前篩選條件匯出全部銷售記錄為 CSV"
          >
            <span v-if="exporting" class="spinner-border spinner-border-sm me-1"></span>
            <i v-else class="bi bi-download me-1"></i>匯出 CSV
          </button>
          <!-- 匯入 -->
          <button
            class="btn btn-sm btn-outline-primary"
            :disabled="importing"
            @click="openImport"
            title="從 CSV 或 JSON 匯入歷史銷售記錄（僅 admin）"
          >
            <span v-if="importing" class="spinner-border spinner-border-sm me-1"></span>
            <i v-else class="bi bi-upload me-1"></i>匯入
          </button>
          <input class="d-none"
            ref="fileInput"
            type="file"
            accept=".csv,.json"
            @change="onFileChange" />
        </div>
      </div>

      <div class="table-responsive">
        <table v-stack-table class="table mb-0">
          <thead>
            <tr>
              <th>單號</th>
              <th>來源</th>
              <th>收銀員</th>
              <th class="text-end">件數</th>
              <th class="text-end">折扣</th>
              <th class="text-end">金額</th>
              <th>付款</th>
              <th>狀態</th>
              <th>時間</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="loading">
              <td colspan="10" class="text-center py-3">
                <div class="spinner-border spinner-border-sm me-2"></div>載入中…
              </td>
            </tr>
            <tr v-else-if="!sales.length">
              <td colspan="10" class="text-center text-muted py-3">無銷售記錄</td>
            </tr>
            <tr v-for="s in sales" :key="s._id">
              <td class="fw-semibold small">{{ s.order_no }}</td>
              <td>
                <span :class="`badge bg-${SOURCE_COLOR[s.source || 'pos'] || 'secondary'}`">
                  {{ SOURCE_LABEL[s.source || 'pos'] || s.source }}
                </span>
                <span v-if="s.order_type" class="badge text-bg-light border ms-1">{{ ORDER_TYPE_LABEL[s.order_type] || s.order_type }}</span>
              </td>
              <td class="small">{{ s.cashier || '—' }}</td>
              <td class="text-end small">
                {{ s.items?.reduce((acc: number, i: PosItem) => acc + i.quantity, 0) || 0 }}
              </td>
              <td class="text-end small text-muted">
                {{ s.discount > 0 ? `-$${Number(s.discount).toLocaleString()}` : '—' }}
              </td>
              <td class="text-end fw-bold text-primary">
                ${{ Number(s.total_amount || 0).toLocaleString() }}
              </td>
              <td class="small">{{ payLabel(s.payment_type) }}</td>
              <td>
                <span class="badge" :class="SALE_STATUS_COLOR[s.status] || 'bg-warning text-dark'">{{ SALE_STATUS_LABEL[s.status] || s.status }}</span>
              </td>
              <td class="small text-muted">{{ fmtDate(s.created_at) }}</td>
              <td>
                <button class="btn btn-xs btn-outline-secondary" @click="openDetail(s)" aria-label="檢視明細" title="檢視明細">
                  <i class="bi bi-eye"></i>
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <LoadMore :count="sales.length" :has-more="hasMore" :loading="loading" @more="loadSales(true)" />
    </div>

    <!-- Detail Modal -->
    <div
      v-if="showModal && selectedSale"
      class="modal fade show d-block bg-dim-50"
      tabindex="-1"
      @click.self="closeModal"
    >
      <div class="modal-dialog">
        <div class="modal-content">
          <div class="modal-header">
            <h5 class="modal-title">銷售單詳情 — {{ selectedSale.order_no }}</h5>
            <button type="button" class="btn-close" @click="closeModal"></button>
          </div>
          <div class="modal-body">
            <table v-stack-table class="table table-sm mb-3">
              <thead>
                <tr>
                  <th>商品</th>
                  <th class="text-end">數量</th>
                  <th class="text-end">單價</th>
                  <th class="text-end">小計</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(item, idx) in selectedSale.items" :key="idx">
                  <td>
                    {{ item.product_name }}
                    <template v-if="item.customizations_selected?.length">
                      <br />
                      <small class="text-muted">{{ item.customizations_selected.map(c => c.choice_name).join(' · ') }}</small>
                    </template>
                  </td>
                  <td class="text-end">{{ item.quantity }}</td>
                  <td class="text-end">${{ Number(item.unit_price).toLocaleString() }}</td>
                  <td class="text-end fw-bold">${{ Number(item.subtotal).toLocaleString() }}</td>
                </tr>
              </tbody>
            </table>
            <div class="small">
              <div class="d-flex justify-content-between mb-1">
                <span class="text-muted">小計</span>
                <span>${{ Number(selectedSale.subtotal || 0).toLocaleString() }}</span>
              </div>
              <div class="d-flex justify-content-between mb-1">
                <span class="text-muted">折扣</span>
                <span>-${{ Number(selectedSale.discount || 0).toLocaleString() }}</span>
              </div>
              <div class="d-flex justify-content-between fw-bold border-top pt-1 mt-1">
                <span>合計</span>
                <span class="text-primary">${{ Number(selectedSale.total_amount).toLocaleString() }}</span>
              </div>
            </div>
            <hr />
            <div class="small text-muted">
              <div>付款方式：{{ payLabel(selectedSale.payment_type) }}</div>
              <div v-if="(selectedSale.cash_amount ?? 0) > 0">
                收現：${{ Number(selectedSale.cash_amount).toLocaleString() }}
                · 找零：${{ Number(selectedSale.change_amount || 0).toLocaleString() }}
              </div>
              <div>收銀：{{ selectedSale.cashier || '—' }}</div>
              <div v-if="selectedSale.remark">備註：{{ selectedSale.remark }}</div>
            </div>
            <div v-if="selectedSale.status === 'payment_error' || selectedSale.payment_error" class="alert alert-warning small mt-3 mb-0">
              <i class="bi bi-exclamation-triangle me-1"></i>{{ selectedSale.payment_error || '付款結果不明，請至第三方支付後台確認是否已扣款' }}
            </div>
            <div v-if="selectedSale.status === 'refund_error'" class="alert alert-warning small mt-3 mb-0">
              第三方已退款，但本系統記帳失敗；按「退款」會補記為已退款（不會再向第三方退一次）。
            </div>
            <div v-if="SALE_REFUNDABLE.includes(selectedSale.status)" class="mt-3">
              <label class="form-label small fw-semibold">退款原因（選填）</label>
              <input
                v-model="refundReason"
                type="text"
                class="form-control form-control-sm"
                placeholder="輸入退款原因…"
              />
            </div>
          </div>
          <div class="modal-footer">
            <button class="btn btn-secondary" @click="closeModal">關閉</button>
            <button
              v-if="SALE_REFUNDABLE.includes(selectedSale.status)"
              class="btn btn-outline-danger"
              :disabled="refunding"
              @click="doRefund"
            >
              <span v-if="refunding" class="spinner-border spinner-border-sm me-1"></span>
              退款
            </button>
            <span v-else class="badge py-2 px-3" :class="SALE_STATUS_COLOR[selectedSale.status] || 'bg-secondary'">{{ SALE_STATUS_LABEL[selectedSale.status] || selectedSale.status }}</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.toolbar {
  display: flex;
  gap: 8px;
  align-items: center;
}
.btn-xs {
  padding: .15rem .4rem;
  font-size: .75rem;
}
</style>
