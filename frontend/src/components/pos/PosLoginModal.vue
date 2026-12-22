<!-- [P14] POS 內登入：不跳離 POS 頁面，登入後直接可操作 -->
<template>
  <Teleport to="body">
    <div class="modal-backdrop-custom" @click.self="emit('close')">
      <div class="modal-box-login">
        <div class="modal-header">
          <h5 class="modal-title"><i class="bi bi-person-lock me-1"></i>登入收銀</h5>
          <button class="btn-close" @click="emit('close')" aria-label="關閉"></button>
        </div>
        <form class="modal-body p-3" @submit.prevent="submit">
          <div v-if="hint" class="alert alert-info py-2 small mb-3">{{ hint }}</div>
          <div class="mb-3">
            <label class="form-label" for="pos-login-user">帳號</label>
            <input id="pos-login-user" ref="userInput" v-model="form.username" type="text"
                   class="form-control form-control-lg" autocomplete="username" required />
          </div>
          <div class="mb-3">
            <label class="form-label" for="pos-login-pwd">密碼</label>
            <input id="pos-login-pwd" ref="pwdInput" v-model="form.password" type="password"
                   class="form-control form-control-lg" autocomplete="current-password" required />
          </div>
          <div class="mb-3 form-check">
            <input id="pos-login-remember" v-model="form.rememberUser" type="checkbox" class="form-check-input" />
            <label class="form-check-label small text-muted" for="pos-login-remember">記住帳號（這台裝置）</label>
          </div>
          <div v-if="errMsg" class="alert alert-danger py-2 small mb-3">{{ errMsg }}</div>
          <button type="submit" class="btn btn-primary btn-lg w-100 fw-bold" :disabled="loading">
            <span v-if="loading" class="spinner-border spinner-border-sm me-2"></span>
            {{ loading ? '登入中…' : '登入' }}
          </button>
        </form>
      </div>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { useAuthStore } from '@/stores/auth'

defineProps<{ hint?: string }>()
const emit = defineEmits<{
  (e: 'close'): void
  (e: 'success'): void
}>()

const auth      = useAuthStore()
// POS 在共用平板上：只記住帳號，不發 30 天 refresh token（避免下一位員工沿用前一位的登入）
const REMEMBER_KEY = 'pos_last_username'
let saved = ''
try { saved = localStorage.getItem(REMEMBER_KEY) || '' } catch { /* 無痕模式等 */ }
const form      = reactive({ username: saved, password: '', rememberUser: !!saved })
const loading   = ref(false)
const errMsg    = ref('')
const userInput = ref<HTMLInputElement | null>(null)

async function submit() {
  errMsg.value  = ''
  loading.value = true
  try {
    await auth.login(form.username, form.password, false)
    try {
      if (form.rememberUser) localStorage.setItem(REMEMBER_KEY, form.username)
      else localStorage.removeItem(REMEMBER_KEY)
    } catch { /* ignore */ }
    emit('success')
  } catch (e: any) {
    errMsg.value = e?.response?.data?.message ?? '登入失敗，請確認帳號密碼'
  } finally {
    loading.value = false
  }
}

const pwdInput = ref<HTMLInputElement | null>(null)
onMounted(() => (form.username ? pwdInput.value : userInput.value)?.focus())
</script>

<style scoped>
.modal-backdrop-custom { position: fixed; inset: 0; background: rgba(0,0,0,.5); z-index: 1060; display: flex; align-items: center; justify-content: center; overflow-y: auto; padding: 16px; }
.modal-box-login { background: var(--bs-body-bg, #fff); border-radius: 14px; width: 380px; max-width: 95vw; box-shadow: 0 10px 40px rgba(0,0,0,.25); }
.modal-box-login .modal-header { display: flex; align-items: center; justify-content: space-between; padding: 14px 16px; border-bottom: 1px solid var(--bs-border-color, #e5e7eb); }
</style>
