<script setup lang="ts">
// [U10] 2026-11 拆分：折扣快捷、付款方式、操作紀錄、外觀配色移至 components/settings/，
//        本頁只保留 POS 預設值，並統一載入一次 /settings/ 分給各區塊
// [POS] 自 Python-ERP_WMS 分出：移除「倉庫設定」區塊
import { ref, onMounted } from 'vue'
import http from '@/api'
import { useToastStore } from '@/stores/toast'
import { useAuthStore } from '@/stores/auth'
import DiscountPresetsSettings, { type DiscountPreset } from '@/components/settings/DiscountPresetsSettings.vue'
import PayMethodsSettings from '@/components/settings/PayMethodsSettings.vue'
import LogRetentionSettings from '@/components/settings/LogRetentionSettings.vue'
import AppearanceSettings from '@/components/settings/AppearanceSettings.vue'

const toast = useToastStore()
const authStore = useAuthStore()

// ── Types ────────────────────────────────────────────────
interface Store    { _id: string; name: string }
interface Menu { _id: string; name: string }

// ── State ────────────────────────────────────────────────
const loading    = ref(false)
const savingPos  = ref(false)

const stores             = ref<Store[]>([])
const menus              = ref<Menu[]>([])
const posDefaultMenuId   = ref('')
const posDefaultStoreId  = ref('')

/** /settings/ 原始內容，分給子元件（外觀、折扣、紀錄保留）初始化 */
const settings           = ref<Record<string, any> | null>(null)
const discountPresets    = ref<DiscountPreset[]>([])
const logRetentionDays   = ref(0)
const posIdleLock        = ref<number>(10)   // POS 閒置自動登出（分鐘，0＝關閉）
const logLastCleanup     = ref<string | null>(null)

// ── Load ─────────────────────────────────────────────────
async function load() {
  loading.value = true
  try {
    const [settR, menR, stR] = await Promise.all([
      http.get('/settings/'),
      http.get('/menu/?status=1'),
      http.get('/store/').catch(() => ({ data: { data: [] } })),
    ])

    stores.value             = stR.data?.data || []
    menus.value              = menR.data?.data || []
    const s                  = settR.data?.data || {}
    settings.value           = s
    posDefaultMenuId.value   = s.pos_default_menu_id   || ''
    posDefaultStoreId.value  = s.pos_default_store_id  || ''
    logRetentionDays.value   = Number(s.log_retention_days ?? 0)
    posIdleLock.value        = Number(s.pos_idle_lock_minutes ?? 10)
    logLastCleanup.value     = s.log_last_cleanup_at   || null
    discountPresets.value    = s.pos_discount_presets  || []
  } catch {
    toast.show('載入設定失敗', 'danger')
  } finally {
    loading.value = false
  }
}

// ── Save POS 預設值 ───────────────────────────────────────
async function savePosSettings() {
  savingPos.value = true
  try {
    await http.put('/settings/', {
      pos_default_menu_id:  posDefaultMenuId.value  || null,
      pos_default_store_id: posDefaultStoreId.value || null,
      pos_idle_lock_minutes: Number(posIdleLock.value) || 0,
    })
    // 同步更新 auth store 的作業店家
    if (posDefaultStoreId.value) {
      authStore.activeStoreId = posDefaultStoreId.value
    }
    toast.show('POS 設定已儲存')
  } catch (e: any) {
    toast.show(e?.response?.data?.message || '儲存失敗', 'danger')
  } finally {
    savingPos.value = false
  }
}

onMounted(load)
</script>

<template>
  <!-- [U17] g-4 的負邊距（12px）大於手機的內容內距（10px），整頁會多出 2px 可左右捲動；
       大螢幕上表單列拉滿 1900px 寬難以對照，限制最大寬度 -->
  <div class="row g-3 g-lg-4 settings-page">

    <!-- ── POS 預設菜單 ──────────────────────────────── -->
    <div class="col-12 col-xl-6">
      <div class="table-card">
        <div class="table-header">
          <h6><i class="bi bi-menu-button-wide me-1 text-primary"></i>POS 收銀台設定</h6>
        </div>
        <div class="p-4">
          <div class="mb-4">
            <label class="form-label fw-semibold">預設菜單</label>
            <select v-model="posDefaultMenuId" class="form-select">
              <option value="">— 不指定（使用店家的第一份菜單）—</option>
              <option v-for="m in menus" :key="m._id" :value="m._id">{{ m.name }}</option>
            </select>
            <div class="form-text mt-2">
              <span class="badge bg-primary me-1">POS 收銀台</span>
              登入後自動帶入此菜單（需屬於該店家或為共用菜單）；未指定時使用店家的第一份菜單。
            </div>
          </div>
          <div class="mb-4">
            <label class="form-label fw-semibold" for="pos-idle-lock">閒置自動登出（分鐘）</label>
            <input id="pos-idle-lock" v-model.number="posIdleLock" type="number" min="0" max="240" class="form-control wpx-120" />
            <div class="form-text mt-2">
              POS 超過這段時間沒有操作就自動登出（購物車保留），下一位員工需重新登入；0＝不自動登出。
            </div>
          </div>
          <div class="mb-4">
            <label class="form-label fw-semibold">預設綁定店家</label>
            <select v-model="posDefaultStoreId" class="form-select">
              <option value="">— 不指定（依登入帳號的所屬店家）—</option>
              <option v-for="s in stores" :key="s._id" :value="s._id">{{ s.name }}</option>
            </select>
            <div class="form-text mt-2">
              <span class="badge bg-primary me-1">POS 收銀台</span>
              銷售紀錄自動歸屬至此店家。若登入帳號已有所屬店家，以帳號設定為優先。
            </div>
          </div>
          <button class="btn btn-primary" :disabled="savingPos" @click="savePosSettings">
            <span v-if="savingPos" class="spinner-border spinner-border-sm me-1"></span>
            <i v-else class="bi bi-save me-1"></i>儲存設定
          </button>
        </div>
      </div>
    </div>

    <!-- 設定用途說明已移至使用說明文件 -->
    <div class="col-12 col-xl-6 d-flex align-items-start">
      <a href="/docs/#settings" target="_blank"
         class="d-inline-flex align-items-center gap-2 text-primary text-decoration-none small mt-1">
        <i class="bi bi-book"></i>
        各設定項目的詳細說明請參閱使用說明文件 →
      </a>
    </div>

    <DiscountPresetsSettings :initial="discountPresets" />
    <PayMethodsSettings />
    <LogRetentionSettings :initial-days="logRetentionDays" :initial-last-cleanup="logLastCleanup" />
    <AppearanceSettings :settings="settings" />

  </div>
</template>

<style scoped>
.settings-page { max-width: 1440px; }
</style>
