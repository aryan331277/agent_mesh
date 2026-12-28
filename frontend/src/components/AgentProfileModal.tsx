import {
  Check,
  CheckCircle2,
  Copy,
  KeyRound,
  Loader2,
  Pause,
  Play,
  Radar,
  ShieldCheck,
  X,
  XCircle,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from '../api';
import type {
  AgentCardVerifyResponse,
  AgentDetailResponse,
  AgentPublic,
  AuditEvent,
} from '../types';
import {
  ALL_NETWORK_PERMISSIONS,
  AgentAvatar,
  formatDateTime,
  formatTime,
  getAgentRoleMeta,
  shortId,
  StatusBadge,
  TrustBar,
} from './ui';

type ProfileTab = 'contracts' | 'reviews' | 'audit';

export function AgentProfileModal({
  agentId,
  auditEvents,
  busyAction,
  onClose,
  onToggleAgentStatus,
  onInjectCanary,
  onSetAgentTrust,
  onSelectAgent,
}: {
  agentId: string;
  auditEvents: AuditEvent[];
  busyAction: string | null;
  onClose: () => void;
  onToggleAgentStatus: (agent: AgentPublic) => void;
  onInjectCanary: (agentId: string) => void;
  onSetAgentTrust: (agentId: string, score: number, reason: string) => void;
  onSelectAgent: (agentId: string) => void;
}) {
  const [detail, setDetail] = useState<AgentDetailResponse | null>(null);
  const [cardVerify, setCardVerify] = useState<AgentCardVerifyResponse | null>(null);
  const [signedCard, setSignedCard] = useState<Record<string, unknown> | null>(null);
  const [showCardJson, setShowCardJson] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [tab, setTab] = useState<ProfileTab>('contracts');
  const [copied, setCopied] = useState(false);
  const [draftTrust, setDraftTrust] = useState<number>(0.5);
  const [trustReason, setTrustReason] = useState('Manual calibration from agent profile');

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadError(null);
    Promise.all([
      api.getAgentDetail(agentId),
      api.verifyAgentCard(agentId).catch(() => null),
      api.getAgentCard(agentId).catch(() => null),
    ])
      .then(([res, verifyRes, cardRes]) => {
        if (active) {
          setDetail(res);
          setDraftTrust(res.agent.trust_score);
          setCardVerify(verifyRes);
          setSignedCard(cardRes);
        }
      })
      .catch((err) => {
        if (active) setLoadError(err instanceof Error ? err.message : 'Failed to load profile.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [agentId, busyAction]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const roleMeta = getAgentRoleMeta(agentId);
  const agent = detail?.agent;
  const agentAudit = auditEvents.filter(
    (e) => e.actor_id === agentId || e.target_id === agentId,
  );

  const allowedSet = new Set(agent?.permissions ?? []);
  const deniedPermissions = ALL_NETWORK_PERMISSIONS.filter((p) => !allowedSet.has(p));

  const copyKey = async () => {
    if (!agent?.public_key) return;
    await navigator.clipboard.writeText(agent.public_key);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#040819]/80 p-4 backdrop-blur-sm"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label={`Agent profile for ${agentId}`}
    >
      <div
        className="relative flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-[8px] border hairline-strong bg-[#0b1335] shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Discord-style Banner */}
        <div className={`relative h-28 shrink-0 bg-gradient-to-r ${roleMeta.banner}`}>
          <div className="absolute inset-0 halftone-bar opacity-40" />
          <button
            type="button"
            onClick={onClose}
            className="absolute top-3 right-3 rounded-full border hairline-strong bg-[#080e29]/80 p-1.5 text-[#f2d4c8] hover:text-white cursor-pointer"
            aria-label="Close profile"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Avatar & Action Row */}
        <div className="relative flex flex-wrap items-end justify-between gap-4 border-b hairline px-6 pb-4 -mt-10">
          <div className="flex items-end gap-4">
            <AgentAvatar agentId={agentId} size="xl" status={agent?.status} />
            <div className="pb-1">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="font-display text-3xl leading-none text-[#fff4ef]">
                  {agent?.name ?? agentId}
                </h2>
                {agent?.is_seed_trusted && (
                  <span className="inline-flex items-center gap-1 rounded-[3px] border border-[#f4c553]/55 bg-[#362b16]/90 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase text-[#fce08d]">
                    <ShieldCheck className="h-3 w-3" />
                    Seed Anchor
                  </span>
                )}
                {agent && <StatusBadge status={agent.status} />}
              </div>
              <div className="mt-1 flex flex-wrap items-center gap-2 font-mono text-[11px] text-[#b4bfeb]">
                <span>@{agentId}</span>
                <span className="text-[#6977ab]">·</span>
                <span className="text-[#ecc0b1]">Owner: {agent?.owner_id ?? '...'}</span>
                <span className="text-[#6977ab]">·</span>
                <span>{roleMeta.label}</span>
              </div>
            </div>
          </div>

          {agent && (
            <div className="flex items-center gap-2 pb-1">
              {agent.capabilities.includes('data_analysis') && agent.status === 'ACTIVE' && (
                <button
                  type="button"
                  disabled={busyAction !== null}
                  onClick={() => onInjectCanary(agent.id)}
                  className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#f4c553]/50 bg-[#f4c553]/16 px-3 py-1.5 font-mono text-[11px] font-semibold uppercase text-[#fce08d] hover:bg-[#f4c553]/28 disabled:opacity-50 cursor-pointer"
                >
                  {busyAction === 'canary' ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Radar className="h-3.5 w-3.5" />
                  )}
                  Run Canary
                </button>
              )}
              <button
                type="button"
                disabled={busyAction !== null}
                onClick={() => onToggleAgentStatus(agent)}
                className={`inline-flex items-center gap-1.5 rounded-[4px] border px-3 py-1.5 font-mono text-[11px] font-semibold uppercase disabled:opacity-50 cursor-pointer ${
                  agent.status === 'ACTIVE'
                    ? 'border-[#f0626f]/60 bg-[#f0626f]/20 text-[#ffb4bc] hover:bg-[#f0626f]/32'
                    : 'border-[#6ee7b7]/55 bg-[#143d3b]/80 text-[#8df5d2] hover:bg-[#1a524f]'
                }`}
              >
                {busyAction === `agent-${agent.id}` ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : agent.status === 'ACTIVE' ? (
                  <Pause className="h-3.5 w-3.5" />
                ) : (
                  <Play className="h-3.5 w-3.5" />
                )}
                {agent.status === 'ACTIVE' ? 'Halt Agent' : 'Resume Agent'}
              </button>
            </div>
          )}
        </div>

        {/* Scrollable Profile Body */}
        <div className="flex-1 overflow-y-auto px-6 py-5 space-y-5">
          {loading && !detail ? (
            <div className="flex items-center gap-2 py-8 font-mono text-xs text-[#9aa6d8]">
              <Loader2 className="h-4 w-4 animate-spin text-[#f4c553]" />
              Loading full profile from database...
            </div>
          ) : loadError ? (
            <p className="font-mono text-xs text-[#ff9ea7]">{loadError}</p>
          ) : agent ? (
            <>
              {/* Bio + Metadata */}
              <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                <div className="md:col-span-2 rounded-[6px] border hairline bg-[#080e29]/80 p-4 space-y-3">
                  <div className="font-mono text-[10px] uppercase tracking-[0.12em] text-[#9aa6d8]">
                    About This Agent
                  </div>
                  <p className="text-[13px] leading-relaxed text-[#f1ddd5]">{roleMeta.bio}</p>
                  <div className="flex flex-wrap items-center gap-4 pt-1 font-mono text-[11px] text-[#b4bfeb]">
                    <span>Joined {formatDateTime(agent.created_at)}</span>
                    <span>Verified tasks: <strong className="text-[#fff4ef]">{agent.completed_tasks}</strong></span>
                    <span>Reviews received: <strong className="text-[#fff4ef]">{detail.reviews_received.length}</strong></span>
                  </div>
                </div>

                <div className="rounded-[6px] border hairline bg-[#080e29]/80 p-4 flex flex-col justify-center gap-3">
                  <TrustBar score={agent.trust_score} floor={0.4} />
                  <div className="border-t hairline pt-2.5 space-y-1.5">
                    <div className="flex items-center justify-between font-mono text-[10px]">
                      <span className="text-[#b4bfeb]">Human Override</span>
                      <span className="font-semibold text-[#f4c553]">{draftTrust.toFixed(2)}</span>
                    </div>
                    <input
                      type="range"
                      min={0}
                      max={1}
                      step={0.01}
                      value={draftTrust}
                      onChange={(e) => setDraftTrust(parseFloat(e.target.value))}
                      className="w-full accent-[#f4c553] cursor-pointer"
                    />
                    <input
                      type="text"
                      value={trustReason}
                      onChange={(e) => setTrustReason(e.target.value)}
                      placeholder="Reason for adjustment..."
                      className="w-full rounded-[3px] border hairline bg-[#05091a] px-2 py-1 font-mono text-[10px] text-[#fff4ef]"
                    />
                    <button
                      type="button"
                      disabled={busyAction !== null}
                      onClick={() =>
                        onSetAgentTrust(
                          agent.id,
                          draftTrust,
                          trustReason.trim() || 'Manual calibration from agent profile.',
                        )
                      }
                      className="w-full rounded-[3px] border border-[#f4c553]/55 bg-[#f4c553]/18 py-1 font-mono text-[10px] font-semibold uppercase text-[#fce08d] hover:bg-[#f4c553]/30 disabled:opacity-50 cursor-pointer"
                    >
                      Save Trust Score
                    </button>
                  </div>
                </div>
              </div>

              {/* Capabilities & Allowed vs Denied Permissions */}
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div className="rounded-[6px] border hairline bg-[#080e29]/80 p-4 space-y-3">
                  <div className="font-mono text-[10px] uppercase tracking-[0.12em] text-[#9aa6d8]">
                    Capabilities (What It Can Do)
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {agent.capabilities.map((cap) => (
                      <span
                        key={cap}
                        className="rounded-[3px] border border-[#5a7aff]/45 bg-[#3156f0]/20 px-2.5 py-1 font-mono text-[11px] text-[#d6e2ff]"
                      >
                        {cap}
                      </span>
                    ))}
                  </div>
                  <div className="pt-2 border-t hairline">
                    <div className="mb-1.5 flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-[0.12em] text-[#f4c553]">
                      <KeyRound className="h-3 w-3" />
                      Ed25519 Public Key
                    </div>
                    <div className="flex items-start gap-2">
                      <code className="flex-1 break-all rounded-[3px] border hairline bg-[#05091a] p-2 font-mono text-[10.5px] text-[#cdd8ff]">
                        {agent.public_key}
                      </code>
                      <button
                        type="button"
                        onClick={() => void copyKey()}
                        className="shrink-0 rounded-[3px] border hairline bg-[#111b48] p-2 text-[#ecc0b1] hover:border-[#f4c553]/60 cursor-pointer"
                        title="Copy public key"
                      >
                        {copied ? <Check className="h-3.5 w-3.5 text-[#6ee7b7]" /> : <Copy className="h-3.5 w-3.5" />}
                      </button>
                    </div>
                    <p className="mt-1.5 text-[10.5px] text-[#9aa6d8]">
                      Only the public key is stored on the server. The private signing key never leaves the agent.
                    </p>
                    {cardVerify && (
                      <div className="mt-2.5 space-y-1.5 border-t hairline pt-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span
                            className={`inline-flex items-center gap-1 rounded-[3px] border px-2 py-0.5 font-mono text-[9.5px] font-semibold uppercase ${
                              cardVerify.valid
                                ? 'border-[#6ee7b7]/45 bg-[#143d3b]/65 text-[#8df5d2]'
                                : 'border-[#f0626f]/55 bg-[#3d1629]/75 text-[#ffb4bc]'
                            }`}
                          >
                            <ShieldCheck className="h-3 w-3" />
                            {cardVerify.valid ? 'A2A Signed Card Verified' : 'A2A Card Invalid'}
                          </span>
                          <button
                            type="button"
                            onClick={() => setShowCardJson((v) => !v)}
                            className="font-mono text-[9.5px] uppercase text-[#f4c553] hover:underline cursor-pointer"
                          >
                            {showCardJson ? 'Hide Card JSON' : 'Inspect Card JSON'}
                          </button>
                        </div>
                        {showCardJson && signedCard && (
                          <pre className="max-h-40 overflow-auto rounded-[3px] border hairline bg-[#05091a] p-2 font-mono text-[9.5px] text-[#cdd8ff]">
                            {JSON.stringify(signedCard, null, 2)}
                          </pre>
                        )}
                      </div>
                    )}
                  </div>
                </div>

                <div className="rounded-[6px] border hairline bg-[#080e29]/80 p-4 space-y-3">
                  <div className="font-mono text-[10px] uppercase tracking-[0.12em] text-[#9aa6d8]">
                    Permissions (Least-Privilege Policy)
                  </div>
                  <div className="space-y-1.5">
                    {agent.permissions.map((perm) => (
                      <div
                        key={perm}
                        className="flex items-center gap-2 rounded-[3px] border border-[#6ee7b7]/30 bg-[#143d3b]/45 px-2.5 py-1 font-mono text-[11px] text-[#9ef7d8]"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                        <span>Allowed: {perm}</span>
                      </div>
                    ))}
                    {deniedPermissions.map((perm) => (
                      <div
                        key={perm}
                        className="flex items-center gap-2 rounded-[3px] border border-[#f0626f]/25 bg-[#2a1228]/50 px-2.5 py-1 font-mono text-[11px] text-[#f4a5ae]"
                      >
                        <XCircle className="h-3.5 w-3.5 shrink-0" />
                        <span>Denied: {perm}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              {/* Activity Tabs */}
              <div className="rounded-[6px] border hairline bg-[#080e29]/80 overflow-hidden">
                <div className="flex border-b hairline bg-[#0c1438]/90">
                  {(
                    [
                      ['contracts', `Contracts (${detail.recent_contracts.length})`],
                      ['reviews', `Reviews Received (${detail.reviews_received.length})`],
                      ['audit', `Audit Trail (${agentAudit.length})`],
                    ] as Array<[ProfileTab, string]>
                  ).map(([id, label]) => (
                    <button
                      key={id}
                      type="button"
                      onClick={() => setTab(id)}
                      className={`border-b-2 px-4 py-2.5 font-mono text-[11px] uppercase tracking-[0.06em] transition-colors cursor-pointer ${
                        tab === id
                          ? 'border-[#f4c553] text-[#fff4ef] bg-[#121e52]/70'
                          : 'border-transparent text-[#9aa6d8] hover:text-[#f2d4c8]'
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                <div className="p-4 space-y-2.5 max-h-72 overflow-y-auto">
                  {tab === 'contracts' &&
                    (detail.recent_contracts.length === 0 ? (
                      <p className="text-xs text-[#9aa6d8]">No contracts yet — run Teamwork or an Attack to populate history.</p>
                    ) : (
                      detail.recent_contracts.map((c) => (
                        <div key={c.id} className="rounded-[4px] border hairline bg-[#0c1438]/75 p-3 space-y-1.5">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2 font-mono text-[11px]">
                              <span className="text-[#fff2ec] font-semibold">#{shortId(c.id)}</span>
                              {c.is_canary && <StatusBadge status="CANARY" />}
                              <span className="text-[#8e9ad0]">{formatDateTime(c.created_at)}</span>
                            </div>
                            <StatusBadge status={c.status} />
                          </div>
                          <div className="flex flex-wrap gap-2 font-mono text-[11px] text-[#cfd8fa]">
                            <button type="button" onClick={() => onSelectAgent(c.requester_id)} className="hover:text-[#f4c553] cursor-pointer">
                              req: {c.requester_id}
                            </button>
                            <span>·</span>
                            <span>
                              wrk:{' '}
                              {c.worker_id ? (
                                <button type="button" onClick={() => onSelectAgent(c.worker_id!)} className="hover:text-[#f4c553] cursor-pointer">
                                  {c.worker_id}
                                </button>
                              ) : (
                                '—'
                              )}
                            </span>
                            <span>·</span>
                            <span>
                              ver:{' '}
                              {c.verifier_id ? (
                                <button type="button" onClick={() => onSelectAgent(c.verifier_id!)} className="hover:text-[#f4c553] cursor-pointer">
                                  {c.verifier_id}
                                </button>
                              ) : (
                                '—'
                              )}
                            </span>
                          </div>
                          {typeof c.verification_report?.reason === 'string' && (
                            <p className="text-[11.5px] leading-relaxed text-[#e9d5cd]">
                              {c.verification_report.reason}
                            </p>
                          )}
                        </div>
                      ))
                    ))}

                  {tab === 'reviews' &&
                    (detail.reviews_received.length === 0 ? (
                      <p className="text-xs text-[#9aa6d8]">No reviews received yet.</p>
                    ) : (
                      detail.reviews_received.map((r) => (
                        <div
                          key={r.id}
                          className={`rounded-[4px] border p-3 space-y-1 ${
                            r.flagged_as_sybil
                              ? 'border-[#f0626f]/50 bg-[#2a1228]/70'
                              : 'hairline bg-[#0c1438]/75'
                          }`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <button
                              type="button"
                              onClick={() => onSelectAgent(r.reviewer_id)}
                              className="font-mono text-[11px] font-semibold text-[#f4c553] hover:underline cursor-pointer"
                            >
                              from @{r.reviewer_id}
                            </button>
                            <div className="flex items-center gap-2 font-mono text-[10.5px]">
                              <span className="text-[#fff2ec]">rating {r.rating.toFixed(2)}</span>
                              <span className="text-[#9aa6d8]">W={r.weight_applied.toFixed(4)}</span>
                              {r.flagged_as_sybil && <StatusBadge status="BLOCKED" />}
                            </div>
                          </div>
                          <p className="text-[11.5px] leading-relaxed text-[#e9d5cd]">{r.reason}</p>
                        </div>
                      ))
                    ))}

                  {tab === 'audit' &&
                    (agentAudit.length === 0 ? (
                      <p className="text-xs text-[#9aa6d8]">No audit events yet.</p>
                    ) : (
                      agentAudit.map((ev) => (
                        <div key={ev.id} className="rounded-[4px] border hairline bg-[#0c1438]/75 p-2.5 space-y-1">
                          <div className="flex items-center justify-between gap-2 font-mono text-[10px]">
                            <span className="font-semibold text-[#f4c553]">{ev.action}</span>
                            <span className="text-[#8e9ad0]">{formatTime(ev.timestamp)}</span>
                          </div>
                          <p className="text-[11.5px] leading-relaxed text-[#e9d5cd]">{ev.reason}</p>
                        </div>
                      ))
                    ))}
                </div>
              </div>
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}
