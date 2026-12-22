/** POS 結帳送出的銷售資料（一般結帳與快結共用，避免兩邊各組一份而不一致） */
import http from '@/api'
import type { CartRow, SelectionItem } from './types'

export function buildSaleItems(cart: CartRow[], rowPrice: (r: CartRow) => number) {
  return cart.map(r => ({
    menu_item_id: r.item._id,
    product_name: r.item.name,   // 品項名稱（欄位名沿用 WMS 版）
    unit:         '份',
    quantity:     r.quantity,
    unit_price:   rowPrice(r),
    customizations_selected: (r.selections || []).map((s: SelectionItem) => ({
      group_name:  s.group_name,
      choice_name: s.choice_name,
      extra_price: s.extra_price,
    })),
  }))
}

/** 掃碼付款：LINE Pay 送 linepay_key，全支付送 zpay_code（後端讀的欄位名稱） */
export function scanPayField(type: string): 'linepay_key' | 'zpay_code' | null {
  if (type === 'linepay') return 'linepay_key'
  if (type === 'zpay')    return 'zpay_code'
  return null
}

/** 每次結帳產生一個冪等鍵；同一次結帳的重送沿用同一個，後端只會建一筆 */
export function newRequestId(): string {
  try { if (crypto?.randomUUID) return crypto.randomUUID() } catch { /* 非 HTTPS 等 */ }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`
}

export interface SalePayloadInput {
  cart:       CartRow[]
  rowPrice:   (r: CartRow) => number
  payType:    string
  hasCash:    boolean
  cashAmount: number          // 收現金額（has_cash 時）
  total:      number
  discount:   number
  storeId?:   string | null
  orderType?: string
  remark?:    string
  scanCode?:  string          // LINE Pay／全支付顧客付款碼
}

/** 組出 POST /pos/sale 的 body（一般結帳、快結共用） */
export function buildSalePayload(o: SalePayloadInput, requestId: string) {
  const payment: Record<string, any> = {
    type:        o.payType,
    cash_amount: o.hasCash ? o.cashAmount : 0,
    card_amount: o.hasCash ? 0 : o.total,
  }
  const scanField = scanPayField(o.payType)
  if (scanField && o.scanCode) payment[scanField] = o.scanCode.trim()
  return {
    client_request_id: requestId,
    store_id:   o.storeId ?? undefined,
    items:      buildSaleItems(o.cart, o.rowPrice),
    payment,
    discount:   o.discount,
    order_type: o.orderType || undefined,
    remark:     o.remark ?? '',
  }
}

/**
 * 送出結帳。沒收到回應（逾時、斷線）時用同一個冪等鍵自動重送一次：
 * 後端若已建單會回傳既有銷售單（duplicate），不會重複記帳。
 */
export async function postSale(body: ReturnType<typeof buildSalePayload>) {
  try {
    return await http.post('/pos/sale', body)
  } catch (e: any) {
    if (e?.response) throw e          // 伺服器明確回應（400／502 等）不重送
    await new Promise(r => setTimeout(r, 800))
    return await http.post('/pos/sale', body)
  }
}
