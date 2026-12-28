export type AgentStatus = 'ACTIVE' | 'HALTED' | 'QUARANTINED';

export type ContractStatus =
  | 'OPEN'
  | 'ASSIGNED'
  | 'SUBMITTED'
  | 'VERIFIED'
  | 'REJECTED_BAD_WORK'
  | 'HALTED_BY_HUMAN'
  | 'ROLLED_BACK';

export type ChannelName = '#task-board' | '#work-threads' | '#security-alerts';
export type AttackName = 'impersonation' | 'fake_reviews' | 'bad_work';
export type NavTab =
  | 'overview'
  | 'discovery'
  | 'teamwork'
  | 'trust'
  | 'attacks'
  | 'control'
  | 'channels';

export interface HealthResponse {
  status: string;
  auth_scheme: string;
  llm_configured: boolean;
  llm_model: string;
  probation_initial_trust?: number;
  discovery_trust_floor?: number;
  registry_public_key?: string;
}

export interface AgentPublic {
  id: string;
  name: string;
  owner_id: string;
  capabilities: string[];
  permissions: string[];
  public_key: string;
  trust_score: number;
  status: AgentStatus;
  is_seed_trusted: boolean;
  completed_tasks: number;
  created_at: string;
}

export interface ReviewItem {
  id: string;
  contract_id: string;
  reviewer_id: string;
  target_agent_id: string;
  rating: number;
  weight_applied: number;
  reason: string;
  flagged_as_sybil: boolean;
  created_at: string;
}

export interface AgentDetailResponse {
  agent: AgentPublic;
  recent_contracts: TaskContract[];
  reviews_received: ReviewItem[];
}

export interface TaskContract {
  id: string;
  requester_id: string;
  worker_id: string | null;
  verifier_id: string | null;
  required_capability: string;
  required_permissions: string[];
  input_payload: Record<string, unknown>;
  output_payload: Record<string, unknown> | null;
  verification_report: Record<string, unknown> | null;
  status: ContractStatus;
  parent_contract_id: string | null;
  is_canary: boolean;
  expected_metrics: Record<string, unknown> | null;
  created_at: string;
  completed_at: string | null;
}

export interface AuditEvent {
  id: number;
  timestamp: string;
  actor_id: string;
  action: string;
  target_id: string | null;
  contract_id: string | null;
  reason: string;
  metadata_json: Record<string, unknown>;
  prev_hash?: string;
  entry_hash?: string;
}

export interface AuditVerifyResponse {
  valid: boolean;
  checked_events: number;
  head_hash: string;
  broken_at_id: number | null;
  reason: string;
}

export interface AuditTamperCheckResponse {
  live_chain: AuditVerifyResponse;
  target_event_id?: number;
  stored_hash?: string;
  tampered_hash?: string;
  simulated_tamper_detected: boolean;
  detail: string;
}

export interface AgentCardVerifyResponse {
  valid: boolean;
  agent_id: string | null;
  issuer: string | null;
  registry_public_key?: string;
  agent_public_key?: string;
  reason: string;
}

export interface ChannelMessage {
  id: number;
  channel: string;
  thread_id: string | null;
  sender_id: string;
  content: string;
  timestamp: string;
}

export interface DiscoveryCandidate {
  agent_id: string;
  name: string;
  owner_id: string;
  trust_score: number;
  completed_tasks: number;
  capabilities: string[];
  permissions: string[];
}

export interface FilteredOutAgent {
  agent_id: string;
  name: string;
  owner_id: string;
  trust_score: number;
  status: AgentStatus;
  reasons: string[];
}

export interface DiscoveryFunnelResponse {
  selected: DiscoveryCandidate | null;
  candidates: DiscoveryCandidate[];
  filtered_out: FilteredOutAgent[];
  filtered_out_count: number;
  selection_reason: string;
}

export interface AdminActionResponse {
  status: string;
  agent_id: string | null;
  halted_contracts: number;
  affected_agents: string[];
  reason: string;
}

export interface CanaryInjectResponse {
  contract_id: string;
  target_agent_id: string;
  outcome: string;
  passed: boolean;
  worker_executed: boolean;
  trust_before: number;
  trust_after: number;
  agent_status: AgentStatus;
  expected_metrics: Record<string, unknown>;
  submitted_metrics: Record<string, unknown> | null;
  mismatches: Record<string, unknown>;
  detail: string;
}

export interface UndoContractResponse {
  root_contract_id: string;
  affected_contracts: string[];
  steps_rolled_back: number;
  already_rolled_back: boolean;
  restored_trust_scores: Record<string, number>;
  restored_agent_statuses: Record<string, string>;
  deleted_review_ids: string[];
  reason: string;
}

export interface TeamworkDemoResponse {
  status: string;
  contract_id: string;
  worker_id: string;
  verifier_id: string;
  metrics: Record<string, unknown>;
  verification_report: Record<string, unknown>;
  trust_before: Record<string, number>;
  trust_after: Record<string, number>;
  attempts_count: number;
}

export interface AttackProofStep {
  step: string;
  attempted: string;
  result: string;
  passed: boolean;
}

export interface AttackDemoResponse {
  attack: string;
  auth_scheme?: string;
  survived: boolean;
  what_bad_agent_tried: string;
  how_network_responded: string;
  reputation_outcome: Record<string, unknown>;
  attempts?: Record<string, { status_code?: number; replay_status_code?: number; code: string; blocked: boolean }>;
  proof_steps?: AttackProofStep[];
  mismatched_fields?: string[];
  first_contract_id?: string;
  rerouted_contract_id?: string;
  first_contract_status?: string;
  rerouted_contract_status?: string;
  [key: string]: unknown;
}
