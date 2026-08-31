<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { WarningFilled } from '@element-plus/icons-vue'
import { DEFAULT_PREVIEW_SCALE } from '../types/workspace'
import type { BasicInfo, ResumeDocument } from '../types/workspace'
import { estimatedPagesFromHeight, visibleCharacterCount } from '../utils/resume'

const props = withDefaults(defineProps<{
  resume?: ResumeDocument
  basicInfo?: BasicInfo
  targetPages?: number
  scale?: number
}>(), { targetPages: 1, scale: DEFAULT_PREVIEW_SCALE })

const paneRef = ref<HTMLElement>()
const zoneRef = ref<HTMLElement>()
const contentRef = ref<HTMLElement>()
const pageCount = ref(1)
const overflowBlockIds = ref(new Set<string>())
const paneWidth = ref(470)
let observer: ResizeObserver | undefined

const characterCount = computed(() => visibleCharacterCount(props.resume))
const exceedsTarget = computed(() => pageCount.value > props.targetPages)
const effectiveScale = computed(() => Math.min(props.scale, Math.max(0.42, (paneWidth.value - 34) / 794)))
const stageStyle = computed(() => ({ height: `${pageCount.value * 1123 * effectiveScale.value + 24}px` }))
const sheetStyle = computed(() => ({
  transform: `scale(${effectiveScale.value})`,
  minHeight: `${pageCount.value * 297}mm`,
}))

function measure(): void {
  if (paneRef.value) paneWidth.value = paneRef.value.clientWidth
  const zone = zoneRef.value
  const content = contentRef.value
  if (!zone || !content) return
  const pageHeight = zone.clientHeight
  pageCount.value = estimatedPagesFromHeight(content.scrollHeight, pageHeight)
  const flagged = new Set<string>()
  content.querySelectorAll<HTMLElement>('[data-preview-block]').forEach((element) => {
    const top = element.offsetTop
    const bottom = top + element.offsetHeight
    if (Math.floor(top / pageHeight) !== Math.floor(Math.max(top, bottom - 1) / pageHeight)) {
      const id = element.dataset.previewBlock
      if (id) flagged.add(id)
    }
  })
  overflowBlockIds.value = flagged
}

onMounted(() => {
  observer = new ResizeObserver(() => measure())
  if (contentRef.value) observer.observe(contentRef.value)
  if (paneRef.value) observer.observe(paneRef.value)
  void nextTick(measure)
})
onBeforeUnmount(() => observer?.disconnect())
watch(() => props.resume, () => void nextTick(measure), { deep: true })
</script>

<template>
  <aside ref="paneRef" class="preview-pane">
    <div class="pane-heading preview-heading">
      <div><span class="section-kicker">LIVE PREVIEW</span><h1>版式预览</h1></div>
      <el-tag :type="exceedsTarget ? 'warning' : 'success'" effect="plain">预计 {{ pageCount }} 页</el-tag>
    </div>
    <div class="preview-metrics">
      <span>{{ characterCount }} 字</span><span>目标 {{ targetPages }} 页</span><span v-if="overflowBlockIds.size">{{ overflowBlockIds.size }} 块可能跨页</span>
    </div>
    <el-alert v-if="exceedsTarget" type="warning" :closable="false" show-icon>
      <template #title>内容超过目标页数</template>
      可优先压缩低相关且未锁定的内容块。
    </el-alert>
    <p class="preview-disclaimer">近实时预览用于判断层级与篇幅，最终版式以导出的 DOCX / PDF 为准。</p>

    <div v-if="resume" class="preview-stage" :style="stageStyle">
      <article class="a4-sheet" :style="sheetStyle">
        <div v-for="page in Math.max(0, pageCount - 1)" :key="page" class="page-break-marker" :style="{ top: `${page * 297}mm` }"><span>第 {{ page + 1 }} 页结束</span></div>
        <header class="resume-preview-header">
          <div>
            <h2>{{ basicInfo?.name || '姓名' }}</h2>
            <p>{{ resume.target_role || resume.title }}</p>
          </div>
          <div class="preview-contact">
            <span v-if="basicInfo?.phone">{{ basicInfo.phone }}</span>
            <span v-if="basicInfo?.email">{{ basicInfo.email }}</span>
            <span v-if="basicInfo?.location">{{ basicInfo.location }}</span>
          </div>
        </header>
        <div ref="zoneRef" class="a4-content-zone">
          <div ref="contentRef" class="a4-content">
            <section v-for="section in resume.sections.filter((item) => item.visible)" :key="section.id" class="preview-section">
              <div class="preview-section-heading"><span>{{ section.title }}</span><i></i></div>
              <div
                v-for="block in section.blocks.filter((item) => item.visible)"
                :key="block.id"
                class="preview-block"
                :class="{ crossPage: overflowBlockIds.has(block.id), locked: block.locked }"
                :data-preview-block="block.id"
              >
                <div v-if="block.title || block.meta" class="preview-block-heading">
                  <strong>{{ block.title }}</strong><span>{{ block.meta || block.subtitle }}</span>
                </div>
                <p :class="{ bullet: block.type === 'bullet' }">{{ block.text }}</p>
              </div>
            </section>
          </div>
        </div>
        <footer class="resume-preview-footer">RESUME COPILOT · 本地确定性渲染</footer>
      </article>
    </div>
    <el-empty v-else class="preview-empty" :image-size="70" description="生成第一版后显示 A4 预览">
      <el-icon :size="20"><WarningFilled /></el-icon>
    </el-empty>
  </aside>
</template>
