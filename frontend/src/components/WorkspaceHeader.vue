<script setup lang="ts">
import { computed } from 'vue'
import { Connection, DocumentAdd, Download, Plus, Setting, Timer } from '@element-plus/icons-vue'
import type { Artifact, Job, SystemStatus } from '../types/workspace'

const props = defineProps<{
  jobs: Job[]
  currentJob?: Job
  systemStatus: SystemStatus
  saveState: 'saving' | 'dirty' | 'saved'
  busyAction: string
  artifacts: Artifact[]
  hasResume: boolean
}>()

const emit = defineEmits<{
  selectJob: [job: Job]
  newJob: []
  saveVersion: []
  export: [formats: Array<'docx' | 'pdf'>]
  versions: []
  settings: []
  openArtifact: [artifact: Artifact]
}>()

const selectedJobId = computed({
  get: () => props.currentJob?.id ?? '',
  set: (id: string) => {
    const job = props.jobs.find((item) => item.id === id)
    if (job) emit('selectJob', job)
  },
})

const saveLabel = computed(() => ({ saving: '保存中', dirty: '有未保存修改', saved: '已保存' })[props.saveState])
const statusType = computed(() => props.systemStatus.available ? 'success' : 'danger')
</script>

<template>
  <header class="workspace-header">
    <div class="brand-block">
      <div class="brand-mark">RC</div>
      <div>
        <strong>AI 简历工作台</strong>
        <span>Resume Copilot</span>
      </div>
    </div>

    <div class="job-context">
      <span class="context-label">当前岗位</span>
      <el-select v-model="selectedJobId" class="job-select" placeholder="选择岗位" filterable>
        <el-option v-for="job in jobs" :key="job.id" :label="job.title || job.role" :value="job.id" />
      </el-select>
      <el-button :icon="Plus" :disabled="Boolean(busyAction)" data-testid="new-job-button" @click="emit('newJob')">新建岗位</el-button>
      <el-tag :type="statusType" effect="plain" round>
        <el-icon><Connection /></el-icon>
        {{ systemStatus.available ? `Codex ${systemStatus.version ?? '可用'}` : 'Codex 不可用' }}
      </el-tag>
      <span class="save-indicator" :class="saveState">
        <i></i>{{ saveLabel }}
      </span>
      <span v-if="busyAction" class="busy-label"><el-icon class="is-loading"><Timer /></el-icon>{{ busyAction }}</span>
    </div>

    <div class="header-actions">
      <el-button :icon="DocumentAdd" :disabled="!hasResume" @click="emit('saveVersion')">保存版本</el-button>
      <el-dropdown split-button type="primary" :disabled="!hasResume" @click="emit('export', ['docx'])" @command="emit('export', $event)">
        导出 DOCX
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item :command="['pdf']">导出 PDF</el-dropdown-item>
            <el-dropdown-item :command="['docx', 'pdf']" divided>同时导出 DOCX + PDF</el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
      <el-dropdown v-if="artifacts.length" @command="emit('openArtifact', $event)">
        <el-button :icon="Download" title="最近导出文件">最近文件</el-button>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item v-for="artifact in artifacts" :key="artifact.path" :command="artifact">
              打开 {{ artifact.kind.toUpperCase() }}
            </el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
      <el-button :icon="Timer" circle title="版本历史" :disabled="!hasResume" @click="emit('versions')" />
      <el-button :icon="Setting" circle title="设置" @click="emit('settings')" />
    </div>
  </header>
</template>
