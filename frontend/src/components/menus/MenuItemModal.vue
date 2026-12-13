<!-- [U10] 自 views/admin/MenusView.vue 拆出 -->
<script setup lang="ts">
// 品項新增／編輯彈窗。元件常駐（只切換 show），關閉不儲存時表單內容保留為草稿，儲存成功才清空
import { ref } from 'vue'
import http from '@/api'
import { useToastStore } from '@/stores/toast'
import { useFieldErrors } from '@/composables/useFieldErrors'
import type { MenuData, MenuItemData } from './types'
import ColorSwatchPicker from './ColorSwatchPicker.vue'

const props = defineProps<{
  menuId:     string
  menu:       MenuData | null   // 父層開啟前已重新載入，選項組為最新
}>()
const emit = defineEmits<{ (e: 'saved'): void }>()

const toast  = useToastStore()
const fe     = useFieldErrors()   // [U9]
const saving = ref(false)

// 品項表單
const emptyItem = () => ({
  _id: '', name: '', category: '', price: 0, description: '',
  sort_order: 0, status: 1, applied_group_ids: [] as string[], color: '',
})

const showItemModal = ref(false)
const itemForm = ref<{
  _id: string; name: string; category: string; price: number; description: string;
  sort_order: number; status: number;
  applied_group_ids: string[]; color: string;
}>(emptyItem())

function open(item?: MenuItemData) {
  fe.clear()
  if (item) {
    // 重新從已更新的 selectedMenuData 取得最新品項資料（若有的話）
    const fresh = props.menu?.items?.find(i => i._id === item._id)
    const src = fresh ?? item
    itemForm.value = {
      _id: src._id, name: src.name, category: src.category || '',
      price: src.price || 0, description: src.description || '',
      sort_order: src.sort_order || 0, status: src.status ?? 1,
      applied_group_ids: [...(src.applied_group_ids || [])],
      color: src.color || '',
    }
  } else if (itemForm.value._id) {
    itemForm.value = emptyItem()
  }
  showItemModal.value = true
}

async function saveItem() {
  const price = itemForm.value.price as unknown
  if (!fe.check({
    item_name:  [!itemForm.value.name.trim(), '請填寫品項名稱'],
    item_price: [price === '' || price === null || Number(price) < 0, '請填寫售價（不可為負數）'],
  })) return
  if (!props.menuId) { toast.show('請先選擇菜單', 'danger'); return }
  saving.value = true
  const isNew = !itemForm.value._id
  try {
    const payload = { ...itemForm.value }
    if (itemForm.value._id) {
      await http.put(`/menu/${props.menuId}/item/${itemForm.value._id}`, payload)
    } else {
      await http.post(`/menu/${props.menuId}/item`, payload)
    }
    toast.show('儲存成功', 'success')
    showItemModal.value = false
    if (isNew) itemForm.value = emptyItem()
    emit('saved')
  } catch (e: any) {
    toast.show(e?.response?.data?.message || '儲存失敗', 'danger')
  } finally {
    saving.value = false
  }
}

defineExpose({ open })
</script>

<template>
  <Teleport to="body">
    <!-- 品項 Modal -->
    <div v-if="showItemModal" class="modal fade show d-block bg-dim-50" @click.self="showItemModal = false">
      <div class="modal-dialog modal-lg">
        <div class="modal-content">
          <div class="modal-header">
            <h5 class="modal-title">{{ itemForm._id ? '編輯品項' : '新增品項' }}</h5>
            <button type="button" class="btn-close" @click="showItemModal = false"></button>
          </div>
          <div class="modal-body">
            <div class="row g-3">
              <div class="col-md-8">
                <label class="form-label fw-semibold">品項名稱 <span class="text-danger">*</span></label>
                <input v-model="itemForm.name" type="text" class="form-control" placeholder="例：招牌炒飯"
                     data-field="item_name" :class="{ 'is-invalid': fe.errors.item_name }"
                     @input="fe.clear('item_name')" />
              <div class="invalid-feedback">{{ fe.errors.item_name }}</div>
              </div>
              <div class="col-md-4">
                <label class="form-label fw-semibold">售價 <span class="text-danger">*</span></label>
                <div class="input-group has-validation">
                  <span class="input-group-text">$</span>
                  <input v-model.number="itemForm.price" type="number" class="form-control" min="0" step="1"
                         inputmode="decimal"
                         data-field="item_price" :class="{ 'is-invalid': fe.errors.item_price }"
                         @input="fe.clear('item_price')" />
                  <div class="invalid-feedback">{{ fe.errors.item_price }}</div>
                </div>
              </div>
              <div class="col-md-6">
                <label class="form-label fw-semibold">分類</label>
                <input v-model="itemForm.category" type="text" class="form-control"
                       :list="`cat-list-${menuId}`" placeholder="選擇或輸入分類" />
                <datalist :id="`cat-list-${menuId}`">
                  <option v-for="c in menu?.categories" :key="c._id" :value="c.name" />
                </datalist>
              </div>
              <div class="col-md-3">
                <label class="form-label fw-semibold">排序</label>
                <input v-model.number="itemForm.sort_order" type="number" class="form-control" min="0" />
              </div>
              <div class="col-md-3">
                <label class="form-label fw-semibold">狀態</label>
                <select v-model.number="itemForm.status" class="form-select">
                  <option :value="1">啟用</option>
                  <option :value="0">停用</option>
                </select>
              </div>
              <div class="col-12">
                <label class="form-label fw-semibold">POS 格子顏色</label>
                <ColorSwatchPicker v-model="itemForm.color" label="POS 格子顏色" />
              </div>
              <div class="col-12">
                <label class="form-label fw-semibold">描述</label>
                <input v-model="itemForm.description" type="text" class="form-control" placeholder="選填" />
              </div>
              <!-- 套用客製化選項組 -->
              <div class="col-12" v-if="menu?.option_groups?.length">
                <label class="form-label fw-semibold"><i class="bi bi-sliders2 me-1"></i>客製化選項組</label>
                <div class="d-flex flex-wrap gap-3">
                  <div v-for="og in menu?.option_groups" :key="og._id" class="form-check">
                    <input type="checkbox" :id="`og-cb-${og._id}`" class="form-check-input"
                           :value="og._id" v-model="itemForm.applied_group_ids" />
                    <label :for="`og-cb-${og._id}`" class="form-check-label">
                      {{ og.name }}
                      <span class="text-muted small">（{{ og.choices?.length || 0 }} 選項）</span>
                    </label>
                  </div>
                </div>
                <div class="form-text">勾選後，POS 點此品項時會彈出選項讓顧客選擇。</div>
              </div>
              <div class="col-12" v-else-if="menuId">
                <div class="text-muted small fst-italic">
                  <i class="bi bi-info-circle me-1"></i>此菜單尚無客製化選項組，可至「客製化」tab 新增。
                </div>
              </div>
            </div>
          </div>
          <div class="modal-footer">
            <button class="btn btn-secondary" @click="showItemModal = false">取消</button>
            <button class="btn btn-primary" :disabled="saving" @click="saveItem">
              <span v-if="saving" class="spinner-border spinner-border-sm me-1"></span>儲存
            </button>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>

