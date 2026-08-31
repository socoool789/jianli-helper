import type { AsyncTask, ResumeBlock, ResumeDocument, ResumeSection, RewriteProposal } from '../types/workspace'

export function moveItem<T>(items: readonly T[], fromIndex: number, toIndex: number): T[] {
  if (fromIndex < 0 || fromIndex >= items.length || toIndex < 0 || toIndex >= items.length || fromIndex === toIndex) {
    return [...items]
  }
  const next = [...items]
  const [moved] = next.splice(fromIndex, 1)
  if (moved !== undefined) next.splice(toIndex, 0, moved)
  return next
}

export function locateBlock(resume: ResumeDocument, blockId: string): { section: ResumeSection; block: ResumeBlock } | undefined {
  for (const section of resume.sections) {
    const block = section.blocks.find((item) => item.id === blockId)
    if (block) return { section, block }
  }
  return undefined
}

export function visibleCharacterCount(resume?: ResumeDocument): number {
  if (!resume) return 0
  return resume.sections
    .filter((section) => section.visible)
    .flatMap((section) => section.blocks.filter((block) => block.visible))
    .reduce((total, block) => total + block.text.trim().length, 0)
}

export function estimatedPagesFromHeight(contentHeight: number, pageContentHeight: number): number {
  if (pageContentHeight <= 0) return 1
  return Math.max(1, Math.ceil(Math.max(0, contentHeight) / pageContentHeight))
}

export function normalizeTask<T>(task: AsyncTask<T>): AsyncTask<T> {
  return {
    ...task,
    task_id: task.task_id || task.id || '',
    progress: Number.isFinite(task.progress) ? task.progress : 0,
  }
}

export function proposalFromTask(task: AsyncTask<RewriteProposal>, block: ResumeBlock): RewriteProposal {
  const result = task.result
  if (!result?.proposed_text) throw new Error('AI 已完成处理，但没有返回可用的改写提案。')
  return {
    ...result,
    task_id: task.task_id,
    block_id: result.block_id || block.id,
    original_text: result.original_text || block.text,
    source_material_ids: result.source_material_ids ?? block.source_material_ids,
    base_revision: result.base_revision ?? block.revision,
  }
}

