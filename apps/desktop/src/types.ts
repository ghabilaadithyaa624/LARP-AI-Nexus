export type OperatingMode = 'MANUAL' | 'SUPERVISED' | 'RESEARCH' | 'MONITOR' | 'IMPROVEMENT'

export const OPERATING_MODES: readonly OperatingMode[] = [
  'MANUAL',
  'SUPERVISED',
  'RESEARCH',
  'MONITOR',
  'IMPROVEMENT',
] as const

export const NEXUS_AGENT_IDS = [
  'agent_athena',
  'agent_prometheus',
  'agent_hephaestus',
  'agent_argus',
  'agent_mnemos',
] as const

export type NexusAgentId = (typeof NEXUS_AGENT_IDS)[number]

export const FAILURE_TAXONOMY_CLASSES = [
  'MODEL_CAPABILITY_FAILURE',
  'CONTEXT_EXHAUSTION',
  'TRUNCATED_GENERATION',
  'INVALID_STRUCTURED_OUTPUT',
  'INCORRECT_ROUTING',
  'INCORRECT_TASK_DELEGATION',
  'MISSING_ARTIFACTS',
  'INADEQUATE_TESTS',
  'APPLICATION_DEFECTS',
  'INFRASTRUCTURE_FAILURE',
  'PERMISSION_FAILURE',
  'RESOURCE_EXHAUSTION',
  'VERIFICATION_DEFECTS',
  'KNOWLEDGE_RETRIEVAL_FAILURE',
] as const

export const BRAIN_FOLDERS = [
  '00_Intelligence_Council',
  '10_Agents',
  '20_Research_Experiments',
  '30_Model_Evaluations',
  '40_Corporation_Investigations',
  '50_Verified_Solutions',
  '60_Engineering_Skills',
  '70_Training_Datasets',
  '80_Improvement_Proposals',
  '90_Decisions_And_Approvals',
  '_system',
] as const

export const BRAIN_LIFECYCLE_STATES = [
  'Candidate',
  'Review required',
  'Verified',
  'Approved',
  'Disputed',
  'Superseded',
  'Rejected',
] as const

export const PROPOSAL_PIPELINE_STAGES = [
  '01_EVIDENCE_COLLECTED',
  '02_PROBLEM_DEFINED',
  '03_HYPOTHESIS_FORMULATED',
  '04_MINIMAL_DIFF_DESIGNED',
  '05_ISOLATED_WORKTREE_CREATED',
  '06_TESTS_EXECUTED',
  '07_ARGUS_INDEPENDENT_AUDIT',
  '08_SECURITY_REVIEW_PASSED',
  '09_PERF_COMPARED',
  '10_ROLLBACK_VERIFIED',
  '11_FOUNDER_APPROVAL',
  '12_STAGED_EXPORT_PACKAGE',
] as const

export type PageId =
  | 'command'
  | 'council'
  | 'bridge'
  | 'research'
  | 'arena'
  | 'failures'
  | 'skills'
  | 'brain'
  | 'training'
  | 'proposals'
  | 'operations'
  | 'security'
  | 'hardware'
  | 'settings'

export interface Connection {
  base_url: string
  token: string
}

export interface NexusSettings {
  external_network: boolean
  theme: 'dark' | 'light' | string
  ram_warning: number
  vram_warning: number
  ollama_port: number
  embedding_model: string
  ollama_cpu: boolean
  local_port: number
  compatible_url: string
  monitor_interval_sec: number
  default_token_budget: number
  allow_experimental_models: boolean
  cooperative_lease_enabled: boolean
  corp_repo_dir?: string
  corp_data_dir?: string
  [key: string]: unknown
}

export interface GpuDevice {
  name: string
  driver: string
  percent: number | null
  used_bytes: number | null
  total_bytes: number | null
  temperature_c: number | null
}

export interface ComputeProcessItem {
  pid: number
  name: string
  role: string
  rss_mb: number
  status: string
}

export interface ComputeProcesses {
  larp_backend_active: boolean
  larp_backend_pids: number[]
  larp_backend_rss_mb: number
  ollama_active: boolean
  ollama_runner_active: boolean
  ollama_pids: number[]
  ollama_rss_mb: number
  nexus_backend_pids: number[]
  items: ComputeProcessItem[]
}

