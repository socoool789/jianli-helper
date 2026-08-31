export type MaterialType = 'basic' | 'education' | 'work' | 'project' | 'skill' | 'achievement' | 'other'

export type RewriteMode =
  | 'concise'
  | 'detailed'
  | 'technical'
  | 'business'
  | 'results'
  | 'alternative'
  | 'custom'

export interface ApiErrorShape {
  code: string
  message: string
  action?: string
}

export interface SystemStatus {
  available: boolean
  version?: string
  auth_status?: string
  error?: ApiErrorShape
}

export interface BasicInfo {
  name?: string
  phone?: string
  email?: string
  location?: string
  links?: Array<{ label: string; value: string }>
}

export interface Material {
  id: string
  type: MaterialType
  title: string
  subtitle?: string
  organization?: string
  role?: string
  start_date?: string
  end_date?: string
  content?: string
  facts: string[]
  technologies: string[]
  selected: boolean
  revision: number
}

export interface CandidateProfile {
  id: string
  basic_info: BasicInfo
  materials: Material[]
  revision: number
  updated_at?: string
}

export interface Job {
  id: string
  title: string
  company?: string
  role?: string
  jd_text: string
  revision: number
  analysis_id?: string
  strategy_id?: string
  resume_id?: string
  created_at?: string
  updated_at?: string
}

export interface WeightedCompetency {
  name: string
  weight: number
  matched: boolean
  evidence_material_ids?: string[]
}

export interface JobAnalysis {
  id: string
  job_id: string
  target_role?: string
  core_requirements: string[]
  preferred_requirements: string[]
  keywords: string[]
  business_domain?: string
  experience_requirement?: string
  implicit_requirements: string[]
  competencies: WeightedCompetency[]
  matched_experiences: Array<{ material_id: string; reason: string }>
  gaps: string[]
  revision: number
}

export interface StrategyPriority {
  material_id: string
  label: string
  priority: number
  emphasis?: string
  included: boolean
}

export interface ResumeStrategy {
  id: string
  job_id: string
  focus: string
  summary?: string
  project_priorities: StrategyPriority[]
  skill_priorities: string[]
  work_focus: string[]
  keywords_to_include: string[]
  content_to_deemphasize: string[]
  section_order: string[]
  target_pages: number
  notes?: string
  confirmed: boolean
  revision: number
}

export type ResumeBlockType = 'summary' | 'skill' | 'experience' | 'project' | 'education' | 'bullet' | 'text'

export interface ResumeBlock {
  id: string
  type: ResumeBlockType
  title?: string
  subtitle?: string
  meta?: string
  text: string
  visible: boolean
  locked: boolean
  order: number
  source_material_ids: string[]
  revision: number
}

export interface ResumeSection {
  id: string
  type: string
  title: string
  visible: boolean
  locked?: boolean
  order: number
  blocks: ResumeBlock[]
  revision: number
}

export interface ResumeDocument {
  id: string
  job_id: string
  title: string
  target_company?: string
  target_role?: string
  sections: ResumeSection[]
  revision: number
  current_version_id?: string
  updated_at?: string
}

export interface ResumeVersion {
  id: string
  resume_id: string
  name: string
  note?: string
  created_at: string
  revision: number
  is_current?: boolean
}

export interface RewriteProposal {
  task_id: string
  block_id: string
  original_text: string
  proposed_text: string
  source_material_ids: string[]
  base_revision: number
  rationale?: string
}

export type TaskState = 'queued' | 'pending' | 'running' | 'completed' | 'succeeded' | 'failed' | 'cancelled'

export interface AsyncTask<T = unknown> {
  id?: string
  task_id: string
  type?: string
  state: TaskState
  progress: number
  message?: string
  status_message?: string
  result?: T
  error?: ApiErrorShape
}

export interface Artifact {
  kind: 'docx' | 'pdf'
  path: string
  filename?: string
}

export interface ExportResult {
  artifacts: Artifact[]
  warnings?: string[]
}

export const DEFAULT_OUTPUT_DIR = 'outputs'
export const DEFAULT_TARGET_PAGES = 1
export const DEFAULT_PREVIEW_SCALE = 0.72
export const MIN_PREVIEW_SCALE = 0.45
export const MAX_PREVIEW_SCALE = 0.82

export interface WorkspaceSettings {
  output_dir: string
  target_pages: number
  preview_scale: number
}

export interface BlockRewriteRequest {
  mode: RewriteMode
  instruction?: string
  base_revision: number
}
