<!-- [REFACTOR] 自 PosView.vue 拆出 -->
<template>
  <!-- Right: Cart -->
  <div id="panel-cart">
    <div id="cart-header">
      <div>
        <h6 class="d-inline"><i class="bi bi-cart3 me-1"></i>購物車</h6>
        <span v-if="cart.length" id="cart-count">{{ cartTotal.count }}</span>
      </div>
      <button class="tb-btn danger fz-75" style="padding:4px 10px" @click="emit('clear')">
        <i class="bi bi-trash"></i>清空
      </button>
    </div>

    <!-- [P11] 訂單類型：先選才能點餐，點完可改 -->
    <div id="order-type-bar" :class="{ 'need-pick': !orderType, flash: orderTypeFlash }" role="radiogroup" aria-label="訂單類型">
      <button v-for="t in ORDER_TYPES" :key="t.id" type="button" class="ot-btn" role="radio"
              :class="{ active: orderType === t.id }" :aria-checked="orderType === t.id"
              @click="emit('update:orderType', t.id)">
        <i class="bi" :class="t.icon"></i><span>{{ t.label }}</span>
      </button>
    </div>
    <div v-if="!orderType" class="ot-hint">請先選擇訂單類型</div>

    <div id="cart-empty" :class="{ hidden: cart.length > 0 }">
      <i class="bi bi-cart-x"></i>
      <span>購物車空空如也</span>
    </div>

    <div id="cart-items">
      <div v-for="(row, idx) in cart" :key="idx" class="cart-row">
        <div class="cart-info"
             :class="{ 'cart-info-editable': isMenuMode && row.item.applied_groups?.length }"
             @click="emit('edit-item', idx)">
          <div class="cart-name">
            {{ row.item.name }}
            <i v-if="isMenuMode && row.item.applied_groups?.length"
               class="bi bi-pencil-square cart-edit-icon"></i>
          </div>
          <div v-if="row.selections?.length" class="cart-options">
            {{ row.selections.map((s: any) => s.choice_name).join(' · ') }}
          </div>
        </div>
        <div class="cart-qty-ctrl">
          <button class="qty-btn" :aria-label="`減少 ${row.item.name}`" @click="emit('change-qty', idx, -1)">－</button>
          <span class="qty-val qty-val-click" @click.stop="emit('open-qty-numpad', idx)">{{ row.quantity }}</span>
          <button class="qty-btn" :aria-label="`增加 ${row.item.name}`" @click="emit('change-qty', idx, 1)">＋</button>
        </div>
        <div class="cart-price">NT$ {{ rowPrice(row) * row.quantity }}</div>
        <button type="button" class="cart-del" :aria-label="`移除 ${row.item.name}`" title="移除"
                @click="emit('remove', idx)"><i class="bi bi-x-circle"></i></button>
      </div>
    </div>

    <div id="cart-footer">
      <div class="cf-row">
        <span class="cf-label">小計</span>
        <span class="cf-val">NT$ {{ cartTotal.subtotal }}</span>
      </div>
      <div class="cf-row">
        <span class="cf-label">折扣</span>
        <div class="d-flex align-items-center gap-1">
          <span class="fz-82" style="color:#9ca3af">$</span>
          <input class="wpx-80 text-end fz-85 fw-semibold" v-model.number="discountModel" type="number" min="0" step="1"
                 style="border:1.5px solid #e2e8f0; border-radius:7px; padding:4px 8px" />
        </div>
      </div>
      <div v-if="discountPresets.length && cart.length" class="disc-presets">
        <button v-for="p in discountPresets" :key="p.label"
                class="disc-btn"
                @click="emit('apply-preset', p)">
          {{ p.label }}
        </button>
      </div>
      <div class="cf-row" id="cf-total-row">
        <span id="cf-total-lbl">合計</span>
        <span id="cf-total">NT$ {{ cartTotal.total }}</span>
      </div>
      <!-- [P8] 快結：用預設付款方式、金額剛好直接成交，不開付款視窗 -->
      <div class="checkout-row">
        <button v-if="quickPayLabel" id="btn-quick" :disabled="cart.length === 0 || quickBusy || !orderType"
                @click="emit('quick-checkout')" :title="`以${quickPayLabel}、金額剛好直接成交`">
          <span v-if="quickBusy" class="spinner-border spinner-border-sm"></span>
          <i v-else class="bi bi-lightning-charge-fill fz-110"></i>快結<small>{{ quickPayLabel }}</small>
        </button>
        <button id="btn-checkout" :disabled="cart.length === 0 || quickBusy || !orderType" @click="emit('checkout')">
          <i class="bi bi-credit-card-2-front-fill fz-110"></i>結帳
        </button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { CartRow } from './types'
