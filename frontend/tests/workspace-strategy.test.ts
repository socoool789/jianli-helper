import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { workspaceApi } from '../src/api/workspace'
import { useWorkspaceStore } from '../src/stores/workspace'
import JdPanel from '../src/components/JdPanel.vue'
import type { Job, ResumeDocument, ResumeStrategy } from '../src/types/workspace'

const job: Job = {
  id: 'job-1', title: '后端工程师', company: '示例公司', role: '后端工程师', jd_text: '岗位 JD', revision: 1,
}

const confirmedStrategy: ResumeStrategy = {
  id: 'strategy-1', job_id: job.id, focus: '强调后端交付', project_priorities: [],
  skill_priorities: ['Python'], work_focus: ['接口开发'], keywords_to_include: ['Python'],
  content_to_deemphasize: [], section_order: ['工作经历', '项目经历'], target_pages: 1,
  confirmed: true, revision: 2,
}

const generatedResume: ResumeDocument = {
  id: 'resume-1', job_id: job.id, title: '后端工程师简历', target_role: job.role,
  sections: [], revision: 1,
}

describe('confirmed strategy workflow', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
  })

  it('saves a changed confirmed strategy as draft and then explicitly confirms it again', async () => {
    const store = useWorkspaceStore()
    store.currentJob = { ...job }
    store.strategy = { ...confirmedStrategy }
    store.strategy.focus = '强调 API 性能'
    store.markStrategyDirty()

    const update = vi.spyOn(workspaceApi, 'updateStrategy').mockResolvedValue({
      ...store.strategy, confirmed: false, revision: 3,
    })
    const confirm = vi.spyOn(workspaceApi, 'confirmStrategy').mockResolvedValue({
      ...store.strategy, confirmed: true, revision: 4,
    })

    await store.confirmStrategy()

    expect(update).toHaveBeenCalledTimes(1)
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(store.strategyDirty).toBe(false)
    expect(store.strategy?.confirmed).toBe(true)
  })

  it('generates from a clean confirmed strategy without saving it again', async () => {
    const store = useWorkspaceStore()
    store.currentJob = { ...job }
    store.strategy = { ...confirmedStrategy }
    const update = vi.spyOn(workspaceApi, 'updateStrategy')
    const generate = vi.spyOn(workspaceApi, 'generateResume').mockResolvedValue({
      task_id: 'task-1', state: 'completed', progress: 100, result: generatedResume,
    })
    vi.spyOn(workspaceApi, 'versions').mockResolvedValue([])

    await store.generateResume()

    expect(update).not.toHaveBeenCalled()
    expect(generate).toHaveBeenCalledWith(job.id, confirmedStrategy.id)
    expect(store.resume?.id).toBe(generatedResume.id)
  })

  it('blocks generation when a confirmed strategy has unconfirmed edits', async () => {
    const store = useWorkspaceStore()
    store.currentJob = { ...job }
    store.strategy = { ...confirmedStrategy }
    store.markStrategyDirty()
    const update = vi.spyOn(workspaceApi, 'updateStrategy')
    const generate = vi.spyOn(workspaceApi, 'generateResume')

    await store.generateResume()

    expect(update).not.toHaveBeenCalled()
    expect(generate).not.toHaveBeenCalled()
    expect(store.errorMessage).toContain('未确认')
  })

  it('shows only job fields that the backend actually persists', () => {
    const wrapper = mount(JdPanel, { global: { plugins: [ElementPlus] } })
    expect(wrapper.text()).toContain('岗位名称')
    expect(wrapper.text()).not.toContain('工作区名称')
  })
})
