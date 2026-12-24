export type TaskStatus = 'created' | 'running' | 'completed' | 'failed' | 'stopped' | string;

export interface Task {
  run_id: string;
  status: TaskStatus;
  container_name?: string | null;
  container_id?: string | null;
  exit_code?: number | null;
  error?: string | null;
  workspace: string;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  chat_id?: string | null;
}

export interface Progress {
  run_id: string;
  status: TaskStatus;
  phase?: string;
  round_index?: number | null;
  progress_percent?: number | null;
  counts?: {
    proposal_count?: number;
    evaluated_round_count?: number;
    result_row_count?: number;
    successful_result_count?: number;
    failed_result_count?: number;
    feasible_result_count?: number;
    evaluation_point_count?: number;
    candidate_batch_count?: number;
  };
  cumulative?: {
    evaluation_point_count?: number;
    successful_count?: number;
    failed_count?: number;
    feasible_count?: number;
  };
  current_batch?: {
    round_index?: number;
    phase?: string | null;
    batch_kind?: string;
    evaluation_point_count?: number;
    successful_count?: number;
    failed_count?: number;
    feasible_count?: number;
  };
  current_evaluation?: {
    state?: string;
    candidate_id?: string;
    result_count?: number;
    successful_result_count?: number;
    failed_result_count?: number;
    feasible_result_count?: number;
    error?: string;
  };
  latest_proposal?: {
    round_index?: number;
    candidate_id?: string;
    reason?: string;
  };
  versions?: Record<string, string | number | null>;
  error?: string | null;
}

export interface TaskSpec {
  ready: boolean;
  original_input?: string;
  algorithm_task_id?: string;
  input_summary?: string;
  fixed_input?: Record<string, unknown>;
  candidate_parameters?: Array<Record<string, unknown> | string>;
  objective?: { rules?: unknown[] } & Record<string, unknown>;
  unresolved_items?: string[];
  parameter_validation?: {
    expected_count?: number | null;
    actual_count: number;
    missing_expected?: string[];
    passed: boolean;
    message: string;
  };
  constraint_validation?: {
    expected_metrics?: string[];
    actual_metrics?: string[];
    missing_expected?: string[];
    label_mismatches?: string[];
    passed: boolean;
    message: string;
  };
}

export interface ProposalResponse {
  items: Array<{
    sequence: number;
    round_index: number;
    candidate_id: string;
    reason?: string;
    flat_parameters?: Record<string, unknown>;
  }>;
  parameter_columns: string[];
}

export interface TabularResponse {
  columns: string[];
  rows: Array<{
    round_index?: number;
    phase?: string;
    candidate_id?: string;
    evaluation_id?: string;
    result_index?: number;
    values?: Record<string, unknown>;
  }>;
  total?: number;
}

export interface ResultResponse {
  ready: boolean;
  result?: {
    status?: string;
    summary?: { observation_count?: number; feasible_count?: number };
    stop?: { reason?: string };
  };
  columns: string[];
  feasible_rows: Array<{ candidate_id?: string; values?: Record<string, unknown> }>;
  result_accepted?: boolean;
  constraint_validation?: TaskSpec['constraint_validation'];
  ranking_rule?: string;
  recommended_solution?: {
    recommendation_id?: string;
    candidate_id?: string;
    evaluation_id?: string;
    result_index?: number;
    round_index?: number;
    values?: Record<string, unknown>;
    rank_score?: number | null;
    evaluator_passed?: boolean;
    constraints?: Array<{
      name?: string;
      metric?: string;
      threshold?: string;
      actual?: number | null;
      unit?: string | null;
      status: 'passed' | 'failed' | 'not_evaluated';
    }>;
  } | null;
}

export interface WorkspaceFile {
  path: string;
  name?: string;
  display_name?: string;
  category?: string;
  type?: string;
  size?: number;
  modified_at?: string;
  mtime?: string;
  is_dir?: boolean;
  pinned?: boolean;
  collapsed?: boolean;
}

export interface FileContent {
  run_id: string;
  path: string;
  size: number;
  updated_at?: string;
  type: 'json' | 'csv' | 'markdown' | 'text' | 'binary';
  too_large?: boolean;
  content?: unknown;
  columns?: string[];
  total_rows?: number;
  rows?: Array<Record<string, string>>;
  truncated?: boolean;
}

