<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import { MagicStick, Refresh } from '@element-plus/icons-vue'
import { useWorkspaceStore } from '../stores/workspace'

const store = useWorkspaceStore()
const form = reactive({ company: '', role: '', jd_text: '' })

watch(
  () => store.currentJob?.id,
  () => {
    form.company = store.currentJob?.company ?? ''
    form.role = store.currentJob?.role ?? ''
    form.jd_text = store.currentJob?.jd_text ?? ''
  },
  { immediate: true },
)

const hasSelectedMaterial = computed(() => Boolean(store.profile?.materials.some((material) => material.selected)))
const canAnalyze = computed(() => form.jd_text.trim().length > 0 && hasSelectedMaterial.value && !store.busyAction)

function analyze(): void {
  void store.analyzeCurrentJob({ ...form })
}
</script>

<template>
  <section class="rail-panel">
    <div class="compact-form two-columns">
      <el-form-item label="公司">
        <el-input v-model="form.company" placeholder="可选" />
      </el-form-item>
      <el-form-item label="岗位名称">
        <el-input v-model="form.role" placeholder="例如 Python 后端" />
      </el-form-item>
    </div>
    <el-form-item label="岗位 JD" required>
      <el-input v-model="form.jd_text" type="textarea" :rows="10" resize="vertical" placeholder="粘贴完整岗位描述；分析完成前不会生成简历。" />
    </el-form-item>
    <el-alert v-if="!hasSelectedMaterial" class="prerequisite-alert" type="info" :closable="false" title="请先在“个人素材”中导入或新增至少一条参与本次简历的素材。" />
    <el-button type="primary" class="full-button" :icon="store.analysis ? Refresh : MagicStick" :loading="store.busyAction === '正在分析岗位'" :disabled="!canAnalyze" @click="analyze">
      {{ store.analysis ? '重新分析 JD' : '分析 JD' }}
    </el-button>

    <div v-if="store.analysis" class="analysis-content">
      <div class="rail-section-title"><strong>岗位画像</strong><span>{{ store.analysis.target_role || form.role }}</span></div>
      <div class="analysis-group">
        <h4>核心要求</h4>
        <ul><li v-for="item in store.analysis.core_requirements" :key="item">{{ item }}</li></ul>
      </div>
      <div v-if="store.analysis.preferred_requirements.length" class="analysis-group muted-group">
        <h4>加分项</h4>
        <ul><li v-for="item in store.analysis.preferred_requirements" :key="item">{{ item }}</li></ul>
      </div>
      <div class="tag-cloud">
        <el-tag v-for="keyword in store.analysis.keywords" :key="keyword" effect="plain">{{ keyword }}</el-tag>
      </div>
      <div v-if="store.analysis.competencies.length" class="competency-list">
        <div v-for="item in store.analysis.competencies" :key="item.name" class="competency-row">
          <span>{{ item.name }}</span>
          <el-progress :percentage="item.weight" :status="item.matched ? 'success' : undefined" :stroke-width="6" />
        </div>
      </div>
      <el-alert v-if="store.analysis.gaps.length" title="需要保守处理的差距" type="warning" :closable="false">
        <ul><li v-for="gap in store.analysis.gaps" :key="gap">{{ gap }}</li></ul>
      </el-alert>
    </div>
    <el-empty v-else :image-size="70" description="粘贴 JD 后先查看岗位分析" />
  </section>
</template>
