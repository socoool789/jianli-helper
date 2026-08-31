import { computed, reactive, ref } from 'vue'
import { defineStore } from 'pinia'
import { ApiError, describeError } from '../api/http'
import { normalizeProfile, workspaceApi } from '../api/workspace'
import {
  DEFAULT_OUTPUT_DIR,
  DEFAULT_PREVIEW_SCALE,
  DEFAULT_TARGET_PAGES,
} from '../types/workspace'
import type {
  Artifact,
  AsyncTask,
  CandidateProfile,
  ExportResult,
  Job,
  JobAnalysis,
  Material,
  ResumeDocument,
  ResumeStrategy,
  ResumeVersion,
  RewriteMode,
  RewriteProposal,
  SystemStatus,
  WorkspaceSettings,
} from '../types/workspace'
import { locateBlock, moveItem, normalizeTask, proposalFromTask } from '../utils/resume'

const TASK_POLL_MS = 900
const BLOCK_SAVE_DEBOUNCE_MS = 700
const TASK_MAX_POLLS = 700

function delay(milliseconds: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds))
}

function isMissing(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404
}

function entityFromTask<T>(task: AsyncTask<T>): T | undefined {
  return task.result && typeof task.result === 'object' ? task.result : undefined
}

export const useWorkspaceStore = defineStore('workspace', () => {
  const systemStatus = ref<SystemStatus>({ available: false })
  const profile = ref<CandidateProfile>()
  const jobs = ref<Job[]>([])
  const currentJob = ref<Job>()
  const analysis = ref<JobAnalysis>()
  const strategy = ref<ResumeStrategy>()
  const strategyDirty = ref(false)
  const resume = ref<ResumeDocument>()
  const versions = ref<ResumeVersion[]>([])
  const settings = ref<WorkspaceSettings>({
    output_dir: DEFAULT_OUTPUT_DIR,
    target_pages: DEFAULT_TARGET_PAGES,
    preview_scale: DEFAULT_PREVIEW_SCALE,
  })
  const activeTask = ref<AsyncTask>()
  const artifacts = ref<Artifact[]>([])
  const rewriteProposals = reactive<Record<string, RewriteProposal>>({})
  const undoTexts = reactive<Record<string, string[]>>({})
  const dirtyBlockIds = reactive(new Set<string>())
  const savingBlockIds = reactive(new Set<string>())
  const booting = ref(true)
  const busyAction = ref('')
  const errorMessage = ref('')
  const noticeMessage = ref('')
  const blockSaveTimers = new Map<string, number>()
  const blockSavePromises = new Map<string, Promise<void>>()

  const saveState = computed(() => {
    if (savingBlockIds.size) return 'saving'
    if (dirtyBlockIds.size || strategyDirty.value) return 'dirty'
    return 'saved'
  })
  const workflowStep = computed(() => {
    if (resume.value) return 4
    if (strategy.value?.confirmed && !strategyDirty.value) return 3
    if (strategy.value) return 2
    if (analysis.value) return 1
    return 0
  })
  const currentJobLabel = computed(() => currentJob.value?.title || currentJob.value?.role || '尚未创建岗位')

  function clearMessages(): void {
    errorMessage.value = ''
    noticeMessage.value = ''
  }

  function setError(error: unknown): void {
    errorMessage.value = describeError(error)
  }

  async function boot(): Promise<void> {
    booting.value = true
    clearMessages()
    const [statusResult, profileResult, jobsResult, settingsResult] = await Promise.allSettled([
      workspaceApi.status(),
      workspaceApi.profile(),
      workspaceApi.listJobs(),
      workspaceApi.settings(),
    ])
    if (statusResult.status === 'fulfilled') systemStatus.value = statusResult.value
    else systemStatus.value = { available: false, error: { code: 'STATUS_ERROR', message: describeError(statusResult.reason) } }
    if (profileResult.status === 'fulfilled') profile.value = profileResult.value
    else if (!isMissing(profileResult.reason)) setError(profileResult.reason)
    if (jobsResult.status === 'fulfilled') jobs.value = jobsResult.value
    else if (!isMissing(jobsResult.reason) && !errorMessage.value) setError(jobsResult.reason)
    if (settingsResult.status === 'fulfilled') settings.value = settingsResult.value
    if (jobs.value.length) await selectJob(jobs.value[0])
    booting.value = false
  }

  async function selectJob(job: Job): Promise<void> {
    currentJob.value = { ...job }
    analysis.value = undefined
    strategy.value = undefined
    strategyDirty.value = false
    resume.value = undefined
    versions.value = []
    artifacts.value = []
    Object.keys(rewriteProposals).forEach((key) => delete rewriteProposals[key])

    const requests: Array<Promise<void>> = []
    requests.push(workspaceApi.getAnalysis(job.id).then((value) => { analysis.value = value }).catch((error: unknown) => {
      if (!isMissing(error)) setError(error)
    }))
    if (job.strategy_id) {
      requests.push(workspaceApi.getStrategy(job.strategy_id).then((value) => { strategy.value = value }).catch((error: unknown) => {
        if (!isMissing(error)) setError(error)
      }))
    }
    if (job.resume_id) {
      requests.push(workspaceApi.getResume(job.resume_id).then(async (value) => {
        resume.value = value
        await loadVersions()
      }).catch((error: unknown) => {
        if (!isMissing(error)) setError(error)
      }))
    }
    await Promise.all(requests)
  }

  async function saveJob(input: { company?: string; role?: string; jd_text: string }): Promise<Job> {
    clearMessages()
    if (!input.jd_text.trim()) throw new Error('请先粘贴岗位 JD。')
    const title = input.role?.trim() || '目标岗位'
    let saved: Job
    if (currentJob.value) {
      saved = await workspaceApi.updateJob({ ...currentJob.value, ...input, title })
      const index = jobs.value.findIndex((item) => item.id === saved.id)
      if (index >= 0) jobs.value[index] = saved
    } else {
      saved = await workspaceApi.createJob({ ...input, title })
      jobs.value.unshift(saved)
    }
    currentJob.value = saved
    noticeMessage.value = '岗位信息已保存。'
    return saved
  }

  async function pollTask<T>(initial: AsyncTask<T>): Promise<AsyncTask<T>> {
    let task = normalizeTask(initial)
    if (!task.task_id) throw new Error('服务没有返回任务编号。')
    activeTask.value = task
    for (let attempt = 0; attempt < TASK_MAX_POLLS; attempt += 1) {
      if (task.state === 'completed' || task.state === 'succeeded') {
        activeTask.value = undefined
        return task
      }
      if (task.state === 'failed' || task.state === 'cancelled') {
        activeTask.value = undefined
        throw new ApiError(task.error ?? {
          code: 'TASK_FAILED',
          message: task.state === 'cancelled' ? '任务已取消。' : '任务执行失败。',
          action: '保留当前编辑内容后重试。',
        })
      }
      await delay(TASK_POLL_MS)
      task = normalizeTask(await workspaceApi.task<T>(task.task_id))
      activeTask.value = task
    }
    activeTask.value = undefined
    throw new Error('任务等待时间过长，请检查 Codex 状态后重试。')
  }

  async function analyzeCurrentJob(input: { company?: string; role?: string; jd_text: string }): Promise<void> {
    busyAction.value = '正在分析岗位'
    clearMessages()
    try {
      const job = await saveJob(input)
      const task = await pollTask<JobAnalysis>(await workspaceApi.analyzeJob(job.id))
      analysis.value = entityFromTask(task) ?? await workspaceApi.getAnalysis(job.id)
      strategy.value = undefined
      strategyDirty.value = false
      resume.value = undefined
      noticeMessage.value = 'JD 分析完成。请先核对岗位要求，再生成策略。'
    } catch (error) {
      setError(error)
    } finally {
      busyAction.value = ''
    }
  }

  async function generateStrategy(): Promise<void> {
    if (!currentJob.value || !analysis.value) return
    busyAction.value = '正在生成策略'
    clearMessages()
    try {
      const task = await pollTask<ResumeStrategy>(await workspaceApi.generateStrategy(currentJob.value.id))
      const generated = entityFromTask(task)
      if (generated?.id) strategy.value = generated
      else {
        const strategyId = (task.result as { strategy_id?: string } | undefined)?.strategy_id ?? currentJob.value.strategy_id
        if (!strategyId) throw new Error('策略已生成，但服务没有返回策略编号。')
        strategy.value = await workspaceApi.getStrategy(strategyId)
      }
      strategyDirty.value = false
      noticeMessage.value = '策略已生成。可继续修改，确认后再生成简历。'
    } catch (error) {
      setError(error)
    } finally {
      busyAction.value = ''
    }
  }

  async function saveStrategy(): Promise<boolean> {
    if (!strategy.value) return false
    clearMessages()
    if (!strategyDirty.value) {
      noticeMessage.value = strategy.value.confirmed ? '策略已确认且没有新修改。' : '策略没有未保存修改。'
      return true
    }
    try {
      strategy.value = await workspaceApi.updateStrategy(strategy.value)
      strategyDirty.value = false
      noticeMessage.value = '策略修改已保存，请重新确认后再生成简历。'
      return true
    } catch (error) {
      setError(error)
      return false
    }
  }

  async function confirmStrategy(): Promise<void> {
    if (!strategy.value) return
    clearMessages()
    try {
      if (strategyDirty.value && (!await saveStrategy() || !strategy.value)) return
      if (strategy.value.confirmed) {
        noticeMessage.value = '策略已经确认，可以直接生成简历。'
        return
      }
      strategy.value = await workspaceApi.confirmStrategy(strategy.value)
      strategyDirty.value = false
      noticeMessage.value = '策略已确认，可以生成第一版简历。'
    } catch (error) {
      setError(error)
    }
  }

  async function generateResume(): Promise<void> {
    if (!currentJob.value || !strategy.value) return
    clearMessages()
    if (!strategy.value.confirmed || strategyDirty.value) {
      errorMessage.value = '策略尚未确认，或包含未确认的修改。请先保存并确认策略。'
      return
    }
    busyAction.value = '正在生成简历'
    try {
      await flushBlockSaves()
      const task = await pollTask<ResumeDocument>(
        await workspaceApi.generateResume(currentJob.value.id, strategy.value.id),
      )
      const generated = entityFromTask(task)
      if (generated?.sections) resume.value = generated
      else {
        const resumeId = (task.result as { resume_id?: string } | undefined)?.resume_id ?? currentJob.value.resume_id
        if (!resumeId) throw new Error('简历已生成，但服务没有返回简历编号。')
        resume.value = await workspaceApi.getResume(resumeId)
      }
      await loadVersions()
      noticeMessage.value = '第一版简历已生成。现在可以逐块编辑、锁定和预览。'
    } catch (error) {
      setError(error)
    } finally {
      busyAction.value = ''
    }
  }

  function markStrategyDirty(): void {
    if (!strategy.value) return
    strategyDirty.value = true
    if (strategy.value.confirmed) noticeMessage.value = '策略已修改；保存并重新确认前不会用于生成简历。'
  }

  function invalidateCurrentVersion(resumeId?: string): void {
    if (!resume.value || (resumeId && resume.value.id !== resumeId)) return
    resume.value.current_version_id = undefined
  }

  function queueBlockText(blockId: string, text: string): void {
    if (!resume.value) return
    const located = locateBlock(resume.value, blockId)
    if (!located || located.block.locked || located.block.text === text) return
    if (!dirtyBlockIds.has(blockId)) {
      const stack = undoTexts[blockId] ?? (undoTexts[blockId] = [])
      stack.push(located.block.text)
      if (stack.length > 20) stack.shift()
    }
    located.block.text = text
    invalidateCurrentVersion()
    dirtyBlockIds.add(blockId)
    scheduleBlockSave(blockId)
  }

  function scheduleBlockSave(blockId: string): void {
    const existing = blockSaveTimers.get(blockId)
    if (existing) window.clearTimeout(existing)
    blockSaveTimers.set(blockId, window.setTimeout(() => {
      blockSaveTimers.delete(blockId)
      void saveBlockNow(blockId)
    }, BLOCK_SAVE_DEBOUNCE_MS))
  }

  async function saveBlockNow(blockId: string): Promise<void> {
    const existingPromise = blockSavePromises.get(blockId)
    if (existingPromise) {
      await existingPromise
      if (dirtyBlockIds.has(blockId)) return saveBlockNow(blockId)
      return
    }
    if (!resume.value) return
    const located = locateBlock(resume.value, blockId)
    if (!located || !dirtyBlockIds.has(blockId)) return
    const resumeId = resume.value.id
    const sentText = located.block.text
    const sentRevision = located.block.revision
    savingBlockIds.add(blockId)
    dirtyBlockIds.delete(blockId)

    const operation = (async () => {
      try {
        const saved = await workspaceApi.updateBlock(resumeId, { ...located.block, text: sentText, revision: sentRevision })
        invalidateCurrentVersion(resumeId)
        const current = resume.value ? locateBlock(resume.value, blockId)?.block : undefined
        if (!current) return
        if (current.text === sentText) Object.assign(current, saved)
        else {
          current.revision = saved.revision
          dirtyBlockIds.add(blockId)
        }
      } catch (error) {
        dirtyBlockIds.add(blockId)
        setError(error)
      } finally {
        savingBlockIds.delete(blockId)
      }
    })()
    blockSavePromises.set(blockId, operation)
    await operation
    blockSavePromises.delete(blockId)
    if (dirtyBlockIds.has(blockId) && locateBlock(resume.value, blockId)?.block.text !== sentText) scheduleBlockSave(blockId)
  }

  async function flushBlockSaves(): Promise<void> {
    for (const timer of blockSaveTimers.values()) window.clearTimeout(timer)
    blockSaveTimers.clear()
    await Promise.all([...dirtyBlockIds].map((blockId) => saveBlockNow(blockId)))
    await Promise.all(blockSavePromises.values())
  }

  async function toggleBlockLock(blockId: string): Promise<void> {
    if (!resume.value) return
    const resumeId = resume.value.id
    const located = locateBlock(resume.value, blockId)
    if (!located) return
    await saveBlockNow(blockId)
    const previous = located.block.locked
    located.block.locked = !previous
    try {
      Object.assign(located.block, await workspaceApi.setBlockLock(resumeId, located.block, !previous))
      invalidateCurrentVersion(resumeId)
    } catch (error) {
      located.block.locked = previous
      setError(error)
    }
  }

  async function toggleBlockVisibility(blockId: string): Promise<void> {
    if (!resume.value) return
    const resumeId = resume.value.id
    const located = locateBlock(resume.value, blockId)
    if (!located || located.block.locked) return
    await saveBlockNow(blockId)
    const previous = located.block.visible
    located.block.visible = !previous
    try {
      Object.assign(located.block, await workspaceApi.updateBlock(resumeId, located.block))
      invalidateCurrentVersion(resumeId)
    } catch (error) {
      located.block.visible = previous
      setError(error)
    }
  }

  async function moveBlock(sectionId: string, blockId: string, direction: -1 | 1): Promise<void> {
    if (!resume.value) return
    const resumeId = resume.value.id
    const section = resume.value.sections.find((item) => item.id === sectionId)
    if (!section || section.locked) return
    const fromIndex = section.blocks.findIndex((item) => item.id === blockId)
    const toIndex = fromIndex + direction
    if (fromIndex < 0 || toIndex < 0 || toIndex >= section.blocks.length) return
    const oldOrders = new Map(section.blocks.map((block) => [block.id, block.order]))
    const reordered = moveItem(section.blocks, fromIndex, toIndex).map((block, index) => ({ ...block, order: index }))
    section.blocks = reordered
    invalidateCurrentVersion(resumeId)
    let persistedMutation = false
    try {
      for (const block of reordered.filter((item) => oldOrders.get(item.id) !== item.order)) {
        Object.assign(block, await workspaceApi.updateBlock(resumeId, block))
        persistedMutation = true
      }
      section.blocks.sort((left, right) => left.order - right.order)
    } catch (error) {
      try {
        if (resume.value?.id === resumeId) resume.value = await workspaceApi.getResume(resumeId)
      } catch (refreshError) {
        void refreshError
      }
      if (persistedMutation) invalidateCurrentVersion(resumeId)
      setError(error)
    }
  }

  async function requestRewrite(blockId: string, mode: RewriteMode, instruction?: string): Promise<void> {
    if (!resume.value) return
    const located = locateBlock(resume.value, blockId)
    if (!located || located.block.locked) return
    await saveBlockNow(blockId)
    busyAction.value = 'AI 正在生成局部提案'
    clearMessages()
    try {
      const task = await pollTask<RewriteProposal>(await workspaceApi.rewriteBlock(resume.value.id, blockId, {
        mode,
        instruction,
        base_revision: located.block.revision,
      }))
      rewriteProposals[blockId] = proposalFromTask(task, located.block)
      noticeMessage.value = '改写提案已返回；接受前不会修改正文。'
    } catch (error) {
      setError(error)
    } finally {
      busyAction.value = ''
    }
  }

  async function acceptProposal(blockId: string): Promise<void> {
    if (!resume.value) return
    const proposal = rewriteProposals[blockId]
    const located = locateBlock(resume.value, blockId)
    if (!proposal || !located) return
    if (located.block.revision !== proposal.base_revision || located.block.text !== proposal.original_text) {
      setError(new Error('此内容在 AI 处理期间已被修改。请保留当前内容并重新请求改写。'))
      return
    }
    queueBlockText(blockId, proposal.proposed_text)
    await saveBlockNow(blockId)
    if (!dirtyBlockIds.has(blockId)) {
      delete rewriteProposals[blockId]
      noticeMessage.value = '已接受 AI 提案，其他内容未修改。'
    }
  }

  function rejectProposal(blockId: string): void {
    delete rewriteProposals[blockId]
    noticeMessage.value = '已放弃该提案，正文保持不变。'
  }

  async function undoBlock(blockId: string): Promise<void> {
    const stack = undoTexts[blockId]
    if (!stack?.length) return
    const previous = stack.pop()
    if (previous === undefined) return
    const located = resume.value ? locateBlock(resume.value, blockId) : undefined
    if (!located || located.block.locked) return
    located.block.text = previous
    invalidateCurrentVersion(resume.value?.id)
    dirtyBlockIds.add(blockId)
    await saveBlockNow(blockId)
  }

  async function saveMaterial(material: Material): Promise<boolean> {
    if (!profile.value) return false
    clearMessages()
    try {
      const saved = material.id
        ? await workspaceApi.updateMaterial(material)
        : await workspaceApi.createMaterial({
          type: material.type,
          title: material.title,
          subtitle: material.subtitle,
          organization: material.organization,
          role: material.role,
          start_date: material.start_date,
          end_date: material.end_date,
          content: material.content,
          facts: material.facts,
          technologies: material.technologies,
          selected: material.selected,
        })
      const index = profile.value.materials.findIndex((item) => item.id === saved.id)
      if (index >= 0) profile.value.materials[index] = saved
      else profile.value.materials.push(saved)
      noticeMessage.value = '素材已保存。'
      return true
    } catch (error) {
      setError(error)
      return false
    }
  }

  async function saveProfile(value: CandidateProfile): Promise<void> {
    clearMessages()
    try {
      profile.value = await workspaceApi.saveProfile(value)
      noticeMessage.value = '个人资料已保存。'
    } catch (error) {
      setError(error)
    }
  }

  async function initializeProfile(): Promise<void> {
    await saveProfile({
      id: 'default',
      basic_info: { links: [] },
      materials: [],
      revision: 0,
    })
  }

  async function importProfileText(text: string): Promise<void> {
    if (!text.trim()) return
    busyAction.value = '正在导入个人经历'
    clearMessages()
    try {
      const task = await pollTask<CandidateProfile>(await workspaceApi.importProfile(text.trim()))
      const imported = entityFromTask(task)
      profile.value = imported ? normalizeProfile(imported) : await workspaceApi.profile()
      noticeMessage.value = '个人经历已导入素材库。请核对事实后再用于简历。'
    } catch (error) {
      setError(error)
    } finally {
      busyAction.value = ''
    }
  }

  async function removeMaterial(material: Material): Promise<void> {
    if (!profile.value) return
    try {
      await workspaceApi.deleteMaterial(material.id, material.revision)
      profile.value.materials = profile.value.materials.filter((item) => item.id !== material.id)
      noticeMessage.value = '素材已删除。'
    } catch (error) {
      setError(error)
    }
  }

  async function loadVersions(): Promise<void> {
    if (!resume.value) return
    try {
      versions.value = await workspaceApi.versions(resume.value.id)
    } catch (error) {
      if (!isMissing(error)) setError(error)
    }
  }

  async function saveVersion(name: string, note?: string): Promise<void> {
    if (!resume.value) return
    clearMessages()
    try {
      await flushBlockSaves()
      const version = await workspaceApi.saveVersion(resume.value.id, name, note)
      versions.value.unshift(version)
      resume.value.current_version_id = version.id
      noticeMessage.value = `版本“${version.name}”已保存。`
    } catch (error) {
      setError(error)
    }
  }

  async function restoreVersion(version: ResumeVersion): Promise<void> {
    clearMessages()
    try {
      await flushBlockSaves()
      const restored = await workspaceApi.restoreVersion(version.id)
      restored.current_version_id = version.id
      resume.value = restored
      await loadVersions()
      noticeMessage.value = `已恢复“${version.name}”，历史版本仍然保留。`
    } catch (error) {
      setError(error)
    }
  }

  async function exportCurrent(formats: Array<'docx' | 'pdf'>): Promise<void> {
    if (!resume.value) return
    busyAction.value = '正在导出'
    clearMessages()
    try {
      await flushBlockSaves()
      const task = await pollTask<ExportResult>(await workspaceApi.exportResume(resume.value.id, formats))
      const result = entityFromTask(task)
      artifacts.value = result?.artifacts ?? []
      const warnings = result?.warnings?.join('；')
      noticeMessage.value = warnings ? `导出完成：${warnings}` : '导出完成。'
    } catch (error) {
      setError(error)
    } finally {
      busyAction.value = ''
    }
  }

  async function saveSettings(value: WorkspaceSettings): Promise<void> {
    clearMessages()
    try {
      settings.value = await workspaceApi.updateSettings(value)
      noticeMessage.value = '设置已保存。'
    } catch (error) {
      setError(error)
    }
  }

  async function openArtifact(artifact: Artifact): Promise<void> {
    try {
      await workspaceApi.openArtifact(artifact.path)
    } catch (error) {
      setError(error)
    }
  }

  async function openArtifactFolder(artifact: Artifact): Promise<void> {
    try {
      await workspaceApi.openFolder(artifact.path)
    } catch (error) {
      setError(error)
    }
  }

  async function startNewJob(): Promise<void> {
    clearMessages()
    await flushBlockSaves()
    currentJob.value = undefined
    analysis.value = undefined
    strategy.value = undefined
    strategyDirty.value = false
    resume.value = undefined
    versions.value = []
    artifacts.value = []
    Object.keys(rewriteProposals).forEach((key) => delete rewriteProposals[key])
    Object.keys(undoTexts).forEach((key) => delete undoTexts[key])
    dirtyBlockIds.clear()
    savingBlockIds.clear()
    noticeMessage.value = '已进入新建岗位；个人素材和原有岗位均已保留。'
  }

  return {
    systemStatus,
    profile,
    jobs,
    currentJob,
    analysis,
    strategy,
    strategyDirty,
    resume,
    versions,
    settings,
    activeTask,
    artifacts,
    rewriteProposals,
    undoTexts,
    dirtyBlockIds,
    savingBlockIds,
    booting,
    busyAction,
    errorMessage,
    noticeMessage,
    saveState,
    workflowStep,
    currentJobLabel,
    boot,
    clearMessages,
    selectJob,
    startNewJob,
    analyzeCurrentJob,
    generateStrategy,
    markStrategyDirty,
    saveStrategy,
    confirmStrategy,
    generateResume,
    queueBlockText,
    saveBlockNow,
    flushBlockSaves,
    toggleBlockLock,
    toggleBlockVisibility,
    moveBlock,
    requestRewrite,
    acceptProposal,
    rejectProposal,
    undoBlock,
    saveProfile,
    initializeProfile,
    importProfileText,
    saveMaterial,
    removeMaterial,
    loadVersions,
    saveVersion,
    restoreVersion,
    exportCurrent,
    saveSettings,
    openArtifact,
    openArtifactFolder,
  }
})