import { ORDER_TYPES } from './types'

const props = defineProps<{
  cart:            CartRow[]
  discount:        number
  discountPresets: { label: string; type: 'percent'|'fixed'; value: number }[]
  isMenuMode:      boolean
  cartTotal:       { subtotal: number; total: number; count: number }
  rowPrice:        (row: CartRow) => number
  quickPayLabel?:  string    // [P8] 空字串＝不顯示快結（預設付款方式需掃碼）
  quickBusy?:      boolean
  orderType:       string    // [P11]
  orderTypeFlash?: boolean   // 未選類型就點品項時閃一下提醒
}>()

const emit = defineEmits<{
  (e: 'update:discount', v: number): void
  (e: 'clear'): void
  (e: 'edit-item', idx: number): void
  (e: 'change-qty', idx: number, delta: number): void
  (e: 'open-qty-numpad', idx: number): void
  (e: 'remove', idx: number): void
  (e: 'apply-preset', p: { label: string; type: 'percent'|'fixed'; value: number }): void
  (e: 'checkout'): void
  (e: 'quick-checkout'): void
  (e: 'update:orderType', v: string): void
}>()

const discountModel = computed({
  get: () => props.discount,
  set: v => emit('update:discount', v),
})
</script>

<style scoped>
/* Cart panel */
#panel-cart { flex: none; width: var(--cart-ratio); min-width: 260px; display: flex; flex-direction: column; overflow: hidden; background: #fff; border-left: 1px solid #e8eaf0; }
#cart-header { flex-shrink: 0; padding: 12px 16px; border-bottom: 1px solid #edf0f7;
               display: flex; align-items: center; justify-content: space-between; }
#cart-header h6 { font-size: .92rem; font-weight: 700; margin: 0; }
/* [P11] 訂單類型 */
#order-type-bar { flex-shrink: 0; display: grid; grid-template-columns: repeat(5, 1fr); gap: 4px; padding: 8px 10px 4px; }
.ot-btn { border: 1.5px solid #e2e8f0; background: #fff; border-radius: 9px; padding: 6px 2px; cursor: pointer;
          display: flex; flex-direction: column; align-items: center; gap: 1px; font-size: .74rem; font-weight: 700; color: #475569;
          line-height: 1.1; min-height: 44px; justify-content: center; }