export interface Hardware {
  timestamp: string
  platform: string
  architecture: string
  uptime_seconds: number
  cpu: {
    percent: number | null
    logical_cores: number | null
    physical_cores?: number | null
  }
  ram: {
    percent: number
    used_bytes: number
    total_bytes: number
    available_bytes?: number
  }
  disk: {
    percent: number
    used_bytes: number
    total_bytes: number
    free_bytes?: number
  }
  gpus: GpuDevice[]
  processes?: ComputeProcesses
}

export interface TelemetrySample {
  timestamp: string
  cpu: number | null
  ram: number
  gpu: number | null
  vram: number | null
  disk: number
}

export interface ActivityEntry {
  id: number
  kind: string
  summary: string
  created_at: string
}

export interface OllamaActiveModel {
  name: string
  size_vram?: number | null
  size?: number | null
}

export interface OllamaStatus {
  online: boolean
  active: OllamaActiveModel[]
  endpoint?: string
}

export interface DashboardData {
  hardware: Hardware
  activity: ActivityEntry[]
  settings: NexusSettings
  version: string
  ollama: OllamaStatus
  active_turns?: number
  operating_state?: OperatingState
}

export interface OperatingState {
  id?: string
  mode: OperatingMode
  paused: boolean | number
  emergency_stop: boolean | number
  emergency_reason: string
  monitor_interval_sec: number
  default_token_budget: number
  updated_at?: string
}

export interface NexusAgent {
  id: string
  callsign: string
  title: string
  authority: string
  responsibilities: string[]
  responsibilities_json?: string
  charter: string
  tier: string
  allowed_permissions: string[]
  allowed_permissions_json?: string
  operational_state: string
  current_node_id: string | null
  assigned_model_id: string | null
  tasks_completed: number
  tasks_failed: number
  updated_at?: string
}

export interface MissionSummary {
  id: string
  mission_code: string
  title: string
  objective: string
  mode: OperatingMode
  status: string
  token_budget: number
  tokens_used: number
  cancel_requested?: number | boolean
  pause_requested?: number | boolean
  final_decision_id?: string
  summary: string
  error_detail: string
  created_at: string
  updated_at: string
}

export interface MissionNode {
  id: string
  mission_id: string
  node_key: string
  title: string
  description: string
  agent_id: string
  task_type: string
  status: string
  revision_count: number
  max_revisions: number
  dependencies?: string[]
  dependencies_json?: string
  output_summary: string
  evidence_refs?: string[]
  evidence_refs_json?: string
  assigned_model_id: string
  tokens_used: number
  error_detail: string
  created_at?: string
  updated_at?: string
}

export interface MissionEdge {
  id: string
  mission_id: string
  from_node_id: string
  to_node_id: string
  edge_type: string
}

export interface MissionCheckpoint {
  id: string
  mission_id: string
  node_id: string | null
  seq: number
  status: string
  state_json?: string
  state?: Record<string, unknown>
  created_at: string
}

export interface MissionDetail extends MissionSummary {
  nodes: MissionNode[]
  edges: MissionEdge[]
  checkpoints?: MissionCheckpoint[]
  messages?: CouncilMessage[]
  disagreements?: AgentDisagreement[]
  decisions?: CouncilDecision[]
}

export interface CouncilMessage {
  id: string
  mission_id: string | null
  node_id: string | null
  sender_id: string
  recipient_id: string
  msg_type: string
  summary: string
  evidence_refs?: string[]
  evidence_refs_json?: string
  payload?: Record<string, unknown>
  payload_json?: string
  created_at: string
}

export interface AgentDisagreement {
  id: string
  mission_id: string | null
  node_id: string | null
  challenger_agent_id: string
  target_agent_id: string
  claim_disputed: string
  evidence_basis: string
  resolution_status: string
  resolved_by: string
  resolution_summary: string
  created_at: string
  resolved_at: string
}

export interface CouncilDecision {
  id: string
  mission_id: string | null
  decision_code: string
  title: string
  problem_statement: string
  evidence_refs?: string[]
  evidence_refs_json?: string
  alternatives?: string[]
  alternatives_json?: string
  dissent_summary: string
  selected_option: string
  rationale: string
  requires_founder_approval: boolean | number
  approval_id: string
  decided_by: string
  created_at: string
}

