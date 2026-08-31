<script setup lang="ts">
import { Document, MagicStick } from '@element-plus/icons-vue'
import { useWorkspaceStore } from '../stores/workspace'
import ResumeSectionEditor from './ResumeSectionEditor.vue'

const store = useWorkspaceStore()
</script>

<template>
  <main class="resume-editor-pane">
    <div class="pane-heading">
      <div><span class="section-kicker">CONTENT EDITOR</span><h1>简历内容</h1></div>
      <div v-if="store.resume" class="document-meta"><span>{{ store.resume.sections.length }} 个模块</span><span>修订 {{ store.resume.revision }}</span></div>
    </div>

    <div v-if="store.resume" class="resume-sections">
      <ResumeSectionEditor
        v-for="section in store.resume.sections"
        :key="section.id"
        :section="section"
        :proposals="store.rewriteProposals"
        :undo-texts="store.undoTexts"
        :dirty-ids="store.dirtyBlockIds"
        :saving-ids="store.savingBlockIds"
        @update-text="store.queueBlockText"
        @toggle-lock="store.toggleBlockLock"
        @toggle-visibility="store.toggleBlockVisibility"
        @move="(blockId, direction) => store.moveBlock(section.id, blockId, direction)"
        @rewrite="store.requestRewrite"
        @accept-proposal="store.acceptProposal"
        @reject-proposal="store.rejectProposal"
        @undo="store.undoBlock"
      />
    </div>

    <div v-else class="editor-empty-state">
      <el-icon :size="44"><Document /></el-icon>
      <template v-if="!store.profile || !store.profile.materials.length">
        <h2>先建立个人素材库</h2><p>在左侧“个人素材”中批量导入已有经历，或从空白逐条录入。</p>
      </template>
      <template v-else-if="!store.analysis">
        <h2>从岗位判断开始</h2><p>粘贴 JD 并查看结构化分析；系统不会越过策略直接生成最终文件。</p>
      </template>
      <template v-else-if="!store.strategy">
        <h2>制定本次简历策略</h2><p>先决定保留、弱化与排序，再进入内容生成。</p>
      </template>
      <template v-else-if="store.strategyDirty">
        <h2>策略有未确认修改</h2><p>回到左侧保存并重新确认策略；未确认的修改不会用于生成简历。</p>
      </template>
      <template v-else-if="!store.strategy.confirmed">
        <h2>等待策略确认</h2><p>调整左侧策略并确认，AI 才会生成第一版简历。</p>
      </template>
      <template v-else>
        <h2>策略已确认</h2><p>生成第一版后，可在这里逐块编辑、锁定与请求 AI 提案。</p>
        <el-button type="primary" :icon="MagicStick" :loading="store.busyAction === '正在生成简历'" @click="store.generateResume">生成第一版简历</el-button>
      </template>
    </div>
  </main>
</template>
