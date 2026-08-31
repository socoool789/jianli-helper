<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Clock, RefreshLeft } from '@element-plus/icons-vue'
import { ElMessageBox } from 'element-plus'
import { useWorkspaceStore } from '../stores/workspace'
import type { ResumeVersion } from '../types/workspace'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()
const store = useWorkspaceStore()
const name = ref('')
const note = ref('')
const visible = computed({ get: () => props.modelValue, set: (value) => emit('update:modelValue', value) })

watch(visible, (open) => { if (open) void store.loadVersions() })

async function save(): Promise<void> {
  const fallback = `${store.currentJobLabel} - v${store.versions.length + 1}`
  await store.saveVersion(name.value.trim() || fallback, note.value.trim() || undefined)
  name.value = ''
  note.value = ''
}

async function restore(version: ResumeVersion): Promise<void> {
  await ElMessageBox.confirm(`恢复“${version.name}”后，当前内容会成为一个新的修订，历史不会删除。`, '恢复版本', {
    confirmButtonText: '恢复', cancelButtonText: '取消', type: 'warning',
  }).then(() => store.restoreVersion(version)).catch(() => undefined)
}
</script>

<template>
  <el-drawer v-model="visible" title="简历版本" size="420px">
    <div class="drawer-section version-create">
      <span class="section-kicker">SAVE SNAPSHOT</span>
      <el-form-item label="版本名称"><el-input v-model="name" :placeholder="`${store.currentJobLabel} - v${store.versions.length + 1}`" /></el-form-item>
      <el-form-item label="备注"><el-input v-model="note" type="textarea" :rows="2" placeholder="记录本次修改重点（可选）" /></el-form-item>
      <el-button type="primary" class="full-button" :disabled="!store.resume" @click="save">保存当前版本</el-button>
    </div>
    <el-divider />
    <div v-if="store.versions.length" class="version-list">
      <article v-for="version in store.versions" :key="version.id" class="version-card">
        <el-icon><Clock /></el-icon>
        <div><strong>{{ version.name }}</strong><span>{{ version.created_at }}</span><p v-if="version.note">{{ version.note }}</p></div>
        <el-tag v-if="version.id === store.resume?.current_version_id" type="success" size="small">当前</el-tag>
        <el-button v-else text :icon="RefreshLeft" @click="restore(version)">恢复</el-button>
      </article>
    </div>
    <el-empty v-else :image-size="70" description="还没有保存过版本" />
  </el-drawer>
</template>
