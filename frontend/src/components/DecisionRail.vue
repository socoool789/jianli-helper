<script setup lang="ts">
import { ref } from 'vue'
import JdPanel from './JdPanel.vue'
import MaterialPanel from './MaterialPanel.vue'
import StrategyPanel from './StrategyPanel.vue'

const activeTab = ref('jd')
</script>

<template>
  <aside class="decision-rail">
    <el-tabs v-model="activeTab" stretch>
      <el-tab-pane label="岗位 JD" name="jd"><JdPanel /></el-tab-pane>
      <el-tab-pane label="个人素材" name="materials"><MaterialPanel /></el-tab-pane>
      <el-tab-pane label="简历策略" name="strategy"><StrategyPanel /></el-tab-pane>
    </el-tabs>
  </aside>
</template>

