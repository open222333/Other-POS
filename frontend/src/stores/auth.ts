import { ref, computed } from 'vue'
import { defineStore } from 'pinia'
import http from '@/api'
import type { Role, MeResponse, Store } from '@/types'
import { roleCan, type Permission } from '@/config/permissions'

// 這台裝置的作業店家（與 POS 未登入時顯示的店家共用同一個 key）
const DEVICE_STORE_KEY = 'pos_last_store_id'

export const useAuthStore = defineStore('auth', () => {
  // ── state ──────────────────────────────────────────────
  const token        = ref<string | null>(localStorage.getItem('token'))
  const refreshToken = ref<string | null>(localStorage.getItem('refreshToken'))
  const username     = ref<string | null>(null)
  const role         = ref<Role | null>(null)
  const storeIds     = ref<string[]>([])
  const templateId   = ref<string | null>(null)
  const pagesEnabled = ref<Record<string, boolean> | null>(null)
  const ready        = ref(false)   // /auth/me 是否已完成

  // ── 店家脈絡 ───────────────────────────────────────────
  const storeList     = ref<Store[]>([])          // 使用者可存取的店家清單
  const activeStoreId = ref<string | null>(null)  // 目前作業店家（依 POS 設定為主）

  const activeStore = computed<Store | null>(
    () => storeList.value.find(s => s._id === activeStoreId.value) ?? null
  )
  const activeStoreName = computed<string>(
    () => activeStore.value?.name ?? ''
  )

  // ── getters ────────────────────────────────────────────
  const isLoggedIn   = computed(() => !!token.value)
  const isSuperAdmin = computed(() => role.value === 'super_admin')
  const isAdmin      = computed(() => role.value === 'admin' || role.value === 'super_admin')

  /** 是否可執行某操作（角色等級表見 config/permissions.ts，與後端一致） */
  function can(action: Permission): boolean {
    return roleCan(role.value, action)
  }

  /** 某頁面是否可顯示（null = 無限制，全部顯示） */
  function pageVisible(key: string): boolean {
    if (!pagesEnabled.value) return true
    return pagesEnabled.value[key] !== false
  }

  // ── actions ────────────────────────────────────────────
  async function login(user: string, pwd: string, rememberMe = false) {
    const res = await http.post('/auth/login', {
      username: user, password: pwd, remember_me: rememberMe,
    })
    token.value = res.data.token
    localStorage.setItem('token', res.data.token)
    if (rememberMe && res.data.refresh_token) {
      refreshToken.value = res.data.refresh_token
      localStorage.setItem('refreshToken', res.data.refresh_token)
    }
    storeIds.value = res.data.store_ids ?? []
    await fetchMe()
    return res.data as { success: boolean; role: Role }
  }

  async function fetchMe() {
    try {
      const [meRes, storesRes, settingsRes] = await Promise.allSettled([
        http.get<MeResponse>('/auth/me'),
        http.get('/store/mine'),   // 任何角色可讀，只回自己可作業的店家（/store/ 限 admin，收銀員會 403）
        http.get('/settings/'),
      ])

      if (meRes.status === 'fulfilled') {
        const d = meRes.value.data
        username.value     = d.username
        role.value         = d.role
        storeIds.value     = d.store_ids ?? []
        templateId.value   = d.template_id
        pagesEnabled.value = d.pages_enabled
      }

      // 建立可存取店家清單
      if (storesRes.status === 'fulfilled') {
        // 後端 /store/mine 已只回本帳號可作業的店家
        storeList.value = (storesRes.value.data.data ?? []) as Store[]
      }

      // 作業店家：這台裝置上次選的店 → 系統預設店家 → 第一家
      const has = (id: string | null) => !!id && storeList.value.some(s => s._id === id)
      let deviceStoreId: string | null = null
      try { deviceStoreId = localStorage.getItem(DEVICE_STORE_KEY) } catch { /* 無痕模式等 */ }
      const posStoreId: string | null = settingsRes.status === 'fulfilled'
        ? (settingsRes.value.data.data?.pos_default_store_id ?? null) : null
      if (has(deviceStoreId))            activeStoreId.value = deviceStoreId
      else if (has(posStoreId))          activeStoreId.value = posStoreId
      else if (storeList.value.length)   activeStoreId.value = storeList.value[0]._id
    } finally {
      ready.value = true
    }
  }

  /**
   * 切換作業店家：只記在這台裝置（localStorage）。
   * [SEC] 原本管理員切換時會寫入全域的 pos_default_store_id，等於改掉所有人的預設店家；
   * 全域預設店家改由總部在「系統設定」設定。
   */
  async function setActiveStore(id: string) {
    activeStoreId.value = id
    try { localStorage.setItem(DEVICE_STORE_KEY, id) } catch { /* 無痕模式等 */ }
  }

  function logout() {
    token.value        = null
    refreshToken.value = null
    username.value     = null
    role.value         = null
    storeIds.value     = []
    storeList.value    = []
    activeStoreId.value = null
    pagesEnabled.value = null
    ready.value        = false
    localStorage.removeItem('token')
    localStorage.removeItem('refreshToken')
  }

  return {
    token, username, role, storeIds, templateId, pagesEnabled, ready,
    storeList, activeStoreId, activeStore, activeStoreName,
    isLoggedIn, isSuperAdmin, isAdmin,
    pageVisible, can, login, fetchMe, logout, setActiveStore,
  }
})
