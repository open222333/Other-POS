<script setup lang="ts">
// [POS] 自 Python-ERP_WMS 分出：原本顯示產品數、倉庫數、出入庫與庫存警示，改為營業概況
import { ref, computed, onMounted } from 'vue'
import http from '@/api'
import { useToastStore } from '@/stores/toast'
import { fmtDate, fmtMoney } from '@/utils/format'

const toast = useToastStore()

interface SourceStat { orders: number; amount: number }
interface PeriodStats {
  revenue: number; orders: number; avg_ticket: number
  refund_orders: number; refund_amount: number
  by_source: Record<string, SourceStat>
  top_items: { name: string; qty: number; amount: number }[]
}

// ── State ────────────────────────────────────────────────
const loading     = ref(true)
const summaryData = ref<Record<string, any> | null>(null)
const period      = ref<'day' | 'week' | 'month' | 'year'>('day')
const recentSales = ref<any[]>([])

const PERIOD_LABELS: Record<string, string> = {
  day: '今日', week: '本週', month: '本月', year: '今年',
}
const SOURCE_LABEL: Record<string, string> = {
  pos: 'POS 現場', cust_order: '掃碼點餐', ubereats: 'UberEats', foodpanda: 'foodpanda',
}
const SOURCE_COLOR: Record<string, string> = {
  pos: 'primary', cust_order: 'info', ubereats: 'dark', foodpanda: 'danger',
}

// ── Computed ─────────────────────────────────────────────
const stats = computed<PeriodStats | null>(() => summaryData.value?.[period.value] ?? null)
const pending = computed(() => summaryData.value?.pending ?? { cust_orders: 0, delivery_orders: 0 })

const sources = computed(() => {
  const s = stats.value
  if (!s) return []
  const total = s.revenue || 0
  return Object.entries(s.by_source)
    .map(([key, v]) => ({
      key, label: SOURCE_LABEL[key] ?? key, color: SOURCE_COLOR[key] ?? 'secondary',
      orders: v.orders, amount: v.amount,
      pct: total ? Math.round((v.amount / total) * 100) : 0,
    }))
    .sort((a, b) => b.amount - a.amount)
})

