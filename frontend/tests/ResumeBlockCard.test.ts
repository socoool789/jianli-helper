import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { describe, expect, it } from 'vitest'
import ResumeBlockCard from '../src/components/ResumeBlockCard.vue'
import type { ResumeBlock, RewriteProposal } from '../src/types/workspace'

const block: ResumeBlock = {
  id: 'block-1', type: 'bullet', title: '接口优化', text: '参与接口性能优化。',
  visible: true, locked: false, order: 0, source_material_ids: ['material-1'], revision: 3,
}

const proposal: RewriteProposal = {
  task_id: 'task-1', block_id: block.id, original_text: block.text,
  proposed_text: '参与接口性能优化，将响应时间稳定降低。', source_material_ids: ['material-1'], base_revision: 3,
}

describe('ResumeBlockCard', () => {
  it('keeps an AI rewrite as a proposal until the user accepts it', async () => {
    const wrapper = mount(ResumeBlockCard, {
      props: { block, index: 0, total: 1, proposal, canUndo: false, saving: false, dirty: false },
      global: { plugins: [ElementPlus] },
    })
    expect((wrapper.get('[data-testid="block-editor"]').element as HTMLTextAreaElement).value).toBe(block.text)
    expect(wrapper.get('[data-testid="rewrite-proposal"]').text()).toContain(proposal.proposed_text)
    const accept = wrapper.findAll('button').find((button) => button.text().includes('接受并写入'))
    expect(accept).toBeDefined()
    await accept?.trigger('click')
    expect(wrapper.emitted('acceptProposal')).toHaveLength(1)
    expect(wrapper.emitted('updateText')).toBeUndefined()
  })

  it('emits an explicit lock action', async () => {
    const wrapper = mount(ResumeBlockCard, {
      props: { block, index: 0, total: 1, canUndo: false, saving: false, dirty: false },
      global: { plugins: [ElementPlus] },
    })
    await wrapper.get('[data-testid="lock-button"]').trigger('click')
    expect(wrapper.emitted('toggleLock')).toHaveLength(1)
  })
})
