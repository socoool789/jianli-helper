<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import { useWorkspaceStore } from '../stores/workspace'
import {
  DEFAULT_OUTPUT_DIR,
  DEFAULT_PREVIEW_SCALE,
  DEFAULT_TARGET_PAGES,
  MAX_PREVIEW_SCALE,
  MIN_PREVIEW_SCALE,
} from '../types/workspace'
import type { WorkspaceSettings } from '../types/workspace'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()
const store = useWorkspaceStore()
const visible = computed({ get: () => props.modelValue, set: (value) => emit('update:modelValue', value) })
const form = reactive<WorkspaceSettings>({
  output_dir: DEFAULT_OUTPUT_DIR,
  target_pages: DEFAULT_TARGET_PAGES,
  preview_scale: DEFAULT_PREVIEW_SCALE,
})

watch(() => store.settings, (value) => Object.assign(form, value), { immediate: true, deep: true })

async function save(): Promise<void> {
  await store.saveSettings({ ...form })
  if (!store.errorMessage) visible.value = false
}
</script>

<template>
  <el-drawer v-model="visible" title="工作台设置" size="380px">
    <div class="drawer-section">
      <el-form-item label="导出目录"><el-input v-model="form.output_dir" placeholder="本地可写目录" /></el-form-item>
      <el-form-item label="默认目标页数"><el-input-number v-model="form.target_pages" :min="1" :max="3" /></el-form-item>
      <el-form-item label="预览缩放">
        <el-slider v-model="form.preview_scale" :min="MIN_PREVIEW_SCALE" :max="MAX_PREVIEW_SCALE" :step="0.01" show-input :show-input-controls="false" />
      </el-form-item>
      <el-alert type="info" :closable="false" title="预览缩放只影响工作台，不改变 DOCX/PDF 的字号和版式。" />
      <el-button type="primary" class="full-button settings-save" :disabled="!form.output_dir.trim()" @click="save">保存设置</el-button>
    </div>
  </el-drawer>
</template>
