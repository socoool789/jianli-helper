<script setup lang="ts">
import { computed } from 'vue'
import { Check, MagicStick, Top, Bottom } from '@element-plus/icons-vue'
import { useWorkspaceStore } from '../stores/workspace'
import { moveItem } from '../utils/resume'

const store = useWorkspaceStore()

const focusText = computed({
  get: () => store.strategy?.focus ?? '',
  set: (value: string) => {
    if (!store.strategy || store.strategy.focus === value) return
    store.strategy.focus = value
    store.markStrategyDirty()
  },
})
const skillText = computed({
  get: () => store.strategy?.skill_priorities.join('、') ?? '',
  set: (value: string) => {
    if (!store.strategy) return
    store.strategy.skill_priorities = split(value)
    store.markStrategyDirty()
  },
})
const workFocusText = computed({
  get: () => store.strategy?.work_focus.join('\n') ?? '',
  set: (value: string) => {
    if (!store.strategy) return
    store.strategy.work_focus = lines(value)
    store.markStrategyDirty()
  },
})
const deemphasizeText = computed({
  get: () => store.strategy?.content_to_deemphasize.join('\n') ?? '',
  set: (value: string) => {
    if (!store.strategy) return
    store.strategy.content_to_deemphasize = lines(value)
    store.markStrategyDirty()
  },
})
const sectionOrderText = computed({
  get: () => store.strategy?.section_order.join(' → ') ?? '',
  set: (value: string) => {
    if (!store.strategy) return
    store.strategy.section_order = value.split(/→|,|，/).map((item) => item.trim()).filter(Boolean)
    store.markStrategyDirty()
  },
})
const targetPages = computed({
  get: () => store.strategy?.target_pages ?? 1,
  set: (value: number | undefined) => {
    if (!store.strategy || value === undefined || store.strategy.target_pages === value) return
    store.strategy.target_pages = value
    store.markStrategyDirty()
  },
})

function split(value: string): string[] { return value.split(/[、,，]/).map((item) => item.trim()).filter(Boolean) }
function lines(value: string): string[] { return value.split('\n').map((item) => item.trim()).filter(Boolean) }

function moveProject(index: number, direction: -1 | 1): void {
  if (!store.strategy) return
  const target = index + direction
  if (target < 0 || target >= store.strategy.project_priorities.length) return
  store.strategy.project_priorities = moveItem(store.strategy.project_priorities, index, target)
    .map((item, priority) => ({ ...item, priority }))
  store.markStrategyDirty()
}

function toggleProject(index: number, value: string | number | boolean): void {
  if (!store.strategy) return
  store.strategy.project_priorities[index]!.included = Boolean(value)
  store.markStrategyDirty()
}
</script>

<template>
  <section class="rail-panel strategy-panel">
    <el-empty v-if="!store.analysis" :image-size="72" description="请先完成 JD 分析" />
    <template v-else-if="!store.strategy">
      <div class="strategy-intro">
        <span class="section-kicker">RESUME STRATEGY</span>
        <h3>先决定写什么，再生成简历</h3>
        <p>AI 将基于已确认的岗位画像和真实素材，提出保留、弱化、排序与篇幅建议。</p>
      </div>
      <el-button type="primary" class="full-button" :icon="MagicStick" :loading="store.busyAction === '正在生成策略'" @click="store.generateStrategy">生成简历策略</el-button>
    </template>
    <template v-else>
      <el-alert v-if="store.strategyDirty" title="策略包含未确认修改" description="请保存并重新确认；当前修改不会静默用于生成简历。" type="warning" :closable="false" show-icon />
      <el-alert v-else-if="store.strategy.confirmed" title="策略已确认" description="可直接生成简历；生成前不会再次保存或改变确认状态。" type="success" :closable="false" show-icon />
      <el-alert v-else title="策略待确认" description="确认后才可以生成简历。" type="info" :closable="false" show-icon />
      <el-form-item label="整体侧重点"><el-input v-model="focusText" type="textarea" :rows="4" /></el-form-item>
      <el-form-item label="技能优先级"><el-input v-model="skillText" placeholder="Python、FastAPI、PostgreSQL" /></el-form-item>
      <el-form-item label="工作经历重点"><el-input v-model="workFocusText" type="textarea" :rows="4" placeholder="每行一条" /></el-form-item>
      <el-form-item label="弱化或删除"><el-input v-model="deemphasizeText" type="textarea" :rows="3" placeholder="每行一条" /></el-form-item>
      <el-form-item label="模块顺序"><el-input v-model="sectionOrderText" placeholder="个人简介 → 专业技能 → 工作经历" /></el-form-item>
      <el-form-item label="目标页数"><el-input-number v-model="targetPages" :min="1" :max="3" /></el-form-item>

      <div v-if="store.strategy.project_priorities.length" class="priority-list">
        <div class="rail-section-title"><strong>素材优先级</strong><span>可调整顺序与取舍</span></div>
        <article v-for="(item, index) in store.strategy.project_priorities" :key="item.material_id" class="priority-row">
          <el-switch :model-value="item.included" @change="toggleProject(index, $event)" />
          <div><strong>{{ item.label }}</strong><span>{{ item.emphasis }}</span></div>
          <div class="order-buttons">
            <el-button text :icon="Top" :disabled="index === 0" @click="moveProject(index, -1)" />
            <el-button text :icon="Bottom" :disabled="index === store.strategy.project_priorities.length - 1" @click="moveProject(index, 1)" />
          </div>
        </article>
      </div>

      <div class="stacked-actions">
        <el-button @click="store.generateStrategy">重新生成策略</el-button>
        <el-button :disabled="!store.strategyDirty" @click="store.saveStrategy">保存修改</el-button>
        <el-button type="primary" :icon="Check" @click="store.confirmStrategy">{{ store.strategyDirty ? '保存并重新确认' : '确认策略' }}</el-button>
      </div>
      <el-button v-if="store.strategy.confirmed" type="primary" class="full-button generate-resume-button" :loading="store.busyAction === '正在生成简历'" :disabled="store.strategyDirty" @click="store.generateResume">
        {{ store.strategyDirty ? '请先重新确认策略' : store.resume ? '按当前策略重新生成' : '生成第一版简历' }}
      </el-button>
    </template>
  </section>
</template>
