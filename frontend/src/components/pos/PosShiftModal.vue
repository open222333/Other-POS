<!-- 收銀交班／開關帳：開班輸入零用金；交班點鈔，系統算應有現金與差額 -->
<template>
  <Teleport to="body">
    <div class="modal-backdrop-custom" @click.self="emit('close')">
      <div class="modal-box-shift" role="dialog" aria-labelledby="shift-title">
        <div class="modal-header">
          <h5 id="shift-title" class="modal-title">
            <i class="bi bi-cash-stack me-1"></i>{{ result ? '交班完成' : shift ? '交班' : '開班' }}
          </h5>
          <button class="btn-close" @click="emit('close')" aria-label="關閉"></button>
        </div>

        <div class="modal-body p-3">
          <div v-if="loading" class="text-center py-4"><span class="spinner-border"></span></div>

          <!-- 交班結果 -->
          <template v-else-if="result">
            <table class="table table-sm mb-3">
              <tbody>
                <tr><th>零用金</th><td class="text-end">{{ fmtMoney(result.opening_cash) }}</td></tr>
                <tr><th>現金收入</th><td class="text-end">{{ fmtMoney(result.cash_sales) }}</td></tr>
                <tr><th>現金退款</th><td class="text-end">− {{ fmtMoney(result.cash_refunds) }}</td></tr>
                <tr class="table-light"><th>應有現金</th><td class="text-end fw-bold">{{ fmtMoney(result.expected_cash) }}</td></tr>
                <tr><th>點鈔金額</th><td class="text-end fw-bold">{{ fmtMoney(result.counted_cash) }}</td></tr>
                <tr :class="diffClass(result.difference)">
                  <th>差額</th>
                  <td class="text-end fw-bold">{{ result.difference > 0 ? '+' : '' }}{{ fmtMoney(result.difference) }}</td>
                </tr>
              </tbody>
            </table>
            <div class="small text-muted mb-3">本班 {{ result.sales_count }} 筆、營業額 {{ fmtMoney(result.sales_total) }}</div>
            <button class="btn btn-primary btn-lg w-100" @click="emit('close')">完成</button>
          </template>

          <!-- 營業中：交班 -->
          <template v-else-if="shift">
            <div class="small text-muted mb-2">
              {{ shift.opened_by }} 於 {{ fmtDate(shift.opened_at) }} 開班
            </div>
            <table class="table table-sm mb-3">
              <tbody>
                <tr><th>零用金</th><td class="text-end">{{ fmtMoney(shift.opening_cash) }}</td></tr>
                <tr><th>現金收入</th><td class="text-end">{{ fmtMoney(shift.cash_sales) }}</td></tr>
                <tr><th>現金退款</th><td class="text-end">− {{ fmtMoney(shift.cash_refunds) }}</td></tr>
                <tr class="table-light"><th>應有現金</th><td class="text-end fw-bold">{{ fmtMoney(shift.expected_cash) }}</td></tr>
              </tbody>
            </table>
            <label class="form-label fw-semibold" for="shift-counted">點鈔金額</label>
            <input id="shift-counted" ref="moneyInput" v-model.number="counted" type="number" min="0" inputmode="decimal"
                   class="form-control form-control-lg mb-2" placeholder="實際清點的現金" @keyup.enter="close" />
            <div v-if="counted !== '' && counted !== null" class="small mb-2" :class="diffText(Number(counted) - shift.expected_cash)">
              差額 {{ Number(counted) - shift.expected_cash > 0 ? '+' : '' }}{{ fmtMoney(Number(counted) - shift.expected_cash) }}
            </div>
            <input v-model="note" class="form-control mb-3" maxlength="200" placeholder="備註（選填，例：短少原因）" />
            <button class="btn btn-danger btn-lg w-100" :disabled="busy || counted === '' || counted === null" @click="close">
              <span v-if="busy" class="spinner-border spinner-border-sm me-1"></span>確認交班
            </button>
          </template>

          <!-- 尚未開班 -->
          <template v-else>
            <label class="form-label fw-semibold" for="shift-opening">零用金</label>
            <input id="shift-opening" ref="moneyInput" v-model.number="opening" type="number" min="0" inputmode="decimal"
                   class="form-control form-control-lg mb-2" placeholder="錢櫃裡的找零現金" @keyup.enter="open" />
            <input v-model="note" class="form-control mb-3" maxlength="200" placeholder="備註（選填）" />
            <button class="btn btn-primary btn-lg w-100" :disabled="busy || opening === '' || opening === null" @click="open">
              <span v-if="busy" class="spinner-border spinner-border-sm me-1"></span>開班
            </button>
          </template>

          <div v-if="errMsg" class="alert alert-danger py-2 small mt-3 mb-0">{{ errMsg }}</div>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { ref, onMounted, nextTick } from 'vue'
import http from '@/api'
import { fmtMoney, fmtDate } from '@/utils/format'

const props = defineProps<{ storeId: string | null }>()
const emit = defineEmits<{
  (e: 'close'): void
  (e: 'changed', open: boolean): void
}>()

const loading = ref(true)
const busy    = ref(false)
const errMsg  = ref('')
const shift   = ref<any>(null)
const result  = ref<any>(null)
const opening = ref<number | '' | null>('')
const counted = ref<number | '' | null>('')
const note    = ref('')
const moneyInput = ref<HTMLInputElement | null>(null)

async function load() {
  loading.value = true
  try {
    const r = await http.get('/pos/shift/current', { params: { store_id: props.storeId || undefined } })
    shift.value = r.data?.data || null
  } catch (e: any) {
    errMsg.value = e?.response?.data?.message ?? '讀取班別失敗'
  } finally {
    loading.value = false
    nextTick(() => moneyInput.value?.focus())
  }
}

async function open() {
  if (opening.value === '' || opening.value === null) return
  busy.value = true; errMsg.value = ''
  try {
    await http.post('/pos/shift/open', { store_id: props.storeId || undefined, opening_cash: opening.value, note: note.value })
    emit('changed', true)
    emit('close')
  } catch (e: any) {
    errMsg.value = e?.response?.data?.message ?? '開班失敗'
  } finally {
    busy.value = false
  }
}

async function close() {
  if (counted.value === '' || counted.value === null) return
  busy.value = true; errMsg.value = ''
  try {
    const r = await http.post('/pos/shift/close', { store_id: props.storeId || undefined, counted_cash: counted.value, note: note.value })
    result.value = r.data?.data
    emit('changed', false)
  } catch (e: any) {
    errMsg.value = e?.response?.data?.message ?? '交班失敗'
  } finally {
    busy.value = false
  }
}

function diffClass(d: number) { return d === 0 ? 'table-success' : 'table-warning' }
function diffText(d: number)  { return d === 0 ? 'text-success' : 'text-danger fw-semibold' }

onMounted(load)
</script>

<style scoped>
.modal-backdrop-custom { position: fixed; inset: 0; background: rgba(0,0,0,.5); z-index: 1060; display: flex; align-items: center; justify-content: center; overflow-y: auto; padding: 16px; }
.modal-box-shift { background: var(--bs-body-bg, #fff); border-radius: 14px; width: 420px; max-width: 95vw; box-shadow: 0 10px 40px rgba(0,0,0,.25); }
.modal-box-shift .modal-header { display: flex; align-items: center; justify-content: space-between; padding: 14px 16px; border-bottom: 1px solid var(--bs-border-color, #e5e7eb); }
.modal-box-shift th { font-weight: 500; color: #6b7280; }
</style>
