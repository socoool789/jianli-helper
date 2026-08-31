<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Delete, EditPen, Plus, UploadFilled } from '@element-plus/icons-vue'
import { ElMessageBox } from 'element-plus'
import { useWorkspaceStore } from '../stores/workspace'
import type { BasicInfo, Material, MaterialType } from '../types/workspace'

const store = useWorkspaceStore()
const importing = ref(false)
const importText = ref('')
const editing = ref<Material>()
const basic = reactive<BasicInfo>({ name: '', phone: '', email: '', location: '', links: [] })

const typeLabels: Record<MaterialType, string> = {
  basic: '基础事实', education: '教育经历', work: '工作经历', project: '项目经历',
  skill: '技术能力', achievement: '成果', other: '其他素材',
}

watch(
  () => store.profile?.basic_info,
  (value) => Object.assign(basic, { name: '', phone: '', email: '', location: '', links: [], ...(value ?? {}) }),
  { immediate: true, deep: true },
)

const groupedMaterials = computed(() => {
  const groups = new Map<MaterialType, Material[]>()
  for (const material of store.profile?.materials ?? []) {
    const group = groups.get(material.type) ?? []
    group.push(material)
    groups.set(material.type, group)
  }
  return [...groups.entries()]
})

const factsText = computed({
  get: () => editing.value?.facts.join('\n') ?? '',
  set: (value: string) => { if (editing.value) editing.value.facts = value.split('\n').map((item) => item.trim()).filter(Boolean) },
})
const technologiesText = computed({
  get: () => editing.value?.technologies.join('、') ?? '',
  set: (value: string) => { if (editing.value) editing.value.technologies = value.split(/[、,，]/).map((item) => item.trim()).filter(Boolean) },
})

function newMaterial(type: MaterialType = 'work'): void {
  editing.value = {
    id: '', type, title: '', content: '', facts: [], technologies: [], selected: true, revision: 0, order: 0,
  } as Material & { order: number }
}

function editMaterial(material: Material): void {
  editing.value = { ...material, facts: [...material.facts], technologies: [...material.technologies] }
}

async function saveBasic(): Promise<void> {
  if (!store.profile) return
  await store.saveProfile({ ...store.profile, basic_info: { ...basic, links: basic.links ?? [] } })
}

async function saveCurrentMaterial(): Promise<void> {
  if (!editing.value?.title.trim()) return
  if (await store.saveMaterial(editing.value)) editing.value = undefined
}

async function toggleMaterial(material: Material, value: string | number | boolean): Promise<void> {
  await store.saveMaterial({ ...material, selected: Boolean(value) })
}

async function confirmDelete(material: Material): Promise<void> {
  await ElMessageBox.confirm(`确定删除“${material.title}”吗？该操作不会删除已保存的历史简历版本。`, '删除素材', {
    confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning',
  }).then(() => store.removeMaterial(material)).catch(() => undefined)
}

async function importProfile(): Promise<void> {
  if (!importText.value.trim()) return
  await store.importProfileText(importText.value)
  if (!store.errorMessage) {
    importing.value = false
    importText.value = ''
  }
}
</script>

