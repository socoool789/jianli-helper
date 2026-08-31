<script setup lang="ts">
import { computed } from 'vue'
import { Bottom, Hide, Lock, MagicStick, RefreshLeft, Top, Unlock, View } from '@element-plus/icons-vue'
import type { ResumeBlock, RewriteMode, RewriteProposal } from '../types/workspace'

const props = defineProps<{
  block: ResumeBlock
  index: number
  total: number
  proposal?: RewriteProposal
  canUndo: boolean
  saving: boolean
  dirty: boolean
}>()

const emit = defineEmits<{
  updateText: [text: string]
  toggleLock: []
  toggleVisibility: []
  move: [direction: -1 | 1]
  rewrite: [mode: RewriteMode]
  acceptProposal: []
  rejectProposal: []
  undo: []
}>()

const stateLabel = computed(() => props.saving ? '保存中…' : props.dirty ? '待保存' : props.block.locked ? '已锁定' : '已保存')

function rewrite(command: RewriteMode): void {
  emit('rewrite', command)
}
</script>

<template>
  <article class="resume-block-card" :class="{ locked: block.locked, hiddenBlock: !block.visible }" :data-block-id="block.id" data-testid="resume-block">
    <header class="block-header">
      <div class="block-identity">
        <span class="drag-handle" aria-hidden="true">⋮⋮</span>
        <div>
          <strong>{{ block.title || block.type }}</strong>
          <span>{{ block.subtitle || block.meta }}</span>
        </div>
      </div>
      <div class="block-state"><i :class="{ saving, dirty }"></i>{{ stateLabel }}</div>
    </header>

    <el-input
      :model-value="block.text"
      type="textarea"
      :autosize="{ minRows: 2, maxRows: 12 }"
      resize="none"
      :disabled="block.locked"
      :placeholder="block.visible ? '输入简历内容' : '此块当前不参与简历'"
      data-testid="block-editor"
      @update:model-value="emit('updateText', $event)"
    />

    <div v-if="block.source_material_ids.length" class="source-row">
      <span>事实来源</span>
      <el-tag v-for="sourceId in block.source_material_ids" :key="sourceId" size="small" effect="plain">{{ sourceId }}</el-tag>
    </div>

    <div class="block-toolbar">
      <el-dropdown :disabled="block.locked" @command="rewrite">
        <el-button :icon="MagicStick" :disabled="block.locked">AI 局部改写</el-button>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item command="concise">更简洁</el-dropdown-item>
            <el-dropdown-item command="detailed">更详细</el-dropdown-item>
            <el-dropdown-item command="technical">更偏技术</el-dropdown-item>
            <el-dropdown-item command="business">更偏业务</el-dropdown-item>
            <el-dropdown-item command="results">更强调成果</el-dropdown-item>
            <el-dropdown-item command="alternative" divided>换一种表达</el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
      <el-button :disabled="block.locked" @click="emit('toggleVisibility')">
        <template #icon><el-icon><component :is="block.visible ? Hide : View" /></el-icon></template>
        {{ block.visible ? '隐藏' : '显示' }}
      </el-button>
      <el-button :icon="block.locked ? Lock : Unlock" :type="block.locked ? 'warning' : 'default'" data-testid="lock-button" @click="emit('toggleLock')">
        {{ block.locked ? '解锁' : '锁定' }}
      </el-button>
      <el-button :icon="RefreshLeft" :disabled="!canUndo || block.locked" @click="emit('undo')">撤销</el-button>
      <span class="toolbar-spacer"></span>
      <el-button text :icon="Top" :disabled="index === 0" title="上移" @click="emit('move', -1)" />
      <el-button text :icon="Bottom" :disabled="index === total - 1" title="下移" @click="emit('move', 1)" />
    </div>

    <div v-if="proposal" class="rewrite-proposal" data-testid="rewrite-proposal">
      <div class="proposal-heading"><strong>AI 改写提案</strong><span>尚未写入正文</span></div>
      <div class="proposal-comparison">
        <div><small>当前内容</small><p>{{ proposal.original_text }}</p></div>
        <div class="proposed"><small>建议表达</small><p>{{ proposal.proposed_text }}</p></div>
      </div>
      <p v-if="proposal.rationale" class="proposal-rationale">{{ proposal.rationale }}</p>
      <div class="proposal-actions">
        <el-button @click="emit('rejectProposal')">保留原文</el-button>
        <el-button type="primary" @click="emit('acceptProposal')">接受并写入</el-button>
      </div>
    </div>
  </article>
</template>
