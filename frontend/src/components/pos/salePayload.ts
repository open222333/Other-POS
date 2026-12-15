/** POS 結帳送出的銷售資料（一般結帳與快結共用，避免兩邊各組一份而不一致） */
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
