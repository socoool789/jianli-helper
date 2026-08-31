import { api } from './http'
import type {
  AsyncTask,
  BlockRewriteRequest,
  CandidateProfile,
  ExportResult,
  Job,
  JobAnalysis,
  Material,
  ResumeBlock,
  ResumeDocument,
  ResumeSection,
  ResumeStrategy,
  ResumeVersion,
  RewriteProposal,
  SystemStatus,
  WorkspaceSettings,
} from '../types/workspace'

const base = '/api/v1'

function normalizedFact(value: unknown): string {
  if (typeof value === 'string') return value.trim()
  if (value && typeof value === 'object' && 'text' in value) return String(value.text ?? '').trim()
  return ''
}

function normalizedMaterial(material: Material): Material {
  return {
    ...material,
    facts: (material.facts as unknown[]).map(normalizedFact).filter(Boolean),
  }
}

export function normalizeProfile(profile: CandidateProfile): CandidateProfile {
  return { ...profile, materials: profile.materials.map(normalizedMaterial) }
}

function materialPayload(material: Material): Material {
  return { ...material, facts: (material.facts as unknown[]).map(normalizedFact).filter(Boolean) }
}

export const workspaceApi = {
  status: () => api.get<SystemStatus>('/api/status'),
  profile: () => api.get<CandidateProfile>(`${base}/profile`).then(normalizeProfile),
  importProfile: (text: string) => api.post<AsyncTask<CandidateProfile>>(`${base}/profile/import`, { text }),
  saveProfile: (profile: CandidateProfile) => api.put<CandidateProfile>(`${base}/profile`, {
    ...profile,
    expected_revision: profile.revision,
  }).then(normalizeProfile),
  createMaterial: (material: Omit<Material, 'id' | 'revision'>) =>
    api.post<Material>(`${base}/profile/materials`, materialPayload({ ...material, id: '', revision: 0 })).then(normalizedMaterial),
  updateMaterial: (material: Material) => api.patch<Material>(`${base}/profile/materials/${material.id}`, {
    ...materialPayload(material),
    expected_revision: material.revision,
  }).then(normalizedMaterial),
  deleteMaterial: (materialId: string, expectedRevision: number) =>
    api.delete<void>(`${base}/profile/materials/${materialId}?expected_revision=${expectedRevision}`),
  listJobs: () => api.get<Job[]>(`${base}/jobs`),
  createJob: (payload: Pick<Job, 'title' | 'company' | 'role' | 'jd_text'>) => api.post<Job>(`${base}/jobs`, payload),
  updateJob: (job: Job) => api.patch<Job>(`${base}/jobs/${job.id}`, {
    title: job.title,
    company: job.company,
    role: job.role,
    jd_text: job.jd_text,
    expected_revision: job.revision,
  }),
  analyzeJob: (jobId: string) => api.post<AsyncTask<JobAnalysis>>(`${base}/jobs/${jobId}/analysis`),
  getAnalysis: (jobId: string) => api.get<JobAnalysis>(`${base}/jobs/${jobId}/analysis`),
  generateStrategy: (jobId: string) => api.post<AsyncTask<ResumeStrategy>>(`${base}/jobs/${jobId}/strategy`),
  getStrategy: (strategyId: string) => api.get<ResumeStrategy>(`${base}/strategies/${strategyId}`),
  updateStrategy: (strategy: ResumeStrategy) => api.patch<ResumeStrategy>(`${base}/strategies/${strategy.id}`, {
    ...strategy,
    expected_revision: strategy.revision,
  }),
  confirmStrategy: (strategy: ResumeStrategy) => api.post<ResumeStrategy>(`${base}/strategies/${strategy.id}/confirm`, {
    expected_revision: strategy.revision,
  }),
  generateResume: (jobId: string, strategyId: string) => api.post<AsyncTask<ResumeDocument>>(`${base}/jobs/${jobId}/resumes`, {
    strategy_id: strategyId,
  }),
  getResume: (resumeId: string) => api.get<ResumeDocument>(`${base}/resumes/${resumeId}`),
  updateSection: (resumeId: string, section: ResumeSection) => api.patch<ResumeSection>(
    `${base}/resumes/${resumeId}/sections/${section.id}`,
    {
      title: section.title,
      visible: section.visible,
      locked: section.locked,
      block_ids: section.blocks.map((block) => block.id),
      expected_revision: section.revision,
    },
  ),
  updateBlock: (resumeId: string, block: ResumeBlock) => api.patch<ResumeBlock>(
    `${base}/resumes/${resumeId}/blocks/${block.id}`,
    {
      title: block.title,
      subtitle: block.subtitle,
      meta: block.meta,
      text: block.text,
      visible: block.visible,
      order: block.order,
      expected_revision: block.revision,
    },
  ),
  setBlockLock: (resumeId: string, block: ResumeBlock, locked: boolean) => api.put<ResumeBlock>(
    `${base}/resumes/${resumeId}/blocks/${block.id}/lock`,
    { locked, expected_revision: block.revision },
  ),
  rewriteBlock: (resumeId: string, blockId: string, payload: BlockRewriteRequest) =>
    api.post<AsyncTask<RewriteProposal>>(`${base}/resumes/${resumeId}/blocks/${blockId}/rewrite`, payload),
  task: <T>(taskId: string) => api.get<AsyncTask<T>>(`${base}/tasks/${taskId}`),
  versions: (resumeId: string) => api.get<ResumeVersion[]>(`${base}/resumes/${resumeId}/versions`),
  saveVersion: (resumeId: string, name: string, note?: string) =>
    api.post<ResumeVersion>(`${base}/resumes/${resumeId}/versions`, { name, note }),
  restoreVersion: (versionId: string) => api.post<ResumeDocument>(`${base}/versions/${versionId}/restore`),
  exportResume: (resumeId: string, formats: Array<'docx' | 'pdf'>) =>
    api.post<AsyncTask<ExportResult>>(`${base}/resumes/${resumeId}/exports`, { formats }),
  settings: () => api.get<WorkspaceSettings>(`${base}/settings`),
  updateSettings: (settings: WorkspaceSettings) => api.put<WorkspaceSettings>(`${base}/settings`, settings),
  openArtifact: (path: string) => api.post<{ opened: boolean }>(`${base}/artifacts/open`, { path }),
  openFolder: (path: string) => api.post<{ opened: boolean }>(`${base}/artifacts/open-folder`, { path }),
}
