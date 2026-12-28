import {
  ArrowUpRight,
  Bug,
  Loader2,
  OctagonX,
  Pause,
  Play,
  Plus,
  Radar,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Undo2,
  UserPlus,
} from 'lucide-react';
import { useMemo, useState } from 'react';
import type {
  AgentPublic,
  AuditEvent,
  AuditTamperCheckResponse,
  AuditVerifyResponse,
  CanaryInjectResponse,
  TaskContract,
} from '../types';
import { AgentAvatar, StatusBadge, formatTime, shortId } from './ui';

type AuditFilter = 'ALL' | 'AUTH' | 'DISCOVERY' | 'TRUST' | 'CANARY' | 'HUMAN';

const FILTER_REGEX: Record<Exclude<AuditFilter, 'ALL'>, RegExp> = {
  AUTH: /AUTH_FAILED|REPLAY|IDENTITY_MISMATCH|ACCESS_BLOCKED|AGENT_REGISTERED/i,
  DISCOVERY: /DISCOVER/i,
  TRUST: /REVIEW|SYBIL|COLLUSION|SLASH|TASK_VERIFIED|REJECTED_BAD_WORK/i,
  CANARY: /CANARY/i,
  HUMAN: /KILL_SWITCH|RESUMED|UNDO/i,
};

const ALL_CAPS = [
  'task_orchestration',
  'partner_discovery',
  'data_analysis',
  'csv_audit',
  'data_verification',
  'audit_review',
];
const ALL_PERMS = [
  'create:task',
  'discover:agents',
  'read:dataset',
  'submit:report',
  'verify:report',
];

interface DraftAgentSpec {
  id: string;
  name: string;
  owner_id: string;
  capabilities: string[];
  permissions: string[];
  initial_trust: number;
  behavior: 'honest' | 'cheater';
  summary: string;
}

