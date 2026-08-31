<script setup lang="ts">
import { onMounted, ref } from 'vue'
import DecisionRail from './components/DecisionRail.vue'
import ResumeEditor from './components/ResumeEditor.vue'
import ResumePreview from './components/ResumePreview.vue'
import SettingsDrawer from './components/SettingsDrawer.vue'
import TaskProgress from './components/TaskProgress.vue'
import VersionDrawer from './components/VersionDrawer.vue'
import WorkspaceHeader from './components/WorkspaceHeader.vue'
import { useWorkspaceStore } from './stores/workspace'

const store = useWorkspaceStore()
const versionDrawer = ref(false)
const settingsDrawer = ref(false)

onMounted(() => void store.boot())

async function askVersionName(): Promise<void> {
  versionDrawer.value = true
}

async function exportResume(formats: Array<'docx' | 'pdf'>): Promise<void> {
  await store.exportCurrent(formats)
}

function dismissMessages(): void {
  store.clearMessages()
}
</script>

<template>
  <div class="app-shell">
    <WorkspaceHeader
      :jobs="store.jobs"
      :current-job="store.currentJob"
      :system-status="store.systemStatus"
      :save-state="store.saveState"
      :busy-action="store.busyAction"
      :artifacts="store.artifacts"
      :has-resume="Boolean(store.resume)"
      @select-job="store.selectJob"
      @new-job="store.startNewJob"
      @save-version="askVersionName"
      @export="exportResume"
      @versions="versionDrawer = true"
      @settings="settingsDrawer = true"
      @open-artifact="store.openArtifact"
    />

    <div class="workflow-strip">
      <el-steps :active="store.workflowStep" simple finish-status="success">
        <el-step title="素材与 JD" />
        <el-step title="岗位分析" />
        <el-step title="简历策略" />
        <el-step title="确认策略" />
        <el-step title="编辑与导出" />
      </el-steps>
    </div>

    <TaskProgress :task="store.activeTask" />
    <transition name="message-fade">
      <div v-if="store.errorMessage || store.noticeMessage" class="global-message" :class="store.errorMessage ? 'error' : 'notice'">
        <span>{{ store.errorMessage || store.noticeMessage }}</span>
        <el-button link @click="dismissMessages">关闭</el-button>
      </div>
    </transition>

    <div v-if="store.booting" class="workspace-loading">
      <el-skeleton :rows="8" animated />
    </div>
    <div v-else class="workbench-grid">
      <DecisionRail />
      <ResumeEditor />
      <ResumePreview
        :resume="store.resume"
        :basic-info="store.profile?.basic_info"
        :target-pages="store.strategy?.target_pages ?? store.settings.target_pages"
        :scale="store.settings.preview_scale"
      />
    </div>

    <VersionDrawer v-model="versionDrawer" />
    <SettingsDrawer v-model="settingsDrawer" />
  </div>
</template>
