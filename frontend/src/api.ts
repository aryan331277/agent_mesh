import type {
  AdminActionResponse,
  AgentCardVerifyResponse,
  AgentDetailResponse,
  AgentPublic,
  AttackDemoResponse,
  AttackName,
  AuditEvent,
  AuditTamperCheckResponse,
  AuditVerifyResponse,
  CanaryInjectResponse,
  ChannelMessage,
  DiscoveryFunnelResponse,
  HealthResponse,
  ReviewItem,
  TaskContract,
  TeamworkDemoResponse,
  UndoContractResponse,
} from './types';

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '/api';

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(init?.headers ?? {}),
      },
    });
  } catch {
    throw new ApiError(
      0,
      'NETWORK_UNREACHABLE',
      'Cannot reach the FastAPI backend at http://localhost:8000. Start it with uvicorn backend.main:app --reload.',
    );
  }

  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }

  if (!response.ok) {
    const detail = (parsed as { detail?: { code?: string; message?: string } | string } | null)?.detail;
    if (typeof detail === 'object' && detail !== null) {
      throw new ApiError(
        response.status,
        detail.code ?? `HTTP_${response.status}`,
        detail.message ?? detail.code ?? `Request failed (${response.status})`,
      );
    }
    throw new ApiError(
      response.status,
      `HTTP_${response.status}`,
      typeof detail === 'string' ? detail : `Request failed (${response.status})`,
    );
  }

  return parsed as T;
}

export const api = {
  getHealth: () => request<HealthResponse>('/health'),
  getAgents: () => request<AgentPublic[]>('/agents'),
  getAgentDetail: (agentId: string) =>
    request<AgentDetailResponse>(`/agents/${encodeURIComponent(agentId)}`),
  getContracts: () => request<TaskContract[]>('/contracts?limit=150'),
  getReviews: () => request<ReviewItem[]>('/reviews?limit=300'),
  getAudit: () => request<AuditEvent[]>('/audit?limit=300'),
  verifyAuditChain: () => request<AuditVerifyResponse>('/audit/verify'),
  simulateAuditTamperCheck: () =>
    request<AuditTamperCheckResponse>('/demo/audit/tamper-check', { method: 'POST' }),
  getAgentCard: (agentId: string) =>
    request<Record<string, unknown>>(`/agents/${encodeURIComponent(agentId)}/card`),
  verifyAgentCard: (agentId: string) =>
    request<AgentCardVerifyResponse>(`/agents/${encodeURIComponent(agentId)}/card/verify`),
  getChannels: () => request<ChannelMessage[]>('/channels?limit=400'),

  runDiscovery: (params: {
    required_capability: string;
    required_permissions: string[];
    min_trust: number;
    exclude_agents: string[];
  }) =>
    request<DiscoveryFunnelResponse>('/demo/discover', {
      method: 'POST',
      body: JSON.stringify(params),
    }),

  runTeamwork: (params?: {
    anomaly_threshold?: number;
    amount_column?: string;
    goal?: string;
    worker_id?: string;
    verifier_id?: string;
  }) =>
    request<TeamworkDemoResponse>('/demo/run-teamwork', {
      method: 'POST',
      body: JSON.stringify(params ?? {}),
    }),

  parseAgentSpec: (prompt: string) =>
    request<{
      agents: Array<{
        id: string;
        name: string;
        owner_id: string;
        capabilities: string[];
        permissions: string[];
        initial_trust: number;
        behavior: 'honest' | 'cheater';
        summary: string;
      }>;
      reasoning_mode: string;
      model: string;
      denied_notes: string[];
      latency_ms: number;
    }>('/demo/parse-agent-spec', {
      method: 'POST',
      body: JSON.stringify({ prompt }),
    }),

  createCustomAgent: (payload: {
    id?: string;
    name: string;
    owner_id: string;
    capabilities: string[];
    permissions: string[];
    initial_trust: number;
    behavior: 'honest' | 'cheater';
  }) =>
    request<{ agent: AgentPublic; behavior: string; auth_scheme: string }>(
      '/demo/agents/create',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    ),
  runAttack: (name: AttackName, rerun = true) =>
    request<AttackDemoResponse>(`/demo/attacks/${name}?rerun=${rerun ? 'true' : 'false'}`, {
      method: 'POST',
    }),
  resetDemo: () =>
    request<{ status: string; agents: AgentPublic[] }>('/demo/reset', { method: 'POST' }),

  injectCanary: (targetAgentId?: string) =>
    request<CanaryInjectResponse>('/admin/canary/inject', {
      method: 'POST',
      body: JSON.stringify({
        target_agent_id: targetAgentId ?? null,
        reason: 'Proactive canary trust audit triggered from AgentMesh.',
      }),
    }),

  testCanaryOnCheater: () =>
    request<CanaryInjectResponse>('/demo/canary-test-cheater', { method: 'POST' }),

  haltAgent: (agentId: string, reason = 'Operator paused agent from human control plane.') =>
    request<AdminActionResponse>(`/admin/agents/${encodeURIComponent(agentId)}/halt`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),

  resumeAgent: (agentId: string, reason = 'Operator resumed agent from human control plane.') =>
    request<AdminActionResponse>(`/admin/agents/${encodeURIComponent(agentId)}/resume`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),

  haltAll: (reason = 'Emergency halt-all triggered from AgentMesh header.') =>
    request<AdminActionResponse>('/admin/halt-all', {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),

  setAgentTrust: (agentId: string, trustScore: number, reason: string) =>
    request<{
      agent_id: string;
      trust_before: number;
      trust_after: number;
      delta: number;
      below_discovery_floor: boolean;
      reason: string;
    }>(`/admin/agents/${encodeURIComponent(agentId)}/trust`, {
      method: 'POST',
      body: JSON.stringify({ trust_score: trustScore, reason }),
    }),

  postChannelMessage: (channel: string, content: string, threadId?: string) =>
    request<ChannelMessage>('/channels/message', {
      method: 'POST',
      body: JSON.stringify({ channel, content, thread_id: threadId ?? null }),
    }),

  undoContract: (contractId: string, reason = 'Cascading Saga Undo triggered by human operator.') =>
    request<UndoContractResponse>(`/admin/contracts/${encodeURIComponent(contractId)}/undo`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
};