<template>
  <section class="rail-panel material-panel">
    <div class="rail-actions">
      <el-button :icon="UploadFilled" @click="importing = !importing">批量导入经历</el-button>
      <el-button :icon="Plus" :disabled="!store.profile" @click="newMaterial()">逐条新增</el-button>
    </div>

    <div v-if="importing" class="inline-import">
      <strong>粘贴完整个人经历</strong>
      <p>支持自然语言、Markdown 或旧简历文本。AI 只负责拆分素材，导入后请核对固定事实。</p>
      <el-input v-model="importText" type="textarea" :rows="10" placeholder="粘贴基础信息、教育、工作、项目、技能和成果……" />
      <div class="inline-actions">
        <el-button @click="importing = false">取消</el-button>
        <el-button type="primary" :loading="store.busyAction === '正在导入个人经历'" :disabled="!importText.trim()" @click="importProfile">解析并导入</el-button>
      </div>
    </div>

    <el-empty v-if="!store.profile && !importing" :image-size="72" description="尚未建立个人素材库">
      <div class="empty-actions">
        <el-button type="primary" :icon="UploadFilled" @click="importing = true">导入已有经历</el-button>
        <el-button @click="store.initializeProfile">从空白开始</el-button>
      </div>
    </el-empty>

    <template v-if="store.profile">
      <el-collapse class="profile-collapse">
        <el-collapse-item title="基础信息（固定事实）" name="basic">
          <div class="compact-form two-columns">
            <el-form-item label="姓名"><el-input v-model="basic.name" /></el-form-item>
            <el-form-item label="所在地"><el-input v-model="basic.location" /></el-form-item>
          </div>
          <el-form-item label="邮箱"><el-input v-model="basic.email" /></el-form-item>
          <el-form-item label="电话"><el-input v-model="basic.phone" /></el-form-item>
          <el-button type="primary" plain class="full-button" @click="saveBasic">保存基础信息</el-button>
        </el-collapse-item>
      </el-collapse>

      <div v-if="editing" class="material-editor">
        <div class="rail-section-title"><strong>{{ editing.id ? '编辑素材' : '新增素材' }}</strong><el-button link @click="editing = undefined">关闭</el-button></div>
        <el-form-item label="类型"><el-select v-model="editing.type"><el-option v-for="(label, type) in typeLabels" :key="type" :label="label" :value="type" /></el-select></el-form-item>
        <el-form-item label="标题" required><el-input v-model="editing.title" placeholder="公司、学校、项目或技能名称" /></el-form-item>
        <div class="compact-form two-columns">
          <el-form-item label="角色"><el-input v-model="editing.role" /></el-form-item>
          <el-form-item label="组织"><el-input v-model="editing.organization" /></el-form-item>
          <el-form-item label="开始"><el-input v-model="editing.start_date" placeholder="YYYY.MM" /></el-form-item>
          <el-form-item label="结束"><el-input v-model="editing.end_date" placeholder="YYYY.MM / 至今" /></el-form-item>
        </div>
        <el-form-item label="背景/补充"><el-input v-model="editing.content" type="textarea" :rows="3" /></el-form-item>
        <el-form-item label="可证明事实（每行一条）"><el-input v-model="factsText" type="textarea" :rows="5" /></el-form-item>
        <el-form-item label="实际使用技术"><el-input v-model="technologiesText" placeholder="用顿号分隔" /></el-form-item>
        <div class="material-save-row"><el-switch v-model="editing.selected" active-text="用于当前简历" /><el-button type="primary" :disabled="!editing.title.trim()" @click="saveCurrentMaterial">保存素材</el-button></div>
      </div>

      <div v-for="([type, materials]) in groupedMaterials" :key="type" class="material-group">
        <div class="material-group-title"><span>{{ typeLabels[type] }}</span><small>{{ materials.length }}</small></div>
        <article v-for="material in materials" :key="material.id" class="material-card" :class="{ excluded: !material.selected }">
          <div><strong>{{ material.title }}</strong><span>{{ material.role || material.subtitle || material.organization }}</span></div>
          <el-switch
            :model-value="material.selected"
            size="small"
            inline-prompt
            active-text="用"
            inactive-text="停"
            title="是否参与当前简历"
            @change="toggleMaterial(material, $event)"
          />
          <div class="material-card-actions">
            <el-button link :icon="EditPen" @click="editMaterial(material)">编辑</el-button>
            <el-button link type="danger" :icon="Delete" @click="confirmDelete(material)">删除</el-button>
          </div>
        </article>
      </div>
      <el-empty v-if="!store.profile.materials.length && !editing" :image-size="60" description="还没有结构化素材" />
    </template>
  </section>
</template>