export interface BridgeDiscovery {
  repo_path?: string
  data_dir?: string
  corp_db_path?: string
  corp_db_exists?: boolean
  db_exists?: boolean
  brain_dir?: string
  corp_brain_dir?: string
  corp_training_env_dir?: string
  repo_exists?: boolean
  brain_exists?: boolean
  training_env_exists?: boolean
  training_env_python_exists?: boolean
  read_only?: boolean
  git_head?: string
  git_branch?: string
  git_dirty?: boolean | number
  git_changed_files?: number
  installed_exe?: {
    exists: boolean
    path: string
    size_bytes: number
    mtime_utc: string
  }
  installed_exe_path?: string
  installed_version?: string
  readme_version?: string
  corp_db_user_version?: number
  counts?: {
    projects?: number
    model_versions?: number
    model_eval_runs?: number
    adaptive_failure_events?: number
    engineering_skills?: number
    training_datasets?: number
    training_jobs?: number
  }
  project_count?: number
  model_count?: number
  eval_count?: number
  brain_note_count?: number
  temp_artifacts?: string[]
  connected?: boolean
  [key: string]: unknown
}

export interface CorpImportedProject {
  id: string
  corp_project_id: string
  slug: string
  name: string
  objective: string
  status: string
  execution_profile: string
  tokens_used: number
  task_count: number
  failed_task_count: number
  final_summary: string
  error_detail: string
  imported_at: string
}

export interface CorpImportedEval {
  id: string
  corp_eval_id: string
  source_table: string
  model_ref: string
  model_role: string
  suite_version: string
  composite_score: number
  code_pass_rate: number
  test_pass_rate: number
  avg_latency_ms: number
  tokens_per_sec: number | null
  imported_at: string
}

export interface BridgeStatusResponse {
  discovery?: BridgeDiscovery
  status?: BridgeDiscovery
  latest_snapshot?: Record<string, unknown> | null
  imported_projects?: CorpImportedProject[]
  projects?: CorpImportedProject[]
  imported_evals?: CorpImportedEval[]
  evals?: CorpImportedEval[]
  imported_models?: Record<string, unknown>[]
  models?: Record<string, unknown>[]
  [key: string]: unknown
}

export interface ResearchExperiment {
  id: string
  title: string
  hypothesis: string
  sources?: string[]
  sources_json?: string
  assumptions?: string[]
  assumptions_json?: string
  limitations?: string[]
  limitations_json?: string
  baseline_code: string
  candidate_code: string
  baseline_passed: boolean | number
  candidate_passed: boolean | number
  baseline_output: string
  candidate_output: string
  verified_by_argus: boolean | number
  status: string
  created_by: string
  created_at: string
}

export interface ModelRegistryEntry {
  id: string
  provider: string
  model_name: string
  family: string
  parameter_size: string
  quantization: string
  disk_bytes: number
  max_context_tokens: number
  is_embedding: boolean | number
  is_vision: boolean | number
  is_thinking: boolean | number
  is_experimental: boolean | number
  license_name: string
  license_class: string
  commercial_authorized: boolean | number
  available: boolean | number
  capabilities?: string[]
  capabilities_json?: string
  arena_composite_score: number
  reasoning_score: number
  coding_score: number
  auditing_score: number
  planning_score: number
  admin_score: number
  avg_tokens_per_sec: number
  avg_latency_ms: number
  peak_vram_mb: number
  peak_ram_mb: number
  failure_rate: number
  last_discovered_at?: string
}

export interface ArenaSuite {
  id: string
  version: string
  title: string
  description: string
  suite_sha256: string
  is_frozen: boolean | number
  exposed_count: number
  tasks?: unknown[]
  tasks_json?: string
  task_count?: number
}

export interface ArenaRun {
  id: string
  suite_id: string
  model_name: string
  status: string
  task_count: number
  passed_count: number
  first_attempt_passes: number
  test_pass_rate: number
  composite_score: number
  total_prompt_tokens: number
  total_eval_tokens: number
  avg_tokens_per_sec: number
  avg_latency_ms: number
  peak_ram_mb: number
  peak_vram_mb: number
  total_wall_ms: number
  failure_frequency: number
  capability_scores?: Record<string, number>
  capability_scores_json?: string
  contaminated: boolean | number
  leakage_notes: string
  created_at: string
}