export interface RunData {
  progress?: Progress;
  spec?: TaskSpec;
  proposals?: ProposalResponse;
  candidatePoints?: TabularResponse;
  evaluations?: TabularResponse;
  result?: ResultResponse;
  files?: WorkspaceFile[];
  belief?: {
    content?: string;
    validation?: {
      passed: boolean;
      message: string;
      mismatched_fields?: string[];
    };
  };
}

export interface Health {
  status: 'ok' | 'degraded';
  docker: { reachable?: boolean; error?: string };
  image: { exists?: boolean; error?: string; id?: string; tags?: string[] };
  config_files: {
    env_exists?: boolean;
    env_path?: string;
    base_url_configured?: boolean;
    api_key_configured?: boolean;
    model_configured?: boolean;
    base_url?: string;
    config_exists?: boolean;
    config_path?: string;
  };
  evaluator: {
    reachable?: boolean;
    base_url?: string;
    error?: string;
    contract?: {
      compatible?: boolean;
      mismatched?: string[];
      expected?: { format?: string; version?: number; sha256?: string };
      actual?: { format?: string; version?: number; sha256?: string };
    };
    response?: {
      exe_exists?: boolean;
      exe_path?: string;
      status?: string;
      default_input_exists?: boolean;
      default_input_path?: string;
      max_grid_points?: number;
      max_concurrent_executions?: number;
      input_contract_format?: string;
      input_contract_version?: number;
      input_contract_sha256?: string;
      input_contract_error?: string;
    };
  };
}

export interface ModelSettings {
  model_type: string;
  vendor: string;
  model: string;
  base_url: string;
  temperature: number;
  api_key_configured: boolean;
  api_key_hint?: string | null;
}

export interface ModelSettingsUpdate extends Omit<ModelSettings, 'api_key_configured' | 'api_key_hint'> {
  api_key?: string;
}

export interface Phase2Step {
  name: string;
  status: string;
  started_at?: string;
  finished_at?: string | null;
  duration_s?: number | null;
  exit_code?: number | null;
  detail?: string;
}

export interface Phase2Health {
  reachable: boolean;
  base_url?: string;
  error?: string;
  response?: {
    status?: string;
    tools?: Record<string, boolean>;
    assets?: Record<string, string[]>;
    map_library_configured?: boolean;
  };
}

export interface Phase2Job {
  job_id: string;
  name?: string;
  status: string;
  created_at?: string;
  started_at?: string | null;
  finished_at?: string | null;
  current_step?: string | null;
  error?: string | null;
  report?: string | null;
  thermal_report?: string | null;
  geometry_mode?: string;
  steps?: Phase2Step[];
}

export interface ThermalSummary {
  numerically_converged?: boolean;
  engineering_accepted?: boolean;
  minimum_temperature_K?: number;
  maximum_temperature_K?: number;
  volume_average_temperature_K?: number;
  total_coolant_kg_s?: number;
  hotspot_xyz_mm?: number[];
}

export interface ChatMessage {
  message_id?: string;
  role: 'user' | 'assistant';
  content: string;
  timestamp?: string;
  mode?: 'general' | 'knowledge_qa' | 'turbine_design' | 'unsupported_professional_tool';
  kind?: 'message' | 'task' | 'phase2';
  run_id?: string;
  job_id?: string;
  status?: string;
  sources?: KnowledgeSource[];
  skill?: string;
}

export interface KnowledgeSource {
  citation_id?: string;
  document_id?: string;
  chunk_id?: string;
  title?: string;
  book_title?: string;
  chapter?: string;
  page?: string | number | null;
  relevance?: number | null;
  source?: string;
  content?: string;
  snippet?: string;
}

export type RetrievalMode = 'auto' | 'knowledge' | 'off';

export interface KnowledgeDocument {
  document_id: string;
  name: string;
  type: string;
  size: number;
  source?: string;
  collection?: string;
  status: 'pending' | 'processing' | 'indexed' | 'failed' | string;
  error?: string | null;
  chunk_count?: number;
  created_at?: string;
  updated_at?: string;
}

export interface Attachment {
  name: string;
  content?: string;
  content_type: string;
}

export interface AssistantResponse {
  mode: 'general' | 'knowledge_qa' | 'turbine_design' | 'unsupported_professional_tool';
  answer: string;
  chat_id?: string | null;
  title?: string | null;
  skill?: string | null;
  sources?: KnowledgeSource[];
  phase2_job_id?: string | null;
  phase2_run_id?: string | null;
}

export interface ChatSummary {
  chat_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  run_ids?: string[];
}

export interface ChatRecord extends ChatSummary {
  messages: ChatMessage[];
}