export function ControlView({
  agents,
  contracts,
  auditEvents,
  auditVerify,
  tamperCheck,
  latestCanary,
  busyAction,
  onToggleAgentStatus,
  onSetAgentTrust,
  onCreateAgent,
  onParseAgentSpec,
  onHaltAll,
  onInjectCanary,
  onTestCanaryCheater,
  onTestAuditTamper,
  onUndoContract,
  onSelectAgent,
}: {
  agents: AgentPublic[];
  contracts: TaskContract[];
  auditEvents: AuditEvent[];
  auditVerify: AuditVerifyResponse | null;
  tamperCheck: AuditTamperCheckResponse | null;
  latestCanary: CanaryInjectResponse | null;
  busyAction: string | null;
  onToggleAgentStatus: (agent: AgentPublic) => void;
  onSetAgentTrust: (agentId: string, score: number, reason: string) => void;
  onCreateAgent: (spec: Omit<DraftAgentSpec, 'id' | 'summary'> & { id?: string }) => Promise<void>;
  onParseAgentSpec: (prompt: string) => Promise<{
    agents: DraftAgentSpec[];
    reasoning_mode: string;
    model: string;
    denied_notes: string[];
    latency_ms: number;
  }>;
  onHaltAll: () => void;
  onInjectCanary: (targetAgentId?: string) => void;
  onTestCanaryCheater: () => void;
  onTestAuditTamper: () => void;
  onUndoContract: (contractId: string) => void;
  onSelectAgent: (id: string) => void;
}) {
  const [canaryTarget, setCanaryTarget] = useState<string>('');
  const [auditFilter, setAuditFilter] = useState<AuditFilter>('ALL');
  const [trustEdits, setTrustEdits] = useState<Record<string, number>>({});
  const [trustReason, setTrustReason] = useState('Operator trust calibration');

  // Custom Agent Designer state
  const [specPrompt, setSpecPrompt] = useState('');
  const [draftAgents, setDraftAgents] = useState<DraftAgentSpec[]>([]);
  const [deniedNotes, setDeniedNotes] = useState<string[]>([]);
  const [parseMeta, setParseMeta] = useState<{ mode: string; model: string; ms: number } | null>(null);
  const [parsing, setParsing] = useState(false);

  const activeWorkers = agents.filter(
    (a) => a.status === 'ACTIVE' && a.capabilities.includes('data_analysis'),
  );

  const filteredAudit = useMemo(() => {
    if (auditFilter === 'ALL') return auditEvents;
    return auditEvents.filter((e) => FILTER_REGEX[auditFilter].test(e.action));
  }, [auditEvents, auditFilter]);

  const handleParsePrompt = async () => {
    if (!specPrompt.trim()) return;
    setParsing(true);
    try {
      const res = await onParseAgentSpec(specPrompt.trim());
      setDraftAgents(res.agents);
      setDeniedNotes(res.denied_notes);
      setParseMeta({ mode: res.reasoning_mode, model: res.model, ms: res.latency_ms });
    } finally {
      setParsing(false);
    }
  };

  const addBlankDraft = () => {
    setDraftAgents((prev) => [
      ...prev,
      {
        id: '',
        name: `Data Analyst ${agents.length + prev.length - 1}`,
        owner_id: 'finance_team',
        capabilities: ['data_analysis', 'data_verification'],
        permissions: ['read:dataset', 'submit:report', 'verify:report'],
        initial_trust: 0.55,
        behavior: 'honest',
        summary: 'Manual custom agent — edit capabilities and permissions before creating.',
      },
    ]);
  };

  const updateDraft = (idx: number, patch: Partial<DraftAgentSpec>) => {
    setDraftAgents((prev) => prev.map((d, i) => (i === idx ? { ...d, ...patch } : d)));
  };

  const toggleDraftItem = (idx: number, field: 'capabilities' | 'permissions', value: string) => {
    setDraftAgents((prev) =>
      prev.map((d, i) => {
        if (i !== idx) return d;
        const list = d[field];
        return {
          ...d,
          [field]: list.includes(value) ? list.filter((x) => x !== value) : [...list, value],
        };
      }),
    );
  };

  const decisionCounts = useMemo(() => {
    let verified = 0;
    let blocked = 0;
    let slashed = 0;
    let human = 0;
    for (const ev of auditEvents) {
      if (/TASK_VERIFIED|CANARY_PASSED|REVIEW_APPLIED/.test(ev.action)) verified += 1;
      if (/AUTH_FAILED|REPLAY|IDENTITY_MISMATCH|REJECTED|SYBIL|CANARY_FAILED/.test(ev.action)) blocked += 1;
      if (/SLASH|COLLUSION_PENALTY/.test(ev.action)) slashed += 1;
      if (ev.actor_id === 'HUMAN_ADMIN') human += 1;
    }
    return { verified, blocked, slashed, human };
  }, [auditEvents]);

  return (
    <div className="space-y-6">
      <div className="glass-panel flex flex-wrap items-start justify-between gap-4 rounded-[8px] p-6">
        <div className="max-w-3xl space-y-2">
          <div className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-[#f4c553]">
            Pillar 05 · Human Control
          </div>
          <h1 className="font-display text-4xl leading-none text-[#fff4ef]">
            You are always in charge of the network
          </h1>
          <p className="text-[13.5px] leading-relaxed text-[#e8d2c9]">
            See every action agents took and why, pause any agent (or everyone) instantly,
            test workers with disguised canary traps, and roll back mistakes with cascading Undo.
          </p>
        </div>

        <button
          type="button"
          disabled={busyAction !== null}
          onClick={onHaltAll}
          className="inline-flex shrink-0 items-center gap-2 rounded-[4px] border border-[#f0626f]/75 bg-[#f0626f]/22 px-4 py-2.5 font-mono text-[11.5px] font-semibold uppercase tracking-[0.06em] text-[#ffd4d8] hover:bg-[#f0626f]/35 disabled:opacity-50 cursor-pointer"
        >
          {busyAction === 'halt-all' ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <OctagonX className="h-4 w-4 text-[#ff9ea7]" />
          )}
          Emergency Halt All
        </button>
      </div>

      {/* Custom Agent Designer (AI Text -> Editable Least-Privilege Profiles) */}
      <section className="glass-panel rounded-[8px] p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2 text-[#f4c553]">
              <UserPlus className="h-4 w-4" />
              <h2 className="font-display text-2xl text-[#fff4ef]">
                Create Custom Agents &amp; Delegate (AI-Assisted)
              </h2>
            </div>
            <p className="mt-1 max-w-3xl text-xs leading-relaxed text-[#d9c8c1]">
              Describe 1 to 5 agents in plain English — Groq parses safe capabilities &amp;
              least-privilege permissions for your review (blocking unsafe actions like{' '}
              <code className="font-mono text-[#ffb4bc]">delete:*</code> or{' '}
              <code className="font-mono text-[#ffb4bc]">external:network</code>). Every created
              agent gets its own real Ed25519 keypair and can analyze or verify peers in Teamwork!
            </p>
          </div>
          <button
            type="button"
            onClick={addBlankDraft}
            className="inline-flex items-center gap-1.5 rounded-[4px] border hairline-strong bg-[#080e29]/80 px-3 py-1.5 font-mono text-[10.5px] uppercase text-[#f2d4c8] hover:border-[#f4c553]/60 cursor-pointer"
          >
            <Plus className="h-3.5 w-3.5" />
            Add Manually
          </button>
        </div>

        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            type="text"
            value={specPrompt}
            onChange={(e) => setSpecPrompt(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void handleParsePrompt();
            }}
            placeholder='e.g. "Create Data Analyst 2 owned by finance_team who can analyze CSVs and verify Data Analyst 1, trust 0.60, no delete permissions"'
            className="flex-1 rounded-[4px] border hairline bg-[#05091a] px-3 py-2.5 text-[12px] text-[#fff4ef] placeholder:text-[#7c89bd]"
          />
          <button
            type="button"
            disabled={parsing || !specPrompt.trim()}
            onClick={() => void handleParsePrompt()}
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-[4px] border border-[#f4c553]/70 bg-[#f4c553] px-4 py-2.5 font-mono text-[11px] font-semibold uppercase text-[#080e29] hover:bg-[#ffcf5e] disabled:opacity-50 cursor-pointer"
          >
            {parsing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
            Parse with AI
          </button>
        </div>

        {(parseMeta || deniedNotes.length > 0) && (
          <div className="flex flex-wrap items-center gap-2 font-mono text-[10px]">
            {parseMeta && (
              <span className="rounded-[3px] border border-[#f4c553]/40 bg-[#362b16]/60 px-2 py-0.5 text-[#fce08d]">
                Parsed via {parseMeta.mode} ({parseMeta.model}{parseMeta.ms ? `, ${parseMeta.ms}ms` : ''})
              </span>
            )}
            {deniedNotes.map((note) => (
              <span
                key={note}
                className="rounded-[3px] border border-[#f0626f]/45 bg-[#3d1629]/70 px-2 py-0.5 text-[#ffb4bc]"
              >
                {note}
              </span>
            ))}
          </div>
        )}

        {draftAgents.length > 0 && (
          <div className="space-y-3">
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
              {draftAgents.map((draft, idx) => (
                <div key={idx} className="rounded-[5px] border hairline-strong bg-[#080e29]/85 p-4 space-y-3">
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="block font-mono text-[9.5px] uppercase text-[#9aa6d8] mb-1">
                        Agent Name
                      </label>
                      <input
                        type="text"
                        value={draft.name}
                        onChange={(e) => updateDraft(idx, { name: e.target.value })}
                        className="w-full rounded-[3px] border hairline bg-[#05091a] px-2.5 py-1 text-[12px] text-[#fff4ef]"
                      />
                    </div>
                    <div>
                      <label className="block font-mono text-[9.5px] uppercase text-[#9aa6d8] mb-1">
                        Owner Team
                      </label>
                      <input
                        type="text"
                        value={draft.owner_id}
                        onChange={(e) => updateDraft(idx, { owner_id: e.target.value })}
                        className="w-full rounded-[3px] border hairline bg-[#05091a] px-2.5 py-1 font-mono text-[11px] text-[#fff4ef]"
                      />
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-2 items-center">
                    <div>
                      <label className="block font-mono text-[9.5px] uppercase text-[#9aa6d8] mb-1">
                        Starting Trust: {draft.initial_trust.toFixed(2)}
                      </label>
                      <input
                        type="range"
                        min={0}
                        max={1}
                        step={0.05}
                        value={draft.initial_trust}
                        onChange={(e) => updateDraft(idx, { initial_trust: parseFloat(e.target.value) })}
                        className="w-full accent-[#f4c553] cursor-pointer"
                      />
                    </div>
                    <div>
                      <label className="block font-mono text-[9.5px] uppercase text-[#9aa6d8] mb-1">
                        Behavior
                      </label>
                      <select
                        value={draft.behavior}
                        onChange={(e) =>
                          updateDraft(idx, { behavior: e.target.value as 'honest' | 'cheater' })
                        }
                        className="w-full rounded-[3px] border hairline bg-[#05091a] px-2 py-1 font-mono text-[11px] text-[#fff4ef]"
                      >
                        <option value="honest">Honest (real CSV math)</option>
                        <option value="cheater">Cheater (submits fake numbers)</option>
                      </select>
                    </div>
                  </div>

                  <div className="space-y-1">
                    <div className="font-mono text-[9.5px] uppercase text-[#9aa6d8]">Capabilities</div>
                    <div className="flex flex-wrap gap-1">
                      {ALL_CAPS.map((cap) => {
                        const on = draft.capabilities.includes(cap);
                        return (
                          <button
                            key={cap}
                            type="button"
                            onClick={() => toggleDraftItem(idx, 'capabilities', cap)}
                            className={`rounded-[2px] border px-1.5 py-0.5 font-mono text-[9.5px] cursor-pointer ${
                              on
                                ? 'border-[#5a7aff]/60 bg-[#3156f0]/25 text-[#d6e2ff]'
                                : 'hairline bg-[#05091a] text-[#7c89bd]'
                            }`}
                          >
                            {on ? '✓ ' : '+ '}{cap}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  <div className="space-y-1">
                    <div className="font-mono text-[9.5px] uppercase text-[#9aa6d8]">
                      Permissions (Approved by You)
                    </div>
                    <div className="flex flex-wrap gap-1">
                      {ALL_PERMS.map((perm) => {
                        const on = draft.permissions.includes(perm);
                        return (
                          <button
                            key={perm}
                            type="button"
                            onClick={() => toggleDraftItem(idx, 'permissions', perm)}
                            className={`rounded-[2px] border px-1.5 py-0.5 font-mono text-[9.5px] cursor-pointer ${
                              on
                                ? 'border-[#6ee7b7]/55 bg-[#143d3b]/60 text-[#9ef7d8]'
                                : 'hairline bg-[#05091a] text-[#7c89bd]'
                            }`}
                          >
                            {on ? '✓ ' : '+ '}{perm}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  <div className="flex items-center justify-between gap-2 border-t hairline pt-2">
                    <button
                      type="button"
                      onClick={() => setDraftAgents((prev) => prev.filter((_, i) => i !== idx))}
                      className="font-mono text-[10px] text-[#9aa6d8] hover:text-[#ff9ea7] cursor-pointer"
                    >
                      Remove
                    </button>
                    <button
                      type="button"
                      disabled={busyAction !== null || !draft.name.trim()}
                      onClick={async () => {
                        await onCreateAgent({
                          name: draft.name.trim(),
                          owner_id: draft.owner_id.trim() || 'custom_team',
                          capabilities: draft.capabilities,
                          permissions: draft.permissions,
                          initial_trust: draft.initial_trust,
                          behavior: draft.behavior,
                        });
                        setDraftAgents((prev) => prev.filter((_, i) => i !== idx));
                      }}
                      className="rounded-[3px] border border-[#6ee7b7]/55 bg-[#143d3b]/75 px-3 py-1 font-mono text-[10px] font-semibold uppercase text-[#9ef7d8] hover:bg-[#1a524f] disabled:opacity-50 cursor-pointer"
                    >
                      Approve &amp; Create Agent
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {draftAgents.length > 1 && (
              <button
                type="button"
                disabled={busyAction !== null}
                onClick={async () => {
                  const snapshot = [...draftAgents];
                  for (const d of snapshot) {
                    await onCreateAgent({
                      name: d.name.trim(),
                      owner_id: d.owner_id.trim() || 'custom_team',
                      capabilities: d.capabilities,
                      permissions: d.permissions,
                      initial_trust: d.initial_trust,
                      behavior: d.behavior,
                    });
                  }
                  setDraftAgents([]);
                }}
                className="rounded-[4px] border border-[#6ee7b7]/60 bg-[#143d3b]/80 px-4 py-2 font-mono text-[11px] font-semibold uppercase text-[#9ef7d8] hover:bg-[#1a524f] disabled:opacity-50 cursor-pointer"
              >
                Approve &amp; Create All {draftAgents.length} Agents
              </button>
            )}
          </div>
        )}
      </section>

      {/* Kill Switches + Canary Trap */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="glass-panel rounded-[8px] p-5 lg:col-span-6 space-y-3">
          <div>
            <h2 className="font-display text-2xl text-[#fff4ef]">
              Stop Agents &amp; Set Trust Scores
            </h2>
            <p className="mt-0.5 text-[11.5px] text-[#c7d0f0]">
              Seed defaults: Scout <strong>0.70</strong>, Verifier <strong>0.70</strong>, Analyst{' '}
              <strong>0.55</strong>. New external agents start in probation at{' '}
              <strong>0.35</strong> (below 0.40) and graduate to <strong>0.45</strong> after passing a Canary audit.
            </p>
          </div>
          <input
            type="text"
            value={trustReason}
            onChange={(e) => setTrustReason(e.target.value)}
            placeholder="Reason logged when editing trust score..."
            className="w-full rounded-[4px] border hairline bg-[#080e29] px-3 py-1.5 font-mono text-[11px] text-[#fff4ef] placeholder:text-[#7c89bd]"
          />
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {agents.map((a) => {
              const isActive = a.status === 'ACTIVE';
              const draft = trustEdits[a.id] ?? a.trust_score;
              return (
                <div
                  key={a.id}
                  className="rounded-[5px] border hairline bg-[#080e29]/75 p-3 space-y-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => onSelectAgent(a.id)}
                      className="flex items-center gap-2 min-w-0 text-left group cursor-pointer"
                    >
                      <AgentAvatar agentId={a.id} size="sm" status={a.status} />
                      <div className="min-w-0">
                        <div className="truncate font-medium text-[12px] text-[#fff4ef] group-hover:text-[#f4c553]">
                          {a.name}
                        </div>
                        <div className="font-mono text-[9.5px] text-[#9aa6d8]">
                          {a.status} · now {a.trust_score.toFixed(2)}
                        </div>
                      </div>
                    </button>
                    <button
                      type="button"
                      disabled={busyAction !== null}
                      onClick={() => onToggleAgentStatus(a)}
                      className={`inline-flex shrink-0 items-center gap-1 rounded-[3px] border px-2 py-1 font-mono text-[9.5px] font-semibold uppercase disabled:opacity-50 cursor-pointer ${
                        isActive
                          ? 'border-[#f0626f]/55 bg-[#f0626f]/18 text-[#ffb4bc] hover:bg-[#f0626f]/30'
                          : 'border-[#6ee7b7]/50 bg-[#143d3b]/70 text-[#8df5d2] hover:bg-[#1a524f]'
                      }`}
                    >
                      {busyAction === `agent-${a.id}` ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : isActive ? (
                        <Pause className="h-3 w-3" />
                      ) : (
                        <Play className="h-3 w-3" />
                      )}
                      {isActive ? 'Halt' : 'Resume'}
                    </button>
                  </div>

                  <div className="flex items-center gap-2 border-t hairline pt-2">
                    <input
                      type="range"
                      min={0}
                      max={1}
                      step={0.05}
                      value={draft}
                      onChange={(e) =>
                        setTrustEdits((prev) => ({
                          ...prev,
                          [a.id]: parseFloat(e.target.value),
                        }))
                      }
                      className="flex-1 accent-[#f4c553] cursor-pointer"
                    />
                    <span className="font-mono text-[10.5px] font-semibold text-[#f4c553] w-8 text-right">
                      {draft.toFixed(2)}
                    </span>
                    <button
                      type="button"
                      disabled={busyAction !== null || Math.abs(draft - a.trust_score) < 0.001}
                      onClick={() =>
                        onSetAgentTrust(
                          a.id,
                          draft,
                          trustReason.trim() || 'Operator trust calibration.',
                        )
                      }
                      className="rounded-[3px] border border-[#f4c553]/55 bg-[#f4c553]/18 px-2 py-0.5 font-mono text-[9.5px] font-semibold uppercase text-[#fce08d] hover:bg-[#f4c553]/30 disabled:opacity-40 cursor-pointer"
                    >
                      {busyAction === `trust-${a.id}` ? '...' : 'Set'}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        <section className="glass-panel rounded-[8px] p-5 lg:col-span-6 space-y-3">
          <div className="flex items-center gap-2 text-[#f4c553]">
            <Radar className="h-4 w-4" />
            <h2 className="font-display text-2xl text-[#fff4ef]">
              Spot-Check Workers (Canary Trap)
            </h2>
          </div>
          <p className="text-xs leading-relaxed text-[#dfd0ca]">
            We secretly send a 200-row slice of the real CSV whose answers we already know (with a
            brand-new SHA-256 hash so cached answers fail). Honest workers pass; cheaters get
            slashed <strong>-0.35</strong> and quarantined before touching a real task.
          </p>

          <div className="flex flex-wrap gap-2">
            <select
              value={canaryTarget}
              onChange={(e) => setCanaryTarget(e.target.value)}
              className="flex-1 min-w-[160px] rounded-[4px] border hairline bg-[#080e29] px-3 py-2 font-mono text-[11px] text-[#fff4ef]"
            >
              <option value="">Auto-pick honest active worker</option>
              {activeWorkers.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.id} (trust {w.trust_score.toFixed(2)})
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() => onInjectCanary(canaryTarget || undefined)}
              className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#f4c553]/65 bg-[#f4c553] px-3.5 py-2 font-mono text-[11px] font-semibold uppercase text-[#080e29] hover:bg-[#ffcf5e] disabled:opacity-50 cursor-pointer"
            >
              {busyAction === 'canary' ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Radar className="h-3.5 w-3.5" />
              )}
              Run Canary
            </button>
          </div>

          <button
            type="button"
            disabled={busyAction !== null}
            onClick={onTestCanaryCheater}
            className="flex w-full items-center justify-center gap-2 rounded-[4px] border border-[#f0626f]/55 bg-[#f0626f]/16 px-3 py-2 font-mono text-[11px] font-semibold uppercase text-[#ffd4d8] hover:bg-[#f0626f]/28 disabled:opacity-50 cursor-pointer"
          >
            {busyAction === 'canary-cheater' ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Bug className="h-3.5 w-3.5 text-[#ff9ea7]" />
            )}
            Test Canary Against a Cheating Worker
          </button>

          {latestCanary && (
            <div
              className={`rounded-[4px] border p-3 font-mono text-[11px] space-y-1.5 ${
                latestCanary.passed
                  ? 'border-[#6ee7b7]/45 bg-[#143d3b]/45 text-[#9ef7d8]'
                  : 'border-[#f0626f]/55 bg-[#3d1629]/65 text-[#ffb4bc]'
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <StatusBadge status={latestCanary.outcome} />
                <span>
                  {latestCanary.target_agent_id}: {latestCanary.trust_before.toFixed(2)} →{' '}
                  {latestCanary.trust_after.toFixed(2)} ({latestCanary.agent_status})
                </span>
              </div>
              <p className="font-sans text-[12px] leading-relaxed text-[#f3ddd5]">
                {latestCanary.detail}
              </p>
            </div>
          )}
        </section>
      </div>

      {/* Contracts & Cascading Saga Undo */}
      <section className="glass-panel rounded-[8px] p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-display text-2xl text-[#fff4ef]">
            Contracts &amp; Cascading Undo ({contracts.length})
          </h2>
          <span className="font-mono text-[10px] text-[#9aa6d8]">
            Undo reverses the contract + all child re-routed tasks + trust changes
          </span>
        </div>

        {contracts.length === 0 ? (
          <p className="text-xs text-[#9aa6d8]">No contracts yet.</p>
        ) : (
          <div className="space-y-2.5">
            {contracts.map((c) => {
              const canUndo =
                c.status === 'VERIFIED' ||
                c.status === 'REJECTED_BAD_WORK' ||
                c.status === 'HALTED_BY_HUMAN';
              return (
                <div
                  key={c.id}
                  className="rounded-[5px] border hairline bg-[#080e29]/75 p-4 space-y-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
                      <span className="font-semibold text-[#fff4ef]">#{shortId(c.id)}</span>
                      {c.is_canary && <StatusBadge status="CANARY" />}
                      <StatusBadge status={c.status} />
                      {c.parent_contract_id && (
                        <span className="inline-flex items-center gap-0.5 text-[#f4c553]">
                          <ArrowUpRight className="h-3 w-3" />
                          child of #{shortId(c.parent_contract_id)}
                        </span>
                      )}
                      <span className="text-[#8e9ad0]">{formatTime(c.created_at)}</span>
                    </div>

                    {canUndo && (
                      <button
                        type="button"
                        disabled={busyAction !== null}
                        onClick={() => onUndoContract(c.id)}
                        className="inline-flex items-center gap-1.5 rounded-[3px] border border-[#f4c553]/55 bg-[#f4c553]/15 px-3 py-1 font-mono text-[10.5px] font-semibold uppercase text-[#fce08d] hover:bg-[#f4c553]/28 disabled:opacity-50 cursor-pointer"
                      >
                        {busyAction === `undo-${c.id}` ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <Undo2 className="h-3 w-3" />
                        )}
                        Undo (Saga Rollback)
                      </button>
                    )}
                  </div>

                  <div className="flex flex-wrap gap-3 font-mono text-[11px] text-[#cfd8fa]">
                    <button type="button" onClick={() => onSelectAgent(c.requester_id)} className="hover:text-[#f4c553] cursor-pointer">
                      req: {c.requester_id}
                    </button>
                    <span>→</span>
                    {c.worker_id ? (
                      <button type="button" onClick={() => onSelectAgent(c.worker_id!)} className="hover:text-[#f4c553] cursor-pointer">
                        wrk: {c.worker_id}
                      </button>
                    ) : (
                      <span>wrk: —</span>
                    )}
                    <span>→</span>
                    {c.verifier_id ? (
                      <button type="button" onClick={() => onSelectAgent(c.verifier_id!)} className="hover:text-[#f4c553] cursor-pointer">
                        ver: {c.verifier_id}
                      </button>
                    ) : (
                      <span>ver: —</span>
                    )}
                  </div>

                  {typeof c.verification_report?.reason === 'string' && (
                    <p className="text-[12px] leading-relaxed text-[#ecd8d0]">
                      {c.verification_report.reason}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* What Agents Did & Why It Happened (Decision Ledger) */}
      <section className="glass-panel rounded-[8px] overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b hairline px-5 py-3.5">
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="font-display text-2xl text-[#fff4ef]">
                What Agents Did &amp; Why It Happened ({filteredAudit.length})
              </h2>
              {auditVerify && (
                <span
                  className={`inline-flex items-center gap-1 rounded-[3px] border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase ${
                    auditVerify.valid
                      ? 'border-[#6ee7b7]/45 bg-[#143d3b]/65 text-[#8df5d2]'
                      : 'border-[#f0626f]/55 bg-[#3d1629]/75 text-[#ffb4bc]'
                  }`}
                  title={auditVerify.reason}
                >
                  {auditVerify.valid ? (
                    <ShieldCheck className="h-3 w-3" />
                  ) : (
                    <ShieldAlert className="h-3 w-3" />
                  )}
                  {auditVerify.valid
                    ? `SHA-256 Chain OK (${auditVerify.checked_events} · ${auditVerify.head_hash.slice(0, 8)})`
                    : `Chain Broken (#${auditVerify.broken_at_id})`}
                </span>
              )}
              <button
                type="button"
                disabled={busyAction !== null}
                onClick={onTestAuditTamper}
                className="rounded-[3px] border border-[#f4c553]/50 bg-[#f4c553]/15 px-2 py-0.5 font-mono text-[9.5px] uppercase text-[#fce08d] hover:bg-[#f4c553]/28 disabled:opacity-50 cursor-pointer"
              >
                {busyAction === 'tamper-check' ? 'Checking...' : 'Test Tamper Check'}
              </button>
            </div>
            <p className="text-[11.5px] text-[#c7d0f0]">
              Append-only SHA-256 hash-chained decision trail explaining every action, rejection, slash, and human override.
            </p>
            {tamperCheck && (
              <p className="mt-1 font-mono text-[10.5px] text-[#fce08d]">
                {tamperCheck.simulated_tamper_detected ? '✓ ' : ''}
                {tamperCheck.detail}
              </p>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex gap-2 font-mono text-[10px]">
              <span className="rounded-[2px] border border-[#6ee7b7]/35 bg-[#143d3b]/55 px-2 py-0.5 text-[#8df5d2]">
                {decisionCounts.verified} approved
              </span>
              <span className="rounded-[2px] border border-[#f0626f]/40 bg-[#3d1629]/60 px-2 py-0.5 text-[#ffb4bc]">
                {decisionCounts.blocked} blocked
              </span>
              <span className="rounded-[2px] border border-[#f4c553]/40 bg-[#362b16]/60 px-2 py-0.5 text-[#fce08d]">
                {decisionCounts.slashed} slashed
              </span>
              <span className="rounded-[2px] border hairline bg-[#080e29] px-2 py-0.5 text-[#d6e2ff]">
                {decisionCounts.human} human
              </span>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {(['ALL', 'AUTH', 'DISCOVERY', 'TRUST', 'CANARY', 'HUMAN'] as AuditFilter[]).map(
                (f) => (
                  <button
                    key={f}
                    type="button"
                    onClick={() => setAuditFilter(f)}
                    className={`rounded-[3px] border px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-[0.06em] cursor-pointer ${
                      auditFilter === f
                        ? 'border-[#f4c553]/65 bg-[#f4c553]/18 text-[#fce08d]'
                        : 'hairline bg-[#080e29]/70 text-[#9aa6d8] hover:text-[#fff4ef]'
                    }`}
                  >
                    {f}
                  </button>
                ),
              )}
            </div>
          </div>
        </div>

        <div className="overflow-x-auto max-h-[440px] overflow-y-auto">
          {filteredAudit.length === 0 ? (
            <p className="p-5 text-xs text-[#9aa6d8]">No audit events match this filter.</p>
          ) : (
            <table className="w-full text-left text-[12px]">
              <thead className="sticky top-0 border-b hairline bg-[#080e29] font-mono text-[10px] uppercase tracking-[0.08em] text-[#9aa6d8]">
                <tr>
                  <th className="px-5 py-2.5 w-48">What Happened</th>
                  <th className="px-4 py-2.5 w-44">Who → Target</th>
                  <th className="px-4 py-2.5">Why It Happened</th>
                  <th className="px-5 py-2.5 text-right w-28">Time</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#ecc0b1]/10">
                {filteredAudit.map((ev) => {
                  const danger = /FAILED|REJECTED|SLASH|KILL_SWITCH|COLLUSION|SYBIL|REPLAY|MISMATCH/i.test(
                    ev.action,
                  );
                  return (
                    <tr key={ev.id} className={danger ? 'bg-[#211026]/55' : ''}>
                      <td className="px-5 py-3 align-top font-mono text-[10.5px] font-semibold">
                        <span className={danger ? 'text-[#ff9ea7]' : 'text-[#f4c553]'}>
                          {ev.action}
                        </span>
                      </td>
                      <td className="px-4 py-3 align-top font-mono text-[10.5px] text-[#d6e2ff]">
                        <button
                          type="button"
                          onClick={() =>
                            ev.actor_id !== 'HUMAN_ADMIN' &&
                            ev.actor_id !== 'trust_engine' &&
                            ev.actor_id !== 'canary_auditor' &&
                            onSelectAgent(ev.actor_id)
                          }
                          className="hover:text-[#f4c553] cursor-pointer"
                        >
                          {ev.actor_id}
                        </button>
                        {ev.target_id && ev.target_id !== '*' && (
                          <span className="text-[#9aa6d8]"> → {ev.target_id}</span>
                        )}
                      </td>
                      <td className="px-4 py-3 align-top text-[12px] leading-relaxed text-[#ecd8d0]">
                        {ev.reason}
                      </td>
                      <td className="px-5 py-3 align-top text-right font-mono text-[10px] text-[#8e9ad0] whitespace-nowrap">
                        <div>{formatTime(ev.timestamp)}</div>
                        {ev.entry_hash && (
                          <div className="text-[9px] text-[#6d7ab3]" title={`SHA-256: ${ev.entry_hash}`}>
                            #{ev.entry_hash.slice(0, 8)}
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </section>
    </div>
  );
}