export interface RoutingPolicy {
  id: string
  role_profile: string
  preferred_model_name: string
  supervisor_model_name: string
  min_context: number
  allow_experimental: boolean | number
  updated_at?: string
}

export interface CorpRoutingRecommendation {
  corp_role?: string
  title?: string
  nexus_role_profile?: string
  role?: string
  role_profile?: string
  recommended_model?: string | null
  model_name?: string
  supervisor_model?: string
  selection_basis?: string
  score?: number
  composite_score?: number
  rationale?: string
  reason?: string
  advisory_only?: boolean
  [key: string]: unknown
}

export interface FailureInvestigation {
  id: string
  source_project_id: string
  source_project_name: string
  failure_classes?: string[]
  failure_classes_json?: string
  primary_class: string
  strategy: string
  reproduced_in_sandbox: boolean | number
  repro_summary: string
  root_cause: string
  verification_status: string
  proposal_id: string
  lesson_note_id: string
  evidence?: Record<string, unknown>
  evidence_json?: string
  created_at: string
}

export interface EngineeringSkill {
  id: string
  category: string
  title: string
  version: string
  description: string
  preconditions?: string[]
  preconditions_json?: string
  required_permissions?: string[]
  required_permissions_json?: string
  input_contract?: Record<string, unknown>
  input_contract_json?: string
  output_contract?: Record<string, unknown>
  output_contract_json?: string
  executable_procedure: string
  verification_method: string
  verification_script: string
  provenance: string
  known_limitations?: string[]
  known_limitations_json?: string
  performance_history?: unknown[]
  performance_history_json?: string
  argus_status: string
  recommended_to_corp: boolean | number
  updated_at: string
}

export interface BrainNote {
  id: string
  folder: string
  slug: string
  rel_path: string
  title: string
  lifecycle_state: string
  source_provenance: string
  modifies_model_weights: boolean | number
  links?: string[]
  links_json?: string
  metadata?: Record<string, unknown>
  metadata_json?: string
  content_sha256: string
  embedding_model: string
  content_excerpt: string
  content?: string
  score?: number
  created_at: string
  updated_at: string
}

export interface TrainingGapAnalysis {
  id: string
  target_model: string
  arena_run_id: string
  weak_capabilities?: string[] | Record<string, unknown>[]
  weak_capabilities_json?: string
  failure_patterns?: string[] | Record<string, unknown>[]
  failure_patterns_json?: string
  recommended_method: string
  recommended_dataset_size: number
  summary: string
  created_at: string
}

export interface TrainingDataset {
  id: string
  name: string
  purpose: string
  classification: string
  example_count: number
  pii_scan_clean: boolean | number
  validation_passed: boolean | number
  dataset_sha256: string
  local_path: string
  train_path: string
  val_path: string
  metadata?: Record<string, unknown>
  metadata_json?: string
  created_at: string
}

export interface TrainingCapabilities {
  gpu_detected?: boolean
  cuda_available?: boolean
  gpu_name?: string
  vram_total_mb?: number
  vram_free_mb?: number
  vram_mb?: number
  local_training_ready?: boolean
  corp_training_env_readonly?: {
    path?: string
    python_exists?: boolean
    packages?: Record<string, boolean>
    torch_cuda_available?: boolean
  }
  corp_training_env_found?: boolean
  corp_training_env_path?: string
  corp_training_env_read_only?: boolean
  colab_cli_available?: boolean
  colab_cli_path?: string
  colab_eligible?: boolean
  external_network_allowed?: boolean
  free_disk_gb?: number
  supported_methods?: string[]
  reason?: string
  [key: string]: unknown
}

export interface TrainingJob {
  id: string
  experiment_name: string
  dataset_id: string
  base_model: string
  method: string
  execution_target: string
  requested_by: string
  approval_id: string
  config?: Record<string, unknown>
  config_json?: string
  estimated_resources?: Record<string, unknown>
  estimated_resources_json?: string
  status: string
  adapter_dir: string
  adapter_sha256: string
  metrics?: Record<string, unknown>
  metrics_json?: string
  error_detail: string
  created_at: string
  updated_at: string
}

