<!-- [REFACTOR] 自 PosView.vue 拆出；[POS] 倉庫選單與掃條碼移除，改為依店家帶入菜單 -->
<template>
  <div id="topbar">
    <div class="tb-logo"><i class="bi bi-cash-register"></i>POS 收銀</div>
    <div class="tb-sep"></div>
    <!-- [POS] 依登入帳號的店家自動帶入菜單（門市需求 P1、P2）：
         只綁一家店的帳號看不到店家選單；該店只有一份菜單時也不顯示菜單選單 -->
    <select v-if="stores.length > 1" v-model="storeModel" class="form-select tb-select-store" aria-label="作業店家">
      <option v-for="s in stores" :key="s._id" :value="s._id">{{ s.name }}</option>
    </select>
    <span v-else-if="stores.length === 1" class="tb-store-name" :title="stores[0].name">
      <i class="bi bi-shop me-1"></i>{{ stores[0].name }}
    </span>
    <select v-if="menus.length > 1" v-model="menuModel" class="form-select tb-select-menu" aria-label="菜單">
      <option v-for="m in menus" :key="m._id" :value="m._id">{{ m.name }}</option>
    </select>
    <div class="tb-spacer"></div>
    <span id="topbar-clock">{{ clock }}</span>
    <template v-if="loggedIn">
      <div class="tb-sep tb-sep-user"></div>
      <span id="topbar-user">👤 {{ auth.username }}</span>
      <button class="tb-btn tb-btn-history" @click="emit('show-history')" aria-label="銷售記錄" title="銷售記錄">
        <i class="bi bi-clock-history"></i><span class="tb-btn-text">銷售記錄</span>
      </button>
      <button class="tb-btn" :class="{ 'tb-btn-warn': shiftOpen === false }" @click="emit('shift')"
              :aria-label="shiftOpen ? '交班' : '開班'" :title="shiftOpen ? '交班（點鈔）' : '尚未開班：輸入零用金開班'">
        <i class="bi bi-cash-stack"></i><span class="tb-btn-text">{{ shiftOpen ? '交班' : '開班' }}</span>
      </button>
      <button class="tb-btn" @click="emit('switch-user')" aria-label="換人" title="換人登入（購物車保留）">
        <i class="bi bi-people"></i><span class="tb-btn-text">換人</span>
      </button>
      <button class="tb-btn danger" @click="emit('logout')" aria-label="登出" title="登出">
        <i class="bi bi-box-arrow-right"></i><span class="tb-btn-text">登出</span>
      </button>
    </template>
    <!-- [P14] 未登入：可看菜單，登入後才能操作 -->
    <button v-else class="tb-btn tb-btn-login" @click="emit('login')" aria-label="登入" title="登入">
      <i class="bi bi-box-arrow-in-right"></i><span class="tb-btn-text">登入</span>
    </button>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useAuthStore } from '@/stores/auth'

const props = defineProps<{
  store:  string
  menu:   string
  stores: { _id: string; name: string }[]
  menus:  any[]   // 已依目前店家過濾
  loggedIn: boolean
  shiftOpen?: boolean | null   // null＝未知
}>()

const emit = defineEmits<{
  (e: 'update:store', v: string): void
  (e: 'update:menu', v: string): void
  (e: 'show-history'): void
  (e: 'login'): void
  (e: 'logout'): void   // [P14] 登出後留在 POS（回到可看不可操作）
  (e: 'switch-user'): void   // 換人：登出但保留購物車，直接開登入視窗
  (e: 'shift'): void         // 開班／交班
}>()

const auth   = useAuthStore()

const storeModel = computed({
  get: () => props.store,
  set: v => emit('update:store', v),
})
const menuModel = computed({
  get: () => props.menu,
  set: v => emit('update:menu', v),
})

const clock = ref('')
let clockTimer: ReturnType<typeof setInterval>

function tickClock() {
  clock.value = new Date().toLocaleTimeString('zh-TW', {
    hour: '2-digit', minute: '2-digit', second: '2-digit',
  })
}

onMounted(() => {
  tickClock()
  clockTimer = setInterval(tickClock, 1000)
})
onUnmounted(() => clearInterval(clockTimer))
</script>

<style scoped>
/* Topbar */
#topbar {
  height: var(--topbar-h);
  background: #1e2235;
  display: flex; align-items: center; gap: 12px;
  padding: 0 16px; flex-shrink: 0; color: #fff;
}
.tb-logo { font-weight: 700; font-size: 1rem; letter-spacing: .5px;
           white-space: nowrap; display: flex; align-items: center; gap: 6px; }
.tb-logo i { color: #7c9cff; font-size: 1.2rem; }
#topbar .form-select { background: #2c3148; border-color: #3d4566; color: #e2e8f0; font-size: .82rem; }
.tb-store-name { font-size: .9rem; font-weight: 600; color: #e2e8f0; white-space: nowrap;
                 overflow: hidden; text-overflow: ellipsis; max-width: 240px; }
#topbar-clock, #topbar-user { font-size: .82rem; color: #94a3b8; white-space: nowrap; }
.tb-btn { background: #2c3148; border: 1px solid #3d4566; color: #cbd5e1;
          border-radius: 7px; padding: 5px 10px; font-size: .78rem; cursor: pointer;
          display: flex; align-items: center; gap: 5px; white-space: nowrap; transition: background .15s; }
.tb-btn:hover { background: #3a4060; }
.tb-btn.danger { border-color: #7f1d1d; color: #fca5a5; }
.tb-btn.tb-btn-warn { border-color: #b45309; color: #fcd34d; }
.tb-btn.danger:hover { background: #7f1d1d; }
.tb-btn.tb-btn-login { background: #4f6ef7; border-color: #4f6ef7; color: #fff; font-size: 1rem; font-weight: 700; padding: 6px 18px; }
.tb-btn.tb-btn-login:hover { background: #3a56d4; }
/* [U13] 原本 1.56rem＋10px 內距，按鈕高於頂列（52px）而溢出；維持醒目但收在頂列內 */
.tb-btn.tb-btn-history {
  padding: 6px 16px;
  font-size: 1rem;
  font-weight: 600;
  border-radius: 10px;
  gap: 8px;
  max-height: calc(var(--topbar-h, 52px) - 10px);
}
.tb-sep { width: 1px; height: 24px; background: #3d4566; flex-shrink: 0; }
.tb-spacer { flex: 1; }
.tb-select-store { width: 180px; }
.tb-select-menu { width: 160px; }

/* [U13] 手機橫向／小平板（實測 844px 寬時右側的銷售記錄、登出按鈕被擠出畫面）：
   隱藏時鐘與使用者、縮窄選單，按鈕只留圖示 */
@media (max-width: 1023.98px) {
  #topbar { gap: 8px; padding: 0 10px; }
  #topbar-clock, #topbar-user, .tb-sep-user { display: none; }
  .tb-select-store, .tb-select-menu { width: 140px; flex-shrink: 1; min-width: 90px; }
  .tb-store-name { max-width: 160px; }
}
@media (max-width: 899.98px) {
  .tb-logo { font-size: .9rem; }
  .tb-btn .tb-btn-text { display: none; }
  .tb-btn, .tb-btn.tb-btn-history { padding: 6px 10px; font-size: 1.05rem; }
}
</style>
