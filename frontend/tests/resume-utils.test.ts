import { describe, expect, it } from 'vitest'
import type { ResumeDocument } from '../src/types/workspace'
import { estimatedPagesFromHeight, locateBlock, moveItem, visibleCharacterCount } from '../src/utils/resume'
import { normalizeProfile } from '../src/api/workspace'

const resume: ResumeDocument = {
  id: 'resume-1', job_id: 'job-1', title: '测试简历', revision: 2,
  sections: [
    {
      id: 'section-1', type: 'projects', title: '项目经历', visible: true, order: 0, revision: 1,
      blocks: [
        { id: 'block-1', type: 'bullet', text: '可见内容', visible: true, locked: false, order: 0, source_material_ids: ['m1'], revision: 1 },
        { id: 'block-2', type: 'bullet', text: '隐藏内容', visible: false, locked: true, order: 1, source_material_ids: ['m2'], revision: 1 },
      ],
    },
  ],
}

describe('resume utilities', () => {
  it('moves one item without mutating the source array', () => {
    const source = ['a', 'b', 'c']
    expect(moveItem(source, 2, 0)).toEqual(['c', 'a', 'b'])
    expect(source).toEqual(['a', 'b', 'c'])
  })

  it('finds a block and counts only visible content', () => {
    expect(locateBlock(resume, 'block-2')?.block.locked).toBe(true)
    expect(visibleCharacterCount(resume)).toBe(4)
  })

  it('estimates pages conservatively and never returns zero', () => {
    expect(estimatedPagesFromHeight(0, 1000)).toBe(1)
    expect(estimatedPagesFromHeight(2001, 1000)).toBe(3)
  })

  it('normalizes imported structured facts for continuous text editing', () => {
    const profile = normalizeProfile({
      id: 'profile-1', basic_info: {}, revision: 1,
      materials: [{
        id: 'material-1', type: 'project', title: '课程项目', selected: true, revision: 1,
        facts: [{ text: '独立实现冲突检测。' }] as unknown as string[], technologies: ['Python'],
      }],
    })
    expect(profile.materials[0]?.facts).toEqual(['独立实现冲突检测。'])
  })
})
