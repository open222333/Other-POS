<!-- [P10][P11] 每小時營業額（台灣時間）、品項銷售排行、訂單類型分布。後台報表與 POS 今日統計共用 -->
<template>
  <div class="sb-wrap" :class="{ compact }">
    <!-- 每小時營業額：單一數列直條圖（只畫有營業的時段範圍），滑過顯示數字 -->
    <section class="sb-card">
      <h6 class="sb-title"><i class="bi bi-clock me-1"></i>每小時營業額</h6>
      <div v-if="!hoursShown.length" class="text-muted small py-3 text-center">此期間沒有銷售</div>
      <template v-else>
        <div class="sb-hours" role="img" :aria-label="hourAria">
          <div v-for="h in hoursShown" :key="h.hour" class="sb-hcol" tabindex="0"
               :title="`${h.hour}:00–${h.hour}:59　NT$ ${fmt(h.amount)}（${h.orders} 單）`">
            <div class="sb-hval">{{ h.amount === peakAmount && h.amount > 0 ? fmt(h.amount) : '' }}</div>
            <div class="sb-hbar-track">
              <div class="sb-hbar" :style="{ height: pct(h.amount, peakAmount) }"></div>
            </div>
            <div class="sb-hlabel">{{ h.hour }}</div>
          </div>
        </div>
        <div class="sb-note">時（台灣時間）· 只標出最高時段金額，其他滑過或點選查看</div>
      </template>
    </section>

    <div class="sb-row">
      <!-- 品項排行：表格＋行內長條 -->
      <section class="sb-card sb-grow">
        <h6 class="sb-title"><i class="bi bi-trophy me-1"></i>品項銷售排行</h6>
        <div v-if="!items.length" class="text-muted small py-3 text-center">此期間沒有品項資料</div>
        <table v-else class="table table-sm mb-0 sb-table">
          <thead><tr><th>#</th><th>品項</th><th class="text-end">數量</th><th class="text-end">金額</th></tr></thead>
          <tbody>
            <tr v-for="(it, i) in items" :key="it.name">
              <td class="text-muted">{{ i + 1 }}</td>
              <td>
                <div class="sb-name">{{ it.name }}</div>
                <div class="sb-inline-track"><div class="sb-inline-bar" :style="{ width: pct(it.quantity, maxQty) }"></div></div>
              </td>
              <td class="text-end fw-semibold">{{ it.quantity }}</td>
              <td class="text-end">{{ fmt(it.amount) }}</td>
            </tr>
          </tbody>
        </table>
        <div v-if="items.length" class="sb-note">金額為品項小計，未扣整單折扣</div>
      </section>

      <!-- 訂單類型 -->
      <section class="sb-card sb-types">
        <h6 class="sb-title"><i class="bi bi-ui-radios me-1"></i>訂單類型</h6>
        <div v-if="!types.length" class="text-muted small py-3 text-center">—</div>
        <div v-for="t in types" :key="t.order_type" class="sb-type">
          <div class="d-flex justify-content-between small">
            <span class="fw-semibold">{{ t.label }}</span>
            <span>{{ t.orders }} 單 · {{ fmtMoney(t.amount) }}</span>
          </div>
          <div class="sb-inline-track"><div class="sb-inline-bar" :style="{ width: pct(t.amount, maxTypeAmt) }"></div></div>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { fmtMoney } from '@/utils/format'

export interface HourRow { hour: number; orders: number; amount: number }
export interface ItemRow { name: string; quantity: number; amount: number }
export interface TypeRow { order_type: string; label: string; orders: number; amount: number }

const props = defineProps<{
  hourly?:        HourRow[]
  topItems?:      ItemRow[]
  byOrderType?:   TypeRow[]
  compact?:       boolean
  maxItems?:      number
}>()

// 圖表內的數字不帶幣別；有幣別的地方用 fmtMoney
const fmt = (n: number) => fmtMoney(n || 0, '').trim()
const pct = (v: number, max: number) => `${max > 0 ? Math.max(2, (v / max) * 100) : 0}%`

// 只顯示第一個到最後一個有營業的時段（含中間空檔），避免 24 欄大多是 0
const hoursShown = computed(() => {
  const h = props.hourly || []
  const active = h.filter(x => x.orders > 0).map(x => x.hour)
  if (!active.length) return []
  const lo = Math.min(...active), hi = Math.max(...active)
  return h.filter(x => x.hour >= lo && x.hour <= hi)
})
const peakAmount = computed(() => Math.max(0, ...hoursShown.value.map(h => h.amount)))
const hourAria   = computed(() => hoursShown.value.map(h => `${h.hour} 時 ${h.amount} 元`).join('，'))

const items      = computed(() => (props.topItems || []).slice(0, props.maxItems ?? 20))
const maxQty     = computed(() => Math.max(0, ...items.value.map(i => i.quantity)))
const types      = computed(() => props.byOrderType || [])
const maxTypeAmt = computed(() => Math.max(0, ...types.value.map(t => t.amount)))
</script>

<style scoped>
.sb-wrap { display: flex; flex-direction: column; gap: 12px; }
.sb-row  { display: flex; gap: 12px; flex-wrap: wrap; }
.sb-grow { flex: 2 1 320px; }
.sb-types { flex: 1 1 220px; }
.sb-card { background: var(--card-bg, var(--bs-body-bg, #fff)); border: 1px solid var(--bs-border-color, #e5e7eb);
           border-radius: 12px; padding: 12px 14px; }
.sb-title { font-size: .9rem; font-weight: 700; margin-bottom: 10px; }
.sb-note  { font-size: .72rem; color: var(--bs-secondary-color, #6b7280); margin-top: 6px; }

.sb-hours { display: flex; align-items: flex-end; gap: 2px; height: 150px; }
.sb-hcol  { flex: 1; min-width: 14px; display: flex; flex-direction: column; align-items: center; height: 100%; outline: none; }
.sb-hcol:focus-visible .sb-hbar, .sb-hcol:hover .sb-hbar { filter: brightness(.85); }
.sb-hval  { font-size: .68rem; height: 16px; white-space: nowrap; color: var(--bs-body-color); }
.sb-hbar-track { flex: 1; width: 100%; display: flex; align-items: flex-end; }
.sb-hbar  { width: 100%; max-width: 28px; margin: 0 auto; background: var(--bs-primary, #4f6ef7); border-radius: 4px 4px 0 0; }
.sb-hlabel { font-size: .68rem; color: var(--bs-secondary-color, #6b7280); margin-top: 3px; }

.sb-table td, .sb-table th { vertical-align: middle; font-size: .82rem; }
.sb-name { font-weight: 600; }
.sb-inline-track { height: 6px; background: var(--bs-tertiary-bg, #f1f5f9); border-radius: 4px; margin-top: 3px; }
.sb-inline-bar   { height: 100%; background: var(--bs-primary, #4f6ef7); border-radius: 4px; }
.sb-type { margin-bottom: 10px; }

.compact .sb-hours { height: 110px; }
.compact .sb-card { padding: 10px 12px; }
</style>
