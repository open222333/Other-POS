/**
 * 前端的角色等級與操作權限（只用來決定按鈕顯示／導向，真正的檢查在後端）。
 * ROLE_LEVELS 必須與後端 src/permissions.py ROLE_LEVELS 一致；
 * PERMISSIONS 的最低角色必須與對應 API 的 @require_role 一致。
 * tests/unit/test_frontend_codes.py 會比對兩邊，改一邊忘了改另一邊時測試會失敗。
 */
import type { Role } from '@/types'

export const ROLE_LEVELS: Record<Role, number> = {
  super_admin: 4,
  admin:       3,
  operator:    2,
  cashier:     1,
  viewer:      0,
}

/** 操作 → 最低角色（對應後端端點寫在註解） */
export const PERMISSIONS = {
  'pos.refund':  'operator',   // POST /pos/sales/<sid>/refund  @require_role('admin', 'operator')
} as const satisfies Record<string, Role>

export type Permission = keyof typeof PERMISSIONS

export function roleCan(role: string | null | undefined, action: Permission): boolean {
  if (!role) return false
  if (role === 'super_admin') return true
  return (ROLE_LEVELS[role as Role] ?? -1) >= ROLE_LEVELS[PERMISSIONS[action]]
}
