/**
 * [U4] 解析後端時間字串。後端一律以 UTC 儲存，但部分 model（操作紀錄、顧客訂單、
 * 分店等）輸出 isoformat() 時沒有加 'Z'，瀏覽器會把它當成當地時間，台灣顯示早 8 小時。
 * 沒有時區標記的「日期＋時間」字串一律視為 UTC；只有日期、已帶 Z／±hh:mm、或 RFC 1123 格式則照原樣解析。
 */
const NAIVE_DATETIME = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/
export function parseServerDate(iso: string | null | undefined): Date | null {
  if (!iso) return null
  const s = String(iso).trim()
  const d = new Date(NAIVE_DATETIME.test(s) ? s.replace(' ', 'T') + 'Z' : s)
  return isNaN(d.getTime()) ? null : d
}

/** 格式化日期時間 */
export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = parseServerDate(iso) ?? new Date(NaN)
  if (isNaN(d.getTime())) return iso
  return d.toLocaleString('zh-TW', {
    year:   'numeric', month:  '2-digit', day:    '2-digit',
    hour:   '2-digit', minute: '2-digit',
  })
}

const pad2 = (n: number) => String(n).padStart(2, '0')
function toDate(v: string | Date | null | undefined): Date | null {
  if (!v) return null
  return v instanceof Date ? v : parseServerDate(v)
}

/** 時:分（HH:MM），例：POS 今日銷售 */
export function fmtTime(v: string | Date | null | undefined, fallback = ''): string {
  const d = toDate(v)
  return d ? `${pad2(d.getHours())}:${pad2(d.getMinutes())}` : fallback
}

/** 月-日 時:分（MM-DD HH:MM），例：狀態紀錄 */
export function fmtShortDateTime(v: string | Date | null | undefined, fallback = ''): string {
  const d = toDate(v)
  return d ? `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}` : fallback
}

/** 年-月-日 時:分[:秒]（YYYY-MM-DD HH:MM[:SS]） */
export function fmtDateTime(v: string | Date | null | undefined, opts: { seconds?: boolean; fallback?: string } = {}): string {
  const d = toDate(v)
  if (!d) return opts.fallback ?? '—'
  const base = `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`
  return opts.seconds ? `${base}:${pad2(d.getSeconds())}` : base
}

/** 格式化金額 */
export function fmtMoney(n: number | string | null | undefined, symbol = 'NT$'): string {
  if (n == null || n === '') return '—'
  const v = Number(n)
  if (!Number.isFinite(v)) return '—'
  const s = Math.abs(v).toLocaleString('zh-TW', { minimumFractionDigits: 0, maximumFractionDigits: 2 })
  return `${v < 0 ? '-' : ''}${symbol} ${s}`
}

/** Role 標籤與顏色 */
export const ROLE_COLOR: Record<string, string> = {
  super_admin: 'dark',
  admin:       'danger',
  operator:    'primary',
  cashier:     'warning',
  viewer:      'secondary',
}
export const ROLE_LABEL: Record<string, string> = {
  super_admin: 'Super Admin（超級管理員）',
  admin:       'Admin（管理員）',
  operator:    'Operator（操作員）',
  cashier:     'Cashier（收銀員）',
  viewer:      'Viewer（唯讀）',
}

/** 訂單狀態顏色 */
export const ORDER_STATUS_COLOR: Record<string, string> = {
  pending:    'warning',
  processing: 'primary',
  completed:  'success',
  cancelled:  'secondary',
}
export const ORDER_STATUS_LABEL: Record<string, string> = {
  pending:    '待處理',
  processing: '處理中',
  completed:  '已完成',
  cancelled:  '已取消',
}

/** 本機（瀏覽器時區）今天的 YYYY-MM-DD；toISOString() 是 UTC，台灣 00:00–08:00 會變成前一天 */
export function localDateStr(d: Date = new Date()): string {
  return d.toLocaleDateString('sv')
}
/** 本機的 YYYY-MM */
export function localMonthStr(d: Date = new Date()): string {
  return localDateStr(d).slice(0, 7)
}

/** 內建付款方式名稱；設定頁自訂的名稱由 composables/usePayLabels 優先套用 */
export const PAY_LABEL: Record<string, string> = {
  cash: '現金', card: '刷卡', mixed: '混合', linepay: 'LINE Pay', zpay: '全支付', unknown: '未記錄',
}
export function payLabel(type: string | null | undefined, custom?: Record<string, string>): string {
  if (!type) return '—'
  return custom?.[type] || PAY_LABEL[type] || type
}

/** POS 銷售單狀態（後端 src/constants.py PosOrderStatus） */
export const SALE_STATUS_LABEL: Record<string, string> = {
  completed:      '已完成',
  refunded:       '已退款',
  refunding:      '退款中',
  pending:        '付款處理中',
  payment_failed: '付款失敗',
  payment_error:  '付款結果不明',
  refund_error:   '退款待補記',
}
export const SALE_STATUS_COLOR: Record<string, string> = {
  completed:      'bg-success',
  refunded:       'bg-secondary',
  refunding:      'bg-info text-dark',
  pending:        'bg-info text-dark',
  payment_failed: 'bg-light text-muted border',
  payment_error:  'bg-danger',
  refund_error:   'bg-warning text-dark',
}
/** 可以按「退款」的狀態：refund_error 是第三方已退款、本系統記帳失敗，再按一次只補記帳 */
export const SALE_REFUNDABLE = ['completed', 'refund_error']

/** 簡短日期（只有日期，無時間） */
export function fmtDay(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = parseServerDate(iso) ?? new Date(NaN)
  if (isNaN(d.getTime())) return iso ?? '—'
  return d.toLocaleDateString('zh-TW')
}