export interface ImprovementProposal {
  id: string
  proposer_agent_id: string
  reviewer_agent_id: string
  title: string
  source_version: string
  source_commit: string
  problem_statement: string
  evidence?: string[]
  evidence_json?: string
  affected_files?: string[]
  affected_files_json?: string
  proposed_diff: string
  candidate_edits?: Record<string, unknown>
  candidate_edits_json?: string
  expected_benefits: string
  regression_risks: string
  security_implications: string
  security_review?: Record<string, unknown>
  security_review_json?: string
  test_results?: Record<string, unknown>
  test_results_json?: string
  perf_comparison?: Record<string, unknown>
  perf_comparison_json?: string
  installation_instructions: string
  rollback_instructions: string
  worktree_path: string
  approval_id: string
  export_package_path: string
  status: string
  created_at: string
  updated_at: string
}

export interface MonitorTick {
  id: number
  mode: string
  ollama_online: boolean | number
  external_inference_active: boolean | number
  corp_status: string
  ram_percent: number | null
  vram_percent: number | null
  findings_count: number
  actions_taken?: string[]
  actions_taken_json?: string
  summary: string
  created_at: string
}

export interface NexusEvent {
  id: number
  mission_id: string | null
  node_id: string | null
  event_type: string
  actor: string
  summary: string
  detail?: Record<string, unknown>
  detail_json?: string
  created_at: string
}

export interface OperationsSnapshot {
  operating_state?: OperatingState
  state?: OperatingState
  monitor_ticks?: MonitorTick[]
  ticks?: MonitorTick[]
  events?: NexusEvent[]
  checkpoints?: MissionCheckpoint[]
  missions?: MissionSummary[]
  [key: string]: unknown
}

export interface ApprovalRequest {
  id: string
  requested_by: string
  action_type: string
  title: string
  description: string
  payload?: Record<string, unknown>
  payload_json?: string
  payload_sha256: string
  mission_id: string
  status: string
  decision_note: string
  decided_by: string
  consumed: boolean | number
  nonce?: string
  approval_nonce?: string
  created_at: string
  decided_at: string
}

export interface PermissionPolicy {
  agent_id: string
  permission: string
  granted: boolean | number
  revoked_reason?: string
  updated_at?: string
}

export interface AuditEntry {
  seq: number
  event_id: string
  actor: string
  category: string
  action: string
  target_ref: string
  detail?: Record<string, unknown>
  detail_json?: string
  prev_hash: string
  entry_hash: string
  created_at: string
}

export interface AuditChainReport {
  valid: boolean
  total_entries?: number
  checked?: number
  broken_seq?: number | null
  reason?: string
  entries?: AuditEntry[]
  items?: AuditEntry[]
  [key: string]: unknown
}

export interface ComputeLease {
  id: string
  holder_app: string
  holder_pid: number
  model_name: string
  workload_kind: string
  vram_reserved_mb: number
  ram_reserved_mb: number
  status: string
  acquired_at: string
  expires_at: string
  released_at: string
}

export interface GovernorSnapshot {
  emergency_stop?: boolean
  emergency_reason?: string
  resident_models?: string[]
  active_lease?: ComputeLease | null
  leases?: ComputeLease[]
  lease_file_path?: string
  external_inference?: {
    external_active?: boolean
    larp_backend_active?: boolean
    ollama_runner_active?: boolean
    lease_conflict?: boolean
    lease?: Record<string, unknown> | null
    reason?: string
    [key: string]: unknown
  }
  resources?: Record<string, unknown>
  [key: string]: unknown
}

export interface OverviewSnapshot {
  operating_state?: OperatingState
  mode?: OperatingMode
  emergency_stop?: boolean
  agents?: NexusAgent[]
  bridge?: BridgeDiscovery
  active_missions?: number
  total_missions?: number
  investigations_count?: number
  pending_approvals?: number
  verified_experiments?: number
  verified_skills?: number
  resident_models?: string[]
  counters?: Record<string, number>
  missions?: MissionSummary[]
  governor?: GovernorSnapshot
  hardware?: Hardware
  ollama?: OllamaStatus
  [key: string]: unknown
}
