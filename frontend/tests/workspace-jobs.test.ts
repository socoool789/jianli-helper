import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { workspaceApi } from '../src/api/workspace'
import WorkspaceHeader from '../src/components/WorkspaceHeader.vue'
import { useWorkspaceStore } from '../src/stores/workspace'
import type { CandidateProfile, Job, JobAnalysis, ResumeDocument, ResumeStrategy } from '../src/types/workspace'

const firstJob: Job = {
  id: 'job-1', title: 'Python 后端', company: '青岚供应链', role: 'Python 后端', jd_text: '第一份 JD', revision: 1,
}

const secondJob: Job = {
  id: 'job-2', title: 'AI 应用开发', company: '曜石智能', role: 'AI 应用开发', jd_text: '第二份 JD', revision: 1,
}

const profile: CandidateProfile = {
  id: 'default', basic_info: { name: '测试用户', links: [] }, revision: 2,
  materials: [{
    id: 'material-1', type: 'project', title: '预约平台', facts: ['独立实现冲突检测。'], technologies: ['Python'], selected: true, revision: 1,
  }],
}

const analysis: JobAnalysis = {
  id: 'analysis-2', job_id: secondJob.id, target_role: secondJob.role,
  core_requirements: ['Python'], preferred_requirements: [], keywords: ['Python'], implicit_requirements: [],
  competencies: [], matched_experiences: [], gaps: [], revision: 1,
}

const strategy: ResumeStrategy = {
  id: 'strategy-1', job_id: firstJob.id, focus: '后端交付', project_priorities: [], skill_priorities: [],
  work_focus: [], keywords_to_include: [], content_to_deemphasize: [], section_order: [], target_pages: 1,
  confirmed: true, revision: 1,
}

const resume: ResumeDocument = {
  id: 'resume-1', job_id: firstJob.id, title: '第一份简历', sections: [], revision: 1, current_version_id: 'version-1',
}

describe('multi-job workspace', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
  })

  it('keeps the first job and profile materials while creating a second job', async () => {
    const store = useWorkspaceStore()
    store.jobs = [{ ...firstJob }]
    store.currentJob = { ...firstJob }
    store.profile = structuredClone(profile)
    store.analysis = { ...analysis, id: 'analysis-1', job_id: firstJob.id }
    store.strategy = { ...strategy }
    store.resume = { ...resume }
    store.versions = [{ id: 'version-1', resume_id: resume.id, name: '首版', created_at: '2026-08-28', revision: 1 }]
    store.rewriteProposals['block-1'] = {
      task_id: 'task-rewrite', block_id: 'block-1', original_text: '原文', proposed_text: '提案',
      source_material_ids: ['material-1'], base_revision: 1,
    }

    await store.startNewJob()

    expect(store.currentJob).toBeUndefined()
    expect(store.analysis).toBeUndefined()
    expect(store.strategy).toBeUndefined()
    expect(store.resume).toBeUndefined()
    expect(store.versions).toEqual([])
    expect(store.rewriteProposals).toEqual({})
    expect(store.jobs.map((job) => job.id)).toEqual([firstJob.id])
    expect(store.profile?.materials.map((material) => material.id)).toEqual(['material-1'])

    const create = vi.spyOn(workspaceApi, 'createJob').mockResolvedValue(secondJob)
    const update = vi.spyOn(workspaceApi, 'updateJob')
    vi.spyOn(workspaceApi, 'analyzeJob').mockResolvedValue({
      task_id: 'task-analysis-2', state: 'completed', progress: 100, result: analysis,
    })

    await store.analyzeCurrentJob({ company: secondJob.company, role: secondJob.role, jd_text: secondJob.jd_text })

    expect(create).toHaveBeenCalledTimes(1)
    expect(update).not.toHaveBeenCalled()
    expect(store.currentJob?.id).toBe(secondJob.id)
    expect(store.jobs.map((job) => job.id)).toEqual([secondJob.id, firstJob.id])
    expect(store.profile?.materials.map((material) => material.id)).toEqual(['material-1'])
  })

  it('exposes an explicit New Job action next to the job selector', async () => {
    const wrapper = mount(WorkspaceHeader, {
      props: {
        jobs: [firstJob], currentJob: firstJob, systemStatus: { available: true },
        saveState: 'saved', busyAction: '', artifacts: [], hasResume: true,
      },
      global: { plugins: [ElementPlus] },
    })

    await wrapper.get('[data-testid="new-job-button"]').trigger('click')
    expect(wrapper.emitted('newJob')).toHaveLength(1)
  })
})
