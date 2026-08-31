<script setup lang="ts">
import { computed } from 'vue'
import type { ResumeSection, RewriteMode, RewriteProposal } from '../types/workspace'
import ResumeBlockCard from './ResumeBlockCard.vue'

const props = defineProps<{
  section: ResumeSection
  proposals: Record<string, RewriteProposal>
  undoTexts: Record<string, string[]>
  dirtyIds: Set<string>
  savingIds: Set<string>
}>()

const emit = defineEmits<{
  updateText: [blockId: string, text: string]
  toggleLock: [blockId: string]
  toggleVisibility: [blockId: string]
  move: [blockId: string, direction: -1 | 1]
  rewrite: [blockId: string, mode: RewriteMode]
  acceptProposal: [blockId: string]
  rejectProposal: [blockId: string]
  undo: [blockId: string]
}>()

const visibleCount = computed(() => props.section.blocks.filter((block) => block.visible).length)
</script>

<template>
  <section class="resume-section-editor" :class="{ sectionHidden: !section.visible }">
    <header class="section-editor-header">
      <div><span class="section-index">{{ String(section.order + 1).padStart(2, '0') }}</span><h2>{{ section.title }}</h2></div>
      <span>{{ visibleCount }}/{{ section.blocks.length }} 块参与</span>
    </header>
    <div v-if="section.blocks.length" class="block-list">
      <ResumeBlockCard
        v-for="(block, index) in section.blocks"
        :key="block.id"
        :block="block"
        :index="index"
        :total="section.blocks.length"
        :proposal="proposals[block.id]"
        :can-undo="Boolean(undoTexts[block.id]?.length)"
        :dirty="dirtyIds.has(block.id)"
        :saving="savingIds.has(block.id)"
        @update-text="emit('updateText', block.id, $event)"
        @toggle-lock="emit('toggleLock', block.id)"
        @toggle-visibility="emit('toggleVisibility', block.id)"
        @move="emit('move', block.id, $event)"
        @rewrite="emit('rewrite', block.id, $event)"
        @accept-proposal="emit('acceptProposal', block.id)"
        @reject-proposal="emit('rejectProposal', block.id)"
        @undo="emit('undo', block.id)"
      />
    </div>
    <el-empty v-else :image-size="46" description="本模块没有内容块" />
  </section>
</template>

