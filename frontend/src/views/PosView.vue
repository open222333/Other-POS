<template>
  <!-- 直向提示 -->
  <div id="rotate-hint">
    <i class="bi bi-phone-landscape"></i>
    <div class="fz-110 fw-semibold">請旋轉裝置為橫向使用</div>
    <div class="fz-85" style="color:#94a3b8">POS 收銀系統需要橫向模式</div>
  </div>

  <div id="pos-root">
    <!-- ── Topbar ── [REFACTOR] 拆出至 components/pos/PosTopbar.vue -->
    <PosTopbar
      v-model:store="activeStore"
      v-model:menu="selectedMenu"
      :stores="loggedIn ? auth.storeList : (publicStore ? [publicStore] : [])"
      :menus="storeMenus"
      :logged-in="loggedIn"
      @show-history="showHistory = true"
      @login="openLogin()"
      @logout="handleLogout"
      @switch-user="switchUser"
      :shift-open="shiftOpen"
      @shift="showShift = true"
    />

    <!-- ── Main ──────────────────────────────────────── -->
    <div id="main">
      <!-- Left: Items ── [REFACTOR] 拆出至 components/pos/PosProductPanel.vue -->
      <!-- [P14] 這台裝置從沒登入過：不知道要顯示哪家店 -->
      <div v-if="!loggedIn && !publicStore && booted" id="panel-need-login">
        <i class="bi bi-person-lock"></i>
        <div class="fw-semibold fz-110">請先登入</div>
        <div class="small text-muted">登入一次後，這台裝置未登入時也會顯示該店菜單</div>
        <button class="btn btn-primary btn-lg px-5 mt-2" @click="openLogin()">登入</button>
      </div>
      <PosProductPanel
        v-else
        :selected-menu="selectedMenu"
        :menus="storeMenus"
        @item-click="handleItemClick"
      />

      <!-- Right: Cart ── [REFACTOR] 拆出至 components/pos/PosCartPanel.vue -->
      <PosCartPanel
        :cart="cart"
        v-model:discount="discount"
        :discount-presets="discountPresets"
        :is-menu-mode="true"
        :cart-total="cartTotal"
        :row-price="rowPrice"
        @edit-item="editCartItem"
        @change-qty="changeQty"
        @open-qty-numpad="openQtyNumpad"
        @remove="removeCart"
        @clear="clearCart"
        @apply-preset="applyPreset"
        @checkout="showPayment = true"
        :quick-pay-label="quickPayMethod ? quickPayMethod.label + (invoiceEnabled ? '・不開發票' : '') : ''"
        :quick-busy="quickBusy"
        @quick-checkout="quickCheckout"
        v-model:order-type="orderType"
        :order-type-flash="orderTypeFlash"
      />
    </div>
  </div>

  <!-- Toast area -->
  <AppToast />

  <!-- ── 客製化選項 Modal ── [REFACTOR] 拆出至 components/pos/PosCustomizeModal.vue -->
  <PosCustomizeModal
    v-if="showCustomModal"
    :target="customTarget"
    :initial-selections="customSelections"
    :is-edit="customCartIdx !== null"
    @close="showCustomModal = false"
    @confirm="onCustomConfirm"
  />

  <!-- ── 數量 Numpad Modal ── [REFACTOR] 拆出至 components/pos/PosQtyNumpadModal.vue -->
  <PosQtyNumpadModal
    v-if="showQtyNumpad"
    @close="showQtyNumpad = false"
    @confirm="onQtyNumpadConfirm"
  />

  <!-- ── Payment Modal ── [REFACTOR] 拆出至 components/pos/PosPaymentModal.vue -->
  <PosPaymentModal
    v-model:show="showPayment"
    :cart="cart"
    :cart-total="cartTotal"
    :discount="discount"
    :pay-methods="payMethods"
    :invoice-enabled="invoiceEnabled"
    :inv-auto-issue="invAutoIssue"
    :row-price="rowPrice"
    :order-type="orderType"
    @success="clearCart"
  />

  <!-- ── 今日銷售記錄 Modal ── [REFACTOR] 拆出至 components/pos/PosHistoryModal.vue -->
  <PosHistoryModal v-model:show="showHistory" />

  <!-- ── [P14] POS 內登入 ── -->
  <PosLoginModal v-if="showLogin" :hint="loginHint" @close="closeLogin" @success="onLoginSuccess" />
  <PosShiftModal v-if="showShift" :store-id="auth.activeStoreId" @close="showShift = false"
                 @changed="(open: boolean) => shiftOpen = open" />
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useToastStore } from '@/stores/toast'
import { useAuthStore } from '@/stores/auth'
import http from '@/api'
import AppToast from '@/components/AppToast.vue'
// [REFACTOR] 自 PosView.vue 拆出的子元件
import PosTopbar from '@/components/pos/PosTopbar.vue'
import PosProductPanel from '@/components/pos/PosProductPanel.vue'
import PosCartPanel from '@/components/pos/PosCartPanel.vue'
import PosCustomizeModal from '@/components/pos/PosCustomizeModal.vue'
import PosQtyNumpadModal from '@/components/pos/PosQtyNumpadModal.vue'
import PosPaymentModal from '@/components/pos/PosPaymentModal.vue'
import PosHistoryModal from '@/components/pos/PosHistoryModal.vue'
import PosLoginModal from '@/components/pos/PosLoginModal.vue'
import PosShiftModal from '@/components/pos/PosShiftModal.vue'
// [REFACTOR] 共用型別拆出至 components/pos/types.ts
import type { SelectionItem, CartRow } from '@/components/pos/types'
import { buildSalePayload, newRequestId, postSale } from '@/components/pos/salePayload'

