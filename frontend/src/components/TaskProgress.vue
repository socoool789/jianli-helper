<script setup lang="ts">
import { computed } from 'vue'
import type { AsyncTask } from '../types/workspace'

const props = defineProps<{ task?: AsyncTask }>()
const label = computed(() => props.task?.message || props.task?.status_message || 'AI 正在处理')
</script>

<template>
  <transition name="task-slide">
    <div v-if="task" class="task-progress" role="status" aria-live="polite">
      <div class="task-copy"><strong>{{ label }}</strong><span>{{ task.progress }}%</span></div>
      <el-progress :percentage="task.progress" :stroke-width="5" :show-text="false" />
    </div>
  </transition>
</template>