// ── Load ─────────────────────────────────────────────────
async function load() {
  loading.value = true
  try {
    const [sumR, salesR] = await Promise.all([
      http.get('/analytics/summary'),
      http.get('/pos/sales', { params: { limit: 8 } }).catch(() => ({ data: { data: [] } })),
    ])
    summaryData.value = sumR.data?.data ?? null
    recentSales.value = salesR.data?.data ?? []
  } catch (e: any) {
    toast.show('儀表板載入失敗：' + (e?.response?.data?.message || e?.message || e), 'danger')
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <!-- ── 期間切換 ─────────────────────────────────────── -->
  <div class="d-flex align-items-center justify-content-between flex-wrap gap-2 mb-3">
    <ul class="nav nav-pills" id="analytics-tabs">
      <li v-for="(label, key) in PERIOD_LABELS" :key="key" class="nav-item">
        <a class="nav-link" :class="{ active: period === key }" href="#"
           @click.prevent="period = key as any">{{ label }}</a>
      </li>
    </ul>
    <button class="btn btn-sm btn-outline-secondary" :disabled="loading" @click="load"
            aria-label="重新整理" title="重新整理">
      <i class="bi bi-arrow-clockwise"></i>
    </button>
  </div>

  <!-- ── 營業數字 ─────────────────────────────────────── -->
  <div class="row g-3 mb-3">
    <div class="col-6 col-lg-3">
      <div class="stat-card">
        <div class="stat-icon bg-primary bg-opacity-10 text-primary"><i class="bi bi-cash-stack"></i></div>
        <div>
          <div class="stat-num">{{ loading || !stats ? '-' : fmtMoney(stats.revenue, '$') }}</div>
          <div class="stat-label">{{ PERIOD_LABELS[period] }}營業額</div>
        </div>
      </div>
    </div>
    <div class="col-6 col-lg-3">
      <div class="stat-card">
        <div class="stat-icon bg-success bg-opacity-10 text-success"><i class="bi bi-receipt"></i></div>
        <div>
          <div class="stat-num">{{ loading || !stats ? '-' : stats.orders }}</div>
          <div class="stat-label">單數</div>
        </div>
      </div>
    </div>
    <div class="col-6 col-lg-3">
      <div class="stat-card">
        <div class="stat-icon bg-info bg-opacity-10 text-info"><i class="bi bi-person"></i></div>
        <div>
          <div class="stat-num">{{ loading || !stats ? '-' : fmtMoney(stats.avg_ticket, '$') }}</div>
          <div class="stat-label">客單價</div>
        </div>
      </div>
    </div>
    <div class="col-6 col-lg-3">
      <div class="stat-card">
        <div class="stat-icon bg-danger bg-opacity-10 text-danger"><i class="bi bi-arrow-counterclockwise"></i></div>
        <div>
          <div class="stat-num">{{ loading || !stats ? '-' : stats.refund_orders }}</div>
          <div class="stat-label">
            退款<span v-if="stats?.refund_amount">（{{ fmtMoney(stats.refund_amount, '$') }}）</span>
          </div>
        </div>
      </div>
    </div>
  </div>

  <!-- ── 待處理 ───────────────────────────────────────── -->
  <div class="row g-3 mb-3">
    <div class="col-6">
      <RouterLink to="/admin/cust-orders" class="stat-card text-decoration-none text-reset pending-link">
        <div class="stat-icon bg-warning bg-opacity-10 text-warning"><i class="bi bi-qr-code"></i></div>
        <div>
          <div class="stat-num">{{ loading ? '-' : pending.cust_orders }}</div>
          <div class="stat-label">掃碼點單待處理</div>
        </div>
      </RouterLink>
    </div>
    <div class="col-6">
      <RouterLink to="/admin/delivery-orders" class="stat-card text-decoration-none text-reset pending-link">
        <div class="stat-icon bg-warning bg-opacity-10 text-warning"><i class="bi bi-scooter"></i></div>
        <div>
          <div class="stat-num">{{ loading ? '-' : pending.delivery_orders }}</div>
          <div class="stat-label">外送新訂單</div>
        </div>
      </RouterLink>
    </div>
  </div>

  <div class="row g-3">
    <!-- ── 銷售管道 ───────────────────────────────────── -->
    <div class="col-12 col-xl-5">
      <div class="table-card h-100">
        <div class="table-header">
          <h6><i class="bi bi-pie-chart me-1 text-primary"></i>銷售管道</h6>
        </div>
        <div class="p-3">
          <div v-if="!sources.length" class="text-muted small text-center py-3">
            {{ loading ? '載入中…' : `${PERIOD_LABELS[period]}尚無銷售` }}
          </div>
          <div v-for="s in sources" :key="s.key" class="mb-3">
            <div class="d-flex justify-content-between small mb-1">
              <span><span class="badge me-1" :class="`bg-${s.color}`">{{ s.label }}</span>{{ s.orders }} 單</span>
              <span class="fw-semibold">{{ fmtMoney(s.amount, '$') }}<span class="text-muted ms-1">{{ s.pct }}%</span></span>
            </div>
            <div class="progress" style="height: 6px" role="progressbar" :aria-valuenow="s.pct"
                 aria-valuemin="0" aria-valuemax="100" :aria-label="`${s.label} ${s.pct}%`">
              <div class="progress-bar" :class="`bg-${s.color}`" :style="{ width: s.pct + '%' }"></div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- ── 熱銷品項 ───────────────────────────────────── -->
    <div class="col-12 col-xl-7">
      <div class="table-card h-100">
        <div class="table-header">
          <h6><i class="bi bi-fire me-1 text-danger"></i>{{ PERIOD_LABELS[period] }}熱銷品項</h6>
        </div>
        <div class="table-responsive">
          <table v-stack-table class="table mb-0">
            <thead>
              <tr><th class="wpx-36">#</th><th>品項</th><th class="text-end">數量</th><th class="text-end">金額</th></tr>
            </thead>
            <tbody>
              <tr v-if="!stats?.top_items?.length">
                <td colspan="4" class="text-center text-muted py-3">{{ loading ? '載入中…' : '尚無資料' }}</td>
              </tr>
              <tr v-for="(t, i) in stats?.top_items" :key="t.name">
                <td class="text-muted">{{ i + 1 }}</td>
                <td class="fw-semibold">{{ t.name }}</td>
                <td class="text-end">{{ t.qty }}</td>
                <td class="text-end">{{ fmtMoney(t.amount, '$') }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- ── 最近銷售 ───────────────────────────────────── -->
    <div class="col-12">
      <div class="table-card">
        <div class="table-header">
          <h6><i class="bi bi-clock-history me-1 text-primary"></i>最近銷售</h6>
          <RouterLink to="/admin/pos-sales" class="btn btn-sm btn-outline-primary">全部銷售紀錄</RouterLink>
        </div>
        <div class="table-responsive">
          <table v-stack-table class="table mb-0">
            <thead>
              <tr><th>單號</th><th>來源</th><th>收銀員</th><th class="text-end">金額</th><th>狀態</th><th>時間</th></tr>
            </thead>
            <tbody>
              <tr v-if="!recentSales.length">
                <td colspan="6" class="text-center text-muted py-3">{{ loading ? '載入中…' : '尚無銷售' }}</td>
              </tr>
              <tr v-for="s in recentSales" :key="s._id">
                <td class="fw-semibold">{{ s.order_no }}</td>
                <td>
                  <span class="badge" :class="`bg-${SOURCE_COLOR[s.source || 'pos'] || 'secondary'}`">
                    {{ SOURCE_LABEL[s.source || 'pos'] || s.source }}
                  </span>
                </td>
                <td>{{ s.cashier || '—' }}</td>
                <td class="text-end">{{ fmtMoney(s.total_amount, '$') }}</td>
                <td>
                  <span class="badge" :class="s.status === 'completed' ? 'bg-success' : 'bg-secondary'">
                    {{ s.status === 'completed' ? '完成' : s.status === 'refunded' ? '已退款' : s.status }}
                  </span>
                </td>
                <td class="text-muted small">{{ fmtDate(s.created_at) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
#analytics-tabs .nav-link { padding: 4px 14px; font-size: .85rem; }
#analytics-tabs .nav-link.active { background: var(--accent); color: #fff; }
.pending-link { transition: box-shadow .15s; }
.pending-link:hover { box-shadow: 0 2px 10px rgba(0,0,0,.1); }
</style>
