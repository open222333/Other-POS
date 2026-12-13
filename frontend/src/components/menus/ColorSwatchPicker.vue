<!-- [P4][P6] 顏色選擇：常用色塊＋自訂色；空字串＝不設定 -->
<template>
  <div class="swatches" role="radiogroup" :aria-label="label">
    <button type="button" class="sw sw-none" :class="{ active: !modelValue }" role="radio"
            :aria-checked="!modelValue" title="不設定" aria-label="不設定" @click="emit('update:modelValue', '')">
      <i class="bi bi-slash-circle"></i>
    </button>
    <button v-for="c in PALETTE" :key="c" type="button" class="sw" role="radio"
            :class="{ active: modelValue === c }" :aria-checked="modelValue === c"
            :style="{ background: c }" :title="c" :aria-label="c" @click="emit('update:modelValue', c)">
      <i v-if="modelValue === c" class="bi bi-check-lg" :style="{ color: textColorOn(c) }"></i>
    </button>
    <label class="sw sw-custom" :class="{ active: isCustom }" :style="isCustom ? { background: modelValue } : {}"
           title="自訂顏色">
      <i class="bi bi-palette" :style="isCustom ? { color: textColorOn(modelValue) } : {}"></i>
      <input type="color" class="visually-hidden" :value="modelValue || '#ffffff'" aria-label="自訂顏色"
             @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)" />
    </label>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { PALETTE, textColorOn } from './colors'

const props = defineProps<{ modelValue: string; label?: string }>()
const emit  = defineEmits<{ (e: 'update:modelValue', v: string): void }>()
const isCustom = computed(() => !!props.modelValue && !PALETTE.includes(props.modelValue))
</script>

<style scoped>
.swatches { display: flex; flex-wrap: wrap; gap: 6px; }
.sw { width: 30px; height: 30px; border-radius: 8px; border: 2px solid transparent; cursor: pointer;
      display: inline-flex; align-items: center; justify-content: center; padding: 0;
      box-shadow: inset 0 0 0 1px rgba(0,0,0,.12); }
.sw.active { border-color: var(--bs-primary, #4f6ef7); }
.sw-none, .sw-custom { background: var(--bs-body-bg, #fff); color: var(--bs-secondary-color, #6b7280); }
</style>
