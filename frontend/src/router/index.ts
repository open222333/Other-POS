import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const APP = 'POS'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    // [P15] 員工打開網站或打錯網址都進 POS；後台用專屬登入網址，POS 不放後台入口
    { path: '/', redirect: '/pos' },
    { path: '/admin/login', component: () => import('@/views/LoginView.vue'), meta: { title: '後台登入' } },
    { path: '/login', redirect: to => ({ path: '/admin/login', query: to.query }) },   // 舊書籤相容

    // ── Admin （需要登入）────────────────────────────────
    {
      path: '/admin',
      component: () => import('@/layouts/AdminLayout.vue'),
      meta: { requiresAuth: true },
      children: [
        { path: '',          redirect: '/admin/dashboard' },
        { path: 'dashboard',         component: () => import('@/views/admin/DashboardView.vue'),       meta: { title: '總覽' } },
        { path: 'cust-orders',       component: () => import('@/views/admin/CustOrdersView.vue'),     meta: { title: '顧客訂單' } },
        { path: 'pos-sales',         component: () => import('@/views/admin/PosSalesView.vue'),       meta: { title: 'POS 銷售紀錄' } },
        { path: 'pos-report',        component: () => import('@/views/admin/PosReportView.vue'),      meta: { title: 'POS 報表' } },
        { path: 'menus',             component: () => import('@/views/admin/MenusView.vue'),          meta: { title: '菜單管理' } },
        { path: 'delivery-orders',   component: () => import('@/views/admin/DeliveryOrdersView.vue'),  meta: { title: '外送訂單' } },
        { path: 'delivery-settings', component: () => import('@/views/admin/DeliverySettingsView.vue'), meta: { title: '外送設定' } },
        { path: 'stores',            component: () => import('@/views/admin/StoresView.vue'),         meta: { title: '分店管理' } },
        { path: 'users',             component: () => import('@/views/admin/UsersView.vue'),          meta: { title: '使用者管理' } },
        { path: 'logs',              component: () => import('@/views/admin/LogsView.vue'),           meta: { title: '操作紀錄' } },
        { path: 'settings',          component: () => import('@/views/admin/SettingsView.vue'),       meta: { title: '系統設定' } },
        // { path: 'qr-codes',          component: () => import('@/views/admin/QrCodesView.vue'),        meta: { title: 'QR 碼管理' } },
        { path: 'invoices',          component: () => import('@/views/admin/InvoicesView.vue'),       meta: { title: '發票管理' } },
        { path: 'invoice-settings',  component: () => import('@/views/admin/InvoiceSettingsView.vue'), meta: { title: '發票設定' } },
      ],
    },

    // ── 獨立頁面 ────────────────────────────────────────
    // [P14] POS 不需登入即可開啟：未登入只能看菜單，登入在 POS 內完成
    { path: '/pos',      component: () => import('@/views/PosView.vue'),      meta: { title: 'POS 收銀台' } },
    { path: '/kitchen',  component: () => import('@/views/KitchenView.vue'),  meta: { title: '備餐顯示' } },
    { path: '/order',    component: () => import('@/views/OrderView.vue'),    meta: { title: '顧客點餐' } },

    // ── 404 ─────────────────────────────────────────────
    { path: '/:pathMatch(.*)*', redirect: '/pos' },
  ],
})

// ── Bootstrap modal 殘留清理 ──────────────────────────────
// Bootstrap JS 開 modal 時會在 <body> 插入 .modal-backdrop 並加 modal-open class。
// Vue Router 導航只銷毀 Vue 元件，Bootstrap 的副作用不會自動清除，導致頁面卡住。
router.afterEach((to) => {
  document.querySelectorAll('.modal-backdrop').forEach(el => el.remove())
  document.body.classList.remove('modal-open')
  document.body.style.removeProperty('overflow')
  document.body.style.removeProperty('padding-right')

  const pageTitle = to.matched.map(r => r.meta?.title).filter(Boolean).slice(-1)[0] as string | undefined   // 不用 .at()：舊版 iOS Safari 不支援
  document.title = pageTitle ? `${pageTitle} — ${APP}` : APP
})

// ── Navigation Guard ──────────────────────────────────────
router.beforeEach(async to => {
  if (!to.meta.requiresAuth) return true

  const auth = useAuthStore()

  const toLogin = { path: '/admin/login', query: { redirect: to.fullPath } }

  // 還沒有 token → 去後台登入（requiresAuth 只用在 /admin）
  if (!auth.token) return toLogin

  // 有 token 但還沒拿到 /me 資料 → 先 fetchMe
  if (!auth.ready) {
    try {
      await auth.fetchMe()
    } catch {
      auth.logout()
      return toLogin
    }
  }

  // [P15] 收銀員帳號不進後台，導回 POS
  if (auth.role === 'cashier' && to.path.startsWith('/admin')) return '/pos'

  return true
})

export default router
