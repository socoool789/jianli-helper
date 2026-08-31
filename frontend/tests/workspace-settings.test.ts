import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { workspaceApi } from '../src/api/workspace'
import SettingsDrawer from '../src/components/SettingsDrawer.vue'
import { useWorkspaceStore } from '../src/stores/workspace'
import {
  DEFAULT_OUTPUT_DIR,
  DEFAULT_PREVIEW_SCALE,
  DEFAULT_TARGET_PAGES,
  MAX_PREVIEW_SCALE,
  MIN_PREVIEW_SCALE,
} from '../src/types/workspace'
import type { WorkspaceSettings } from '../src/types/workspace'

describe('workspace settings persistence', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
  })

  it('uses one legal default and one shared slider range', () => {
    const store = useWorkspaceStore()
    expect(store.settings).toEqual({
      output_dir: DEFAULT_OUTPUT_DIR,
      target_pages: DEFAULT_TARGET_PAGES,
      preview_scale: DEFAULT_PREVIEW_SCALE,
    })
    expect(DEFAULT_PREVIEW_SCALE).toBeGreaterThanOrEqual(MIN_PREVIEW_SCALE)
    expect(DEFAULT_PREVIEW_SCALE).toBeLessThanOrEqual(MAX_PREVIEW_SCALE)

    const wrapper = mount(SettingsDrawer, {
      props: { modelValue: true },
      global: {
        stubs: {
          ElDrawer: { template: '<div><slot /></div>' },
          ElFormItem: { template: '<div><slot /></div>' },
          ElInput: true,
          ElInputNumber: true,
          ElSlider: {
            name: 'ElSlider',
            props: ['modelValue', 'min', 'max'],
            template: '<div />',
          },
          ElAlert: true,
          ElButton: { template: '<button><slot /></button>' },
        },
      },
    })
    const slider = wrapper.findComponent({ name: 'ElSlider' })
    expect(slider.props('min')).toBe(MIN_PREVIEW_SCALE)
    expect(slider.props('max')).toBe(MAX_PREVIEW_SCALE)
    expect(slider.props('modelValue')).toBe(DEFAULT_PREVIEW_SCALE)
  })

  it('loads all persisted values during boot', async () => {
    const persisted: WorkspaceSettings = {
      output_dir: 'C:\\resume-exports',
      target_pages: 2,
      preview_scale: 0.8,
    }
    vi.spyOn(workspaceApi, 'status').mockResolvedValue({ available: true })
    vi.spyOn(workspaceApi, 'profile').mockResolvedValue({
      id: 'default', basic_info: { links: [] }, materials: [], revision: 1,
    })
    vi.spyOn(workspaceApi, 'listJobs').mockResolvedValue([])
    vi.spyOn(workspaceApi, 'settings').mockResolvedValue(persisted)

    const store = useWorkspaceStore()
    await store.boot()

    expect(store.settings).toEqual(persisted)
    expect(store.booting).toBe(false)
  })

  it('saves all values and clears an earlier unrelated error', async () => {
    const saved: WorkspaceSettings = {
      output_dir: 'C:\\saved-resumes',
      target_pages: 3,
      preview_scale: 0.65,
    }
    const update = vi.spyOn(workspaceApi, 'updateSettings').mockResolvedValue(saved)
    const store = useWorkspaceStore()
    store.errorMessage = '旧错误'
    store.noticeMessage = '旧提示'

    await store.saveSettings(saved)

    expect(update).toHaveBeenCalledWith(saved)
    expect(store.settings).toEqual(saved)
    expect(store.errorMessage).toBe('')
    expect(store.noticeMessage).toBe('设置已保存。')
  })
})
