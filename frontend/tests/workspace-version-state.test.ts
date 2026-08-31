import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { workspaceApi } from '../src/api/workspace'
import VersionDrawer from '../src/components/VersionDrawer.vue'
import { useWorkspaceStore } from '../src/stores/workspace'
import type { ResumeBlock, ResumeDocument, ResumeVersion } from '../src/types/workspace'

const baselineVersion: ResumeVersion = {
  id: 'version-baseline', resume_id: 'resume-1', name: '基线版本', created_at: '2026-08-28T10:00:00+08:00', revision: 1,
}

function resumeFixture(): ResumeDocument {
  return {
    id: 'resume-1', job_id: 'job-1', title: '测试简历', revision: 3,
    current_version_id: baselineVersion.id,
    sections: [{
      id: 'section-1', type: 'projects', title: '项目经历', visible: true, order: 0, revision: 1,
      blocks: [
        { id: 'block-1', type: 'bullet', text: '基线内容一', visible: true, locked: false, order: 0, source_material_ids: ['material-1'], revision: 1 },
        { id: 'block-2', type: 'bullet', text: '基线内容二', visible: true, locked: false, order: 1, source_material_ids: ['material-1'], revision: 1 },
      ],
    }],
  }
}

function persisted(block: ResumeBlock, changes: Partial<ResumeBlock> = {}): ResumeBlock {
  return { ...block, ...changes, revision: block.revision + 1 }
}

describe('resume version identity', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
  })

  afterEach(() => {
    vi.clearAllTimers()
    vi.useRealTimers()
  })

  it('invalidates the snapshot marker as soon as text differs and keeps it invalid after persistence', async () => {
    vi.useFakeTimers()
    const store = useWorkspaceStore()
    store.resume = resumeFixture()
    vi.spyOn(workspaceApi, 'updateBlock').mockImplementation(async (_resumeId, block) => persisted(block))

    store.queueBlockText('block-1', '已编辑内容')

    expect(store.resume.current_version_id).toBeUndefined()
    await store.saveBlockNow('block-1')
    expect(store.resume.current_version_id).toBeUndefined()
  })

  it('invalidates the marker after lock, visibility, and ordering mutations succeed', async () => {
    const store = useWorkspaceStore()
    store.resume = resumeFixture()
    vi.spyOn(workspaceApi, 'setBlockLock').mockImplementation(async (_resumeId, block, locked) => persisted(block, { locked }))
    const update = vi.spyOn(workspaceApi, 'updateBlock').mockImplementation(async (_resumeId, block) => persisted(block))

    await store.toggleBlockLock('block-1')
    expect(store.resume.current_version_id).toBeUndefined()

    store.resume.current_version_id = baselineVersion.id
    await store.toggleBlockLock('block-1')
    store.resume.current_version_id = baselineVersion.id
    await store.toggleBlockVisibility('block-1')
    expect(store.resume.current_version_id).toBeUndefined()

    store.resume.current_version_id = baselineVersion.id
    await store.moveBlock('section-1', 'block-1', 1)
    expect(store.resume.current_version_id).toBeUndefined()
    expect(store.resume.sections[0]?.blocks.map((block) => block.id)).toEqual(['block-2', 'block-1'])
    expect(update).toHaveBeenCalled()
  })

  it('marks exactly the saved or restored snapshot as current', async () => {
    const store = useWorkspaceStore()
    store.resume = { ...resumeFixture(), current_version_id: undefined }
    vi.spyOn(workspaceApi, 'saveVersion').mockResolvedValue(baselineVersion)

    await store.saveVersion(baselineVersion.name)
    expect(store.resume.current_version_id).toBe(baselineVersion.id)

    store.resume.current_version_id = undefined
    vi.spyOn(workspaceApi, 'restoreVersion').mockResolvedValue({
      ...resumeFixture(), current_version_id: 'stale-server-marker',
    })
    vi.spyOn(workspaceApi, 'versions').mockResolvedValue([baselineVersion])

    await store.restoreVersion(baselineVersion)
    expect(store.resume.current_version_id).toBe(baselineVersion.id)
  })

  it('shows Restore for a stale baseline after the current content has diverged', () => {
    const store = useWorkspaceStore()
    store.resume = { ...resumeFixture(), current_version_id: undefined }
    store.versions = [{ ...baselineVersion, is_current: true }]

    const wrapper = mount(VersionDrawer, {
      props: { modelValue: true },
      global: {
        plugins: [ElementPlus],
        stubs: { ElDrawer: { template: '<div><slot /></div>' } },
      },
    })

    const card = wrapper.get('.version-card')
    expect(card.text()).toContain('恢复')
    expect(card.text()).not.toContain('当前')
  })
})