.ot-btn i { font-size: 1rem; }
.ot-btn.active { background: var(--accent, #4f6ef7); border-color: var(--accent, #4f6ef7); color: #fff; }
#order-type-bar.need-pick .ot-btn { border-color: #f59e0b; }
#order-type-bar.flash { animation: ot-flash .5s 2; }
@keyframes ot-flash { 50% { background: #fef3c7; } }
.ot-hint { flex-shrink: 0; font-size: .75rem; color: #b45309; text-align: center; padding: 0 10px 4px; font-weight: 600; }
#cart-count { background: var(--accent); color: #fff; border-radius: 20px; font-size: .72rem; font-weight: 700; padding: 1px 8px; margin-left: 6px; }
#cart-empty { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; color: #9ca3af; gap: 8px; font-size: .88rem; }
#cart-empty.hidden { visibility: hidden; }
#cart-empty i { font-size: 2.5rem; opacity: .35; }
#cart-items { flex: 0 1 auto; min-height: 0; overflow-y: auto; padding: 0 12px; touch-action: pan-y; }
.cart-row { display: flex; align-items: center; gap: 10px; padding: 10px 0; border-bottom: 1px solid #f3f4f6; }
.cart-row:last-child { border-bottom: none; }
.cart-info { flex: 1; min-width: 0; }
.cart-name    { font-size: .85rem; font-weight: 600; color: #1e2235; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cart-options { font-size: .7rem; color: #6366f1; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cart-qty-ctrl { display: flex; align-items: center; gap: 4px; flex-shrink: 0; }
.qty-btn { width: 36px; height: 36px; border-radius: 8px; border: 1.5px solid #e2e8f0; background: #f8f9fb; font-size: 1rem; cursor: pointer; display: flex; align-items: center; justify-content: center; transition: .1s; font-weight: 600; }
.qty-btn:hover { background: #e8eaf0; }
.qty-val { min-width: 28px; text-align: center; font-weight: 700; font-size: .88rem; }
.cart-price { font-size: .88rem; font-weight: 800; color: var(--accent); min-width: 72px; text-align: right; flex-shrink: 0; }
.cart-del { color: #9ca3af; cursor: pointer; font-size: 1.1rem; width: 36px; height: 36px; border: 0; background: none;
            display: inline-flex; align-items: center; justify-content: center; border-radius: 8px; transition: color .1s; flex-shrink: 0; }
.cart-del:hover, .cart-del:focus-visible { color: #ef4444; background: #fef2f2; }
#cart-footer { flex-shrink: 0; padding: 14px 16px; border-top: 2px solid #f3f4f6; background: #fff; }
.cf-row { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.cf-label { font-size: .83rem; color: #6b7280; }
.cf-val   { font-size: .83rem; font-weight: 600; }
.disc-presets { display: flex; flex-wrap: wrap; gap: 5px; margin-bottom: 8px; }
.disc-btn {
  padding: 3px 10px; font-size: .75rem; font-weight: 600;
  border: 1.5px solid #6366f1; border-radius: 20px;
  background: #fff; color: #6366f1; cursor: pointer; transition: all .15s;
}
.disc-btn:hover { background: #6366f1; color: #fff; }
#cf-total-row { padding: 10px 0; border-top: 1.5px dashed #e2e8f0; margin-top: 4px; }
#cf-total { font-size: 1.6rem; font-weight: 900; color: var(--accent); }
#btn-checkout { width: 100%; padding: 14px; font-size: 1rem; font-weight: 800;
                border-radius: 12px; background: var(--accent); color: #fff; border: none;
                cursor: pointer; transition: background .15s; display: flex; align-items: center; justify-content: center; gap: 8px; margin-top: 10px; }
#btn-checkout:hover { background: var(--accent-dark); }
#btn-checkout:disabled { background: #9ca3af; cursor: not-allowed; }
.checkout-row { display: flex; gap: 8px; }
.checkout-row #btn-checkout { flex: 1; }
#btn-quick { flex: 1; padding: 10px 8px; font-size: 1rem; font-weight: 800; border-radius: 12px; margin-top: 10px;
             background: #16a34a; color: #fff; border: none; cursor: pointer; transition: background .15s;
             display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 0; line-height: 1.15; }
#btn-quick small { font-size: .7rem; font-weight: 600; opacity: .9; }
#btn-quick:hover { background: #15803d; }
#btn-quick:disabled { background: #9ca3af; cursor: not-allowed; }

/* ── 購物車品項可編輯 ── */
.cart-info-editable { cursor: pointer; }
.cart-info-editable:hover .cart-name { color: #6366f1; }
.cart-edit-icon { font-size: .65rem; color: #9ca3af; margin-left: 4px; vertical-align: middle; }
.qty-val-click { cursor: pointer; text-decoration: underline dotted #9ca3af; min-width: 1.8rem; text-align: center; }
.qty-val-click:hover { color: #6366f1; text-decoration-color: #6366f1; }

/* [REFACTOR] .tb-btn 樣式複製自 PosView.vue Topbar 區塊（清空按鈕使用） */
.tb-btn { background: #2c3148; border: 1px solid #3d4566; color: #cbd5e1;
          border-radius: 7px; padding: 5px 10px; font-size: .78rem; cursor: pointer;
          display: flex; align-items: center; gap: 5px; white-space: nowrap; transition: background .15s; }
.tb-btn:hover { background: #3a4060; }
.tb-btn.danger { border-color: #7f1d1d; color: #fca5a5; }
.tb-btn.danger:hover { background: #7f1d1d; }
/* 平板／手機（觸控）：觸控目標至少 44px */
@media (pointer: coarse) {
  .qty-btn, .cart-del { width: 44px; height: 44px; }
  .qty-val-click { min-width: 36px; min-height: 44px; display: inline-flex; align-items: center; justify-content: center; }
  .disc-btn { min-height: 44px; padding: 8px 16px; font-size: .85rem; }
  .cart-row { gap: 6px; }
}
</style>