const toast = useToastStore()
const auth  = useAuthStore()

// ── State ─────────────────────────────────────────
// [POS] 自 Python-ERP_WMS 分出：不再載入產品／倉庫，也沒有「商品模式」；只賣菜單品項
const menus      = ref<any[]>([])
const payMethods = ref<any[]>([{ id: 'cash', label: '現金', enabled: true, has_cash: true }])

const selectedMenu      = ref('')
const defaultMenuId     = ref('')   // 系統設定的 POS 預設菜單

// ── [P14] 未登入：可看菜單、不能操作 ─────────────────
// 顯示哪家店：這台裝置上次登入時的作業店家（存在本機）；從沒登入過則顯示「請先登入」
const LAST_STORE_KEY = 'pos_last_store_id'
const loggedIn    = computed(() => auth.isLoggedIn && !!auth.role)
const publicStore = ref<{ _id: string; name: string } | null>(null)
const booted      = ref(false)
const showLogin   = ref(false)
const showShift   = ref(false)
const shiftOpen   = ref<boolean | null>(null)   // null＝未知（總部未選店家、讀取失敗）

async function loadShift() {
  shiftOpen.value = null
  if (!auth.activeStoreId) return
  try {
    const r = await http.get('/pos/shift/current', { params: { store_id: auth.activeStoreId } })
    shiftOpen.value = !!r.data?.data
  } catch { /* 交班功能可選 */ }
}
const loginHint   = ref('')
let   pendingItem: any = null   // 未登入時點的品項：登入後自動加入購物車

watch(() => auth.activeStoreId, (id, prev) => {
  if (id && loggedIn.value) {
    try { localStorage.setItem(LAST_STORE_KEY, id) } catch { /* 無痕模式等 */ }
    // 切換店家：發票旗標與可用菜單依店家不同，重新載入
    if (prev && id !== prev) bootLoggedIn()
  }
})

// ── 店家與菜單（門市需求 P1、P2：登入即帶入本店菜單）──────
// 作業店家：auth.activeStoreId（登入時依帳號所屬店家／系統設定決定）；總部或多店帳號可在頂列切換
const activeStore = computed({
  get: () => auth.activeStoreId ?? '',
  set: (id: string) => { auth.setActiveStore(id).catch(() => {}) },
})
// 本店可用菜單：屬於目前店家的菜單，加上未指定店家的共用菜單
const storeMenus = computed(() => {
  const sid = auth.activeStoreId
  if (!sid) return menus.value
  return menus.value.filter((m: any) => !m.store_id || m.store_id === sid)
})
// 店家或菜單清單改變時，自動選菜單：維持原選擇 → 系統預設菜單 → 本店第一份
function pickMenu() {
  const list = storeMenus.value
  if (list.some((m: any) => m._id === selectedMenu.value)) return
  const def = list.find((m: any) => m._id === defaultMenuId.value)
  selectedMenu.value = (def ?? list[0])?._id ?? ''
}
watch(storeMenus, pickMenu)

