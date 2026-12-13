// [REFACTOR] 自 PosView.vue 拆出（共用型別）
export interface SelectionItem {
  group_id:    string
  group_name:  string
  choice_id:   string
  choice_name: string
  extra_price: number
}

export interface CartRow {
  item:       any
  quantity:   number
  selections: SelectionItem[]
}

/** [P11] 訂單類型（與後端 src/constants.py OrderType 一致） */
export const ORDER_TYPES = [
  { id: 'dine_in',  label: '內用',     icon: 'bi-cup-hot' },
  { id: 'takeout',  label: '外帶',     icon: 'bi-bag' },
  { id: 'phone',    label: '電話訂餐', icon: 'bi-telephone' },
  { id: 'delivery', label: '外送',     icon: 'bi-bicycle' },
  { id: 'online',   label: '線上點餐', icon: 'bi-globe' },
] as const

export const ORDER_TYPE_LABEL: Record<string, string> =
  Object.fromEntries(ORDER_TYPES.map(t => [t.id, t.label]))
