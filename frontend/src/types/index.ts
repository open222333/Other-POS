// ─── Auth ────────────────────────────────────────────────
export type Role = 'super_admin' | 'admin' | 'operator' | 'cashier' | 'viewer'

export interface MeResponse {
  success:       boolean
  username:      string
  role:          Role
  store_ids:     string[]
  template_id:   string | null
  template_name: string | null
  pages_enabled: Record<string, boolean> | null
}

// ─── User ────────────────────────────────────────────────
export interface User {
  _id:         string
  username:    string
  role:        Role
  store_ids:   string[]
  template_id: string | null
  created_at?: string
  locked?:     boolean
}

// ─── Store ───────────────────────────────────────────────
export interface Store {
  _id:           string
  name:          string
  code:          string
  status:        string
  store_role_id: string | null
  created_at:    string
}

// ─── StoreRole ───────────────────────────────────────────
export interface StoreRole {
  _id:         string
  name:        string
  description: string
  is_system:   boolean
  created_at:  string
}

// ─── UserTemplate ────────────────────────────────────────
export interface UserTemplate {
  _id:           string
  name:          string
  role:          Role
  description:   string
  pages_enabled: Record<string, boolean>
  is_system:     boolean
  created_at:    string
}

// ─── Customer Order ──────────────────────────────────────
// ─── 以下型別對齊後端輸出（src/models/*.py 的 _fmt／to_json）。頁面請從這裡 import，不要再各自宣告 ───

// ─── 顧客點單（customer_orders）──────────────────────────
/** 後端 src/constants.py CustomerOrderStatus */
export type OrderStatus = 'pending' | 'processing' | 'completed' | 'cancelled'

export interface CustOrderItem {
  item_id:         string
  item_name:       string
  qty:             number
  price:           number
  customizations?: string[]
  note?:           string
}

export interface StatusLogEntry {
  status: string
  by:     string
  at:     string
}

export interface CustomerOrder {
  _id:         string
  order_no:    string
  table_no:    string
  items:       CustOrderItem[]
  total:       number
  status:      OrderStatus | string
  remark?:     string
  store_id?:   string | null
  created_at:  string
  updated_at?: string
  status_log?: StatusLogEntry[]
}

// ─── POS 銷售單（pos_orders）─────────────────────────────
/** 後端 src/constants.py PosOrderStatus；名稱與顏色見 utils/format.ts SALE_STATUS_LABEL */
export type SaleStatus = 'pending' | 'completed' | 'refunding' | 'refunded'
  | 'payment_failed' | 'payment_error' | 'refund_error'

export interface PosItem {
  menu_item_id?:            string | null
  product_name:             string   // 品項名稱（欄位名沿用 WMS 版）
  unit?:                    string
  quantity:                 number
  unit_price:               number
  subtotal:                 number
  customizations_selected?: { group_name: string; choice_name: string; extra_price: number }[]
}

export interface PosSale {
  _id:              string
  order_no:         string
  source?:          string        // pos / cust_order / ubereats / foodpanda
  order_type?:      string        // [P11] 見 components/pos/types.ts ORDER_TYPES
  cashier?:         string
  store_id?:        string | null
  items:            PosItem[]
  subtotal:         number
  discount:         number
  total_amount:     number
  payment_type:     string
  cash_amount?:     number
  card_amount?:     number
  change_amount?:   number
  status:           SaleStatus | string
  payment_error?:   string
  provider_txn_id?: string
  remark?:          string
  refund_reason?:   string
  created_at:       string
  refunded_at?:     string
}

// ─── 外送 ────────────────────────────────────────────────
export type DeliveryPlatform = 'ubereats' | 'foodpanda'
/** 後端 src/constants.py DeliveryOrderStatus（只能往前推進） */
export type DeliveryOrderStatus = 'new' | 'confirmed' | 'preparing' | 'ready'
  | 'picked_up' | 'delivered' | 'cancelled'

// ─── 設定 ────────────────────────────────────────────────
export interface PaymentMethod {
  id:         string
  label:      string
  enabled:    boolean
  has_cash:   boolean
  sort_order: number
}