const cart              = ref<CartRow[]>([])
// [P11] 訂單類型：每單先選才能點，結帳／清空後重選
const orderType         = ref('')
const orderTypeFlash    = ref(false)
const discount          = ref(0)
const discountPresets   = ref<{label:string; type:'percent'|'fixed'; value:number}[]>([])

const showPayment       = ref(false)
const showHistory       = ref(false)

// 電子發票啟用狀態（傳入 PosPaymentModal）
const invoiceEnabled = ref(false)
const invAutoIssue   = ref(false)

// ── 客製化 Modal ──────────────────────────────────
const showCustomModal  = ref(false)
const customTarget     = ref<any>(null)
const customSelections = ref<Record<string, string[]>>({})
const customCartIdx    = ref<number | null>(null)  // null = 不使用（已改為點購物車品項才開）

// ── 數量 Numpad ───────────────────────────────────
const showQtyNumpad = ref(false)
const qtyNumpadIdx  = ref<number | null>(null)

// ── Computed ──────────────────────────────────────
function rowPrice(row: CartRow): number {
  const extra = (row.selections || []).reduce((s: number, sel: SelectionItem) => s + (sel.extra_price || 0), 0)
  return (row.item.price || 0) + extra
}

const cartTotal = computed(() => {
  const subtotal = cart.value.reduce((s, r) => s + rowPrice(r) * r.quantity, 0)
  const total    = Math.max(0, subtotal - discount.value)
  const count    = cart.value.reduce((s, r) => s + r.quantity, 0)
  return { subtotal, total, count }
})

// ── Methods ───────────────────────────────────────
function selKey(selections: SelectionItem[]): string {
  return selections.map(s => `${s.group_id}:${s.choice_id}`).sort().join('|')
}

function commitToCart(item: any, selections: SelectionItem[]) {
  const key = selKey(selections)
  const idx = cart.value.findIndex(
    r => r.item._id === item._id && selKey(r.selections) === key
  )
  if (idx >= 0) {
    cart.value[idx].quantity++
  } else {
    cart.value.push({ item, quantity: 1, selections })
  }
}

function handleItemClick(item: any) {
  if (!loggedIn.value) {
    pendingItem = item
    openLogin(`登入後會把「${item.name}」加入購物車`)
    return
  }
  if (!orderType.value) {
    toast.show('請先選擇訂單類型（內用／外帶…）', 'warning')
    orderTypeFlash.value = false
    requestAnimationFrame(() => { orderTypeFlash.value = true })
    setTimeout(() => { orderTypeFlash.value = false }, 1100)
    return
  }
  // 直接加入購物車（套用預設選項），點購物車品項才開客製化 Modal
  const groups: any[] = item.applied_groups || []
  const selections: SelectionItem[] = []
  if (groups.length > 0) {
    for (const grp of groups) {
      const defaults = (grp.choices || []).filter((c: any) => c.is_default)
      for (const ch of defaults) {
        selections.push({
          group_id: grp._id, group_name: grp.name,
          choice_id: ch._id, choice_name: ch.name, extra_price: ch.extra_price || 0,
        })
      }
    }
  }
  commitToCart(item, selections)
}

function editCartItem(idx: number) {
  const row = cart.value[idx]
  const groups: any[] = row.item.applied_groups || []
  if (!groups.length) return
  customTarget.value  = row.item
  customCartIdx.value = idx
  const sel: Record<string, string[]> = {}
  for (const grp of groups) {
    sel[grp._id] = row.selections
      .filter((s: SelectionItem) => s.group_id === grp._id)
      .map((s: SelectionItem) => s.choice_id)
  }
  customSelections.value = sel
  showCustomModal.value  = true
}

// [REFACTOR] 原 confirmCustom() 的購物車寫入部分（選項驗證與組裝移至 PosCustomizeModal）
function onCustomConfirm(selections: SelectionItem[]) {
  if (customCartIdx.value !== null) {
    cart.value[customCartIdx.value].selections = selections
    customCartIdx.value = null
  } else {
    commitToCart(customTarget.value, selections)
  }
  showCustomModal.value = false
}

