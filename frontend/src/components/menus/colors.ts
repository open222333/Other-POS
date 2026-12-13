/** [P4][P6] 菜單顏色：常用色（淺色系，深色字清楚）與依底色決定字色 */
export const PALETTE = [
  '#fde2e2', '#fed7aa', '#fef08a', '#d9f99d', '#bbf7d0',
  '#a5f3fc', '#bfdbfe', '#ddd6fe', '#fbcfe8', '#e7e5e4',
  '#ef4444', '#f97316', '#eab308', '#22c55e', '#3b82f6', '#8b5cf6',
]

/** 底色夠亮用深色字，否則用白字 */
export function textColorOn(hex: string): string {
  const m = /^#([0-9a-f]{6})$/i.exec(hex || '')
  if (!m) return ''
  const n = parseInt(m[1], 16)
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255]
  const lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255
  return lum > 0.6 ? '#1e2235' : '#ffffff'
}