function openQtyNumpad(idx: number) {
  qtyNumpadIdx.value  = idx
  showQtyNumpad.value = true  // Numpad 輸入內容由 PosQtyNumpadModal 自行管理（掛載時重設為空白）
}

// [REFACTOR] 原 qtyNumpadConfirm()：套用 Numpad 輸入的數量
function onQtyNumpadConfirm(str: string) {
  if (str !== '' && qtyNumpadIdx.value !== null) {
    const qty = parseInt(str) || 0
    if (qty <= 0) cart.value.splice(qtyNumpadIdx.value, 1)
    else          cart.value[qtyNumpadIdx.value].quantity = qty
  }
  showQtyNumpad.value = false
  qtyNumpadIdx.value  = null
}

function changeQty(idx: number, delta: number) {
  cart.value[idx].quantity += delta
  if (cart.value[idx].quantity <= 0) cart.value.splice(idx, 1)
}

function removeCart(idx: number) { cart.value.splice(idx, 1) }
function clearCart() { cart.value = []; discount.value = 0; orderType.value = '' }

// ── [P8] 快結：預設付款方式（付款設定排第一且啟用）、金額剛好，直接成交 ──
const SCAN_PAY_IDS = ['linepay', 'zpay']   // 需掃顧客條碼，不能快結
const quickPayMethod = computed(() => {
  const m = payMethods.value.find((x: any) => x.enabled !== false)
  return m && !SCAN_PAY_IDS.includes(m.id) ? m : null
})
const quickBusy = ref(false)
async function quickCheckout() {
  const m = quickPayMethod.value
  if (!m || !cart.value.length || quickBusy.value) return
  const total = cartTotal.value.total
  quickBusy.value = true
  try {
    await postSale(buildSalePayload({
      cart: cart.value, rowPrice, payType: m.id, hasCash: !!m.has_cash,
      cashAmount: total, total, discount: discount.value,
      storeId: auth.activeStoreId, orderType: orderType.value,
    }, newRequestId()))
    // 快結＝付款視窗的預設「不開立」發票；啟用發票時明確提示，需要發票請改用「結帳」
    toast.show(`快結成功：${m.label} NT$ ${total}${invoiceEnabled.value ? '（未開立發票）' : ''}`, 'success')
    clearCart()
  } catch (e: any) {
    toast.show(e?.response?.data?.message ?? '結帳失敗', 'danger')
  } finally {
    quickBusy.value = false
  }
}

function applyPreset(p: {type: 'percent'|'fixed'; value: number}) {
  const sub = cartTotal.value.subtotal
  if (p.type === 'percent') {
    discount.value = Math.round(sub * (1 - p.value / 100))
  } else {
    discount.value = Math.min(p.value, sub)
  }
}

// ── [P14] 登入／登出 ──────────────────────────────
function openLogin(hint = '') {
  loginHint.value = hint
  showLogin.value = true
}
function closeLogin() {
  showLogin.value = false
  pendingItem = null
}
async function onLoginSuccess() {
  showLogin.value = false
  const item = pendingItem
  pendingItem = null
  await bootLoggedIn()
  if (item) {
    // 登入後的店家可能不同：從新菜單找同一品項
    const found = storeMenus.value.flatMap((m: any) => m.items || [])
      .find((i: any) => i._id === item._id && i.status === 1)
    if (found) handleItemClick(found)
  }
}
function handleLogout() {
  auth.logout()
  clearCart()
  showHistory.value = false
  showPayment.value = false
  bootPublic()
}
// 換人：登出但保留購物車與作業店家，直接開登入視窗
function switchUser() {
  auth.logout()
  showHistory.value = false
  showPayment.value = false
  openLogin('換人登入（購物車內容會保留）')
}

// ── 閒置自動登出（共用平板）：超過設定分鐘數沒有操作就登出，購物車保留 ──
const idleLockMinutes = ref(0)
let lastActivity = Date.now()
let idleTimer: ReturnType<typeof setInterval> | null = null
function markActivity() { lastActivity = Date.now() }
function checkIdle() {
  const mins = idleLockMinutes.value
  if (!mins || !loggedIn.value || showLogin.value) return
  if (Date.now() - lastActivity >= mins * 60_000) {
    auth.logout()
    showHistory.value = false
    showPayment.value = false
    openLogin(`閒置超過 ${mins} 分鐘已自動登出，請重新登入（購物車內容會保留）`)
  }
}
const ACTIVITY_EVENTS = ['pointerdown', 'keydown', 'touchstart'] as const

// 操作中登入過期（refresh 也失敗）：保留購物車，請重新登入
function onUnauthorized() {
  auth.logout()
  openLogin('登入已過期，請重新登入（購物車內容會保留）')
}

async function boot() {
  if (auth.token) {
    if (!auth.ready) await auth.fetchMe()
    if (auth.role) return bootLoggedIn()
    auth.logout()   // token 無效
  }
  return bootPublic()
}

async function bootPublic() {
  menus.value = []
  selectedMenu.value = ''
  publicStore.value = null
  let sid = ''
  try { sid = localStorage.getItem(LAST_STORE_KEY) || '' } catch { /* ignore */ }
  try {
    if (sid) {
      const r = await http.get('/pos/public/menu', { params: { store: sid } })
      const d = r.data?.data || {}
      publicStore.value   = d.store || null
      defaultMenuId.value = d.default_menu_id || ''
      menus.value         = d.menus || []
      pickMenu()
    }
  } catch {
    // 店家已刪除等：當作沒登入過
    try { localStorage.removeItem(LAST_STORE_KEY) } catch { /* ignore */ }
  } finally {
    booted.value = true
  }
}

async function bootLoggedIn() {
  try {
    if (!auth.ready) await auth.fetchMe()
    // 一次取得菜單、付款方式、折扣預設、預設菜單與本店發票旗標（收銀員可讀，不含金鑰）
    const r = await http.get('/pos/bootstrap', { params: { store_id: auth.activeStoreId || undefined } })
    const d = r.data?.data || {}
    const enabled = (d.payment_methods || []).filter((m: any) => m.enabled !== false)
    if (enabled.length) payMethods.value = enabled
    // [REFACTOR] 預設付款方式改由 PosPaymentModal（usePosPayment）watch payMethods 設定
    idleLockMinutes.value = Number(d.idle_lock_minutes ?? 0)
    markActivity()
    invoiceEnabled.value  = !!d.invoice?.enabled
    invAutoIssue.value    = !!d.invoice?.auto_issue
    discountPresets.value = d.discount_presets || []
    defaultMenuId.value   = d.default_menu_id || ''
    menus.value           = d.menus || []
    publicStore.value     = null
    if (auth.activeStoreId) {
      try { localStorage.setItem(LAST_STORE_KEY, auth.activeStoreId) } catch { /* ignore */ }
    }
    pickMenu()
    loadShift()
  } catch {
    toast.show('載入菜單失敗', 'danger')
  } finally {
    booted.value = true
  }
}

onMounted(() => {
  // [REFACTOR] 時鐘與掃描框 focus 移至 PosTopbar
  window.addEventListener('app:unauthorized', onUnauthorized)
  ACTIVITY_EVENTS.forEach(ev => window.addEventListener(ev, markActivity, { passive: true }))
  idleTimer = setInterval(checkIdle, 15_000)
  boot()
})
onUnmounted(() => {
  window.removeEventListener('app:unauthorized', onUnauthorized)
  ACTIVITY_EVENTS.forEach(ev => window.removeEventListener(ev, markActivity))
  if (idleTimer) clearInterval(idleTimer)
})
</script>

<style scoped>
:root {
  --accent:      #4f6ef7;
  --accent-dark: #3a56d4;
  --topbar-h:    56px;
  --cart-ratio:  36%;
}

#rotate-hint {
  display: none;
  position: fixed; inset: 0; z-index: 99999;
  background: #1e2235; color: #fff;
  flex-direction: column; align-items: center; justify-content: center; gap: 16px;
}
@media (orientation: portrait) { #rotate-hint { display: flex; } }

#pos-root {
  position: fixed; inset: 0;
  display: flex; flex-direction: column;
  overflow: hidden; background: #eef0f5;
  font-family: 'Segoe UI', system-ui, sans-serif;
  font-size: 14px;
}

/* Main */
#main { flex: 1; min-height: 0; display: flex; overflow: hidden; }

/* [P14] 從沒登入過的裝置 */
#panel-need-login { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
                    gap: 8px; color: #475569; text-align: center; padding: 24px; }
#panel-need-login > i { font-size: 3rem; color: #94a3b8; }
</style>
