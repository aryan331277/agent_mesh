import { ArrowRight, CheckCircle2, Cpu, Loader2, Play, Sparkles, Undo2, XCircle } from 'lucide-react';
import { useState } from 'react';
import type { AgentPublic, TaskContract, TeamworkDemoResponse } from '../types';
import { AgentAvatar, StatusBadge, shortId } from './ui';

const VERIFIED_FIELDS: Array<{ key: string; label: string }> = [
  { key: 'row_count', label: 'Number of sales rows' },
  { key: 'total_volume', label: 'Total sales amount' },
  { key: 'mean_value', label: 'Average sale amount' },
  { key: 'min_value', label: 'Smallest sale' },
  { key: 'max_value', label: 'Largest sale' },
  { key: 'anomaly_count', label: 'High-value bills above threshold' },
  { key: 'sha256', label: 'File fingerprint (SHA-256)' },
];

export function TeamworkView({
  agents,
  contracts,
  latestTeamwork,
  busyAction,
  onRunTeamwork,
  onUndoContract,
  onSelectAgent,
}: {
  agents: AgentPublic[];
  contracts: TaskContract[];
  latestTeamwork: TeamworkDemoResponse | null;
  busyAction: string | null;
  onRunTeamwork: (params: {
    anomaly_threshold: number;
    goal?: string;
    worker_id?: string;
    verifier_id?: string;
  }) => void;
  onUndoContract: (contractId: string) => void;
  onSelectAgent: (id: string) => void;
}) {
  const [threshold, setThreshold] = useState(900);
  const [goal, setGoal] = useState('');
  const [workerOverride, setWorkerOverride] = useState('');
  const [verifierOverride, setVerifierOverride] = useState('');

  const eligibleWorkers = agents.filter(
    (a) =>
      a.status === 'ACTIVE' &&
      a.permissions.includes('read:dataset') &&
      a.permissions.includes('submit:report'),
  );
  const eligibleVerifiers = agents.filter(
    (a) => a.status === 'ACTIVE' && a.permissions.includes('verify:report'),
  );

  const activeContract =
    (latestTeamwork && contracts.find((c) => c.id === latestTeamwork.contract_id)) ||
    contracts.find((c) => !c.is_canary && (c.status === 'VERIFIED' || c.status === 'REJECTED_BAD_WORK')) ||
    null;

  const input = activeContract?.input_payload ?? {};
  const output = activeContract?.output_payload ?? {};
  const report = activeContract?.verification_report ?? {};
  const expected = (report.expected_metrics as Record<string, unknown> | undefined) ?? {};
  const mismatches = (report.mismatches as Record<string, unknown> | undefined) ?? {};

  const scoutPlan = typeof input.task_plan === 'string' ? input.task_plan : null;
  const scoutMode = typeof input.reasoning_mode === 'string' ? input.reasoning_mode : null;
  const scoutMs = typeof input.llm_latency_ms === 'number' ? input.llm_latency_ms : null;

  const analystSummary =
    typeof output.executive_summary === 'string' ? output.executive_summary : null;
  const analystMode = typeof output.reasoning_mode === 'string' ? output.reasoning_mode : null;
  const analystMs = typeof output.llm_latency_ms === 'number' ? output.llm_latency_ms : null;

  const verifierReason = typeof report.reason === 'string' ? report.reason : null;
  const verifierMode = typeof report.reasoning_mode === 'string' ? report.reasoning_mode : null;
  const verifierMs = typeof report.llm_latency_ms === 'number' ? report.llm_latency_ms : null;
  const activeThreshold = Number(input.anomaly_threshold ?? threshold);

  return (
    <div className="space-y-6">
      {/* Header + Live Task Controls */}
      <div className="glass-panel rounded-[8px] p-6 space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-5">
          <div className="max-w-3xl space-y-2">
            <div className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-[#f4c553]">
              Pillar 03 · Real Three-Agent Teamwork
            </div>
            <h1 className="font-display text-4xl leading-none text-[#fff4ef]">
              Audit a real 1,000-row sales spreadsheet together
            </h1>
            <p className="text-[13.5px] leading-relaxed text-[#e8d2c9]">
              Try changing the threshold below (e.g. <strong>500</strong> vs <strong>900</strong>) —
              you will see completely different live Python math (227 vs 26 anomalies) and brand-new Groq LLM reasoning.
            </p>
          </div>

          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() =>
              onRunTeamwork({
                anomaly_threshold: threshold,
                goal: goal.trim() || undefined,
                worker_id: workerOverride && verifierOverride ? workerOverride : undefined,
                verifier_id: workerOverride && verifierOverride ? verifierOverride : undefined,
              })
            }
            className="inline-flex shrink-0 items-center gap-2 rounded-[4px] border border-[#f4c553]/70 bg-[#f4c553] px-5 py-2.5 text-[13px] font-semibold text-[#080e29] hover:bg-[#ffcf5e] disabled:opacity-50 transition-colors cursor-pointer"
          >
            {busyAction === 'teamwork' ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Play className="h-4 w-4" />
            )}
            {activeContract ? 'Run Live Audit' : 'Run the 3-Agent Task'}
          </button>
        </div>

        {/* Interactive Parameters + Why Python + LLM */}
        <div className="grid grid-cols-1 gap-4 border-t hairline pt-4 lg:grid-cols-12">
          <div className="lg:col-span-4 space-y-1.5">
            <div className="flex items-center justify-between font-mono text-[10px] uppercase text-[#b4bfeb]">
              <span>Flag bills above ($)</span>
              <span className="font-semibold text-[#f4c553]">{threshold}</span>
            </div>
            <div className="flex items-center gap-1.5">
              {[500, 800, 900].map((val) => (
                <button
                  key={val}
                  type="button"
                  onClick={() => setThreshold(val)}
                  className={`rounded-[3px] border px-2.5 py-1 font-mono text-[11px] cursor-pointer ${
                    threshold === val
                      ? 'border-[#f4c553] bg-[#f4c553]/20 text-[#fce08d]'
                      : 'hairline bg-[#080e29]/75 text-[#cfd8fa]'
                  }`}
                >
                  &gt; {val}
                </button>
              ))}
              <input
                type="number"
                min={0}
                max={2000}
                value={threshold}
                onChange={(e) => setThreshold(Math.max(0, Number(e.target.value) || 0))}
                className="w-20 rounded-[3px] border hairline bg-[#080e29] px-2 py-1 font-mono text-[11px] text-[#fff4ef]"
              />
            </div>
          </div>

          <div className="lg:col-span-4 space-y-1.5">
            <label className="block font-mono text-[10px] uppercase text-[#b4bfeb]">
              Optional Goal for Scout (LLM reads this)
            </label>
            <input
              type="text"
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
              placeholder="e.g. Check for unusually large evening invoices"
              className="w-full rounded-[3px] border hairline bg-[#080e29] px-3 py-1.5 text-[12px] text-[#fff4ef] placeholder:text-[#7c89bd]"
            />
          </div>

          <div className="lg:col-span-4 rounded-[4px] border hairline bg-[#080e29]/70 p-2.5 space-y-1 text-[11px] leading-snug text-[#d9c8c1]">
            <div className="flex items-center gap-1.5 font-mono text-[10px] font-semibold uppercase text-[#8df5d2]">
              <Cpu className="h-3.5 w-3.5" />
              Why Python + Groq LLM together?
            </div>
            <p>
              Real AI agents use <strong>Python tools</strong> for exact math &amp; SHA-256 (LLMs
              hallucinate sums), and the <strong>Groq LLM</strong> to plan, interpret anomalies, and
              write audit verdicts.
            </p>
          </div>
        </div>

        {/* Optional Explicit Peer Delegation (e.g. Data Analyst 2 verifying Data Analyst 1) */}
        <div className="flex flex-wrap items-center gap-3 border-t hairline pt-3.5 text-[11px]">
          <span className="font-mono uppercase text-[10px] text-[#f4c553]">
            Team Assignment:
          </span>
          <select
            value={workerOverride}
            onChange={(e) => setWorkerOverride(e.target.value)}
            className="rounded-[3px] border hairline bg-[#080e29] px-2.5 py-1 font-mono text-[11px] text-[#fff4ef]"
          >
            <option value="">Auto-discover worker (Scout chooses)</option>
            {eligibleWorkers.map((w) => (
              <option key={w.id} value={w.id}>
                Worker: {w.name} ({w.id})
              </option>
            ))}
          </select>
          <select
            value={verifierOverride}
            onChange={(e) => setVerifierOverride(e.target.value)}
            className="rounded-[3px] border hairline bg-[#080e29] px-2.5 py-1 font-mono text-[11px] text-[#fff4ef]"
          >
            <option value="">Auto-discover verifier (Scout chooses)</option>
            {eligibleVerifiers.map((v) => (
              <option key={v.id} value={v.id}>
                Verifier: {v.name} ({v.id})
              </option>
            ))}
          </select>
          <span className="text-[#9aa6d8]">
            Create a second analyst with <code className="font-mono text-[#8df5d2]">verify:report</code> in Human Control to watch peer verification!
          </span>
        </div>
      </div>

      {/* 4-Step Storyboard */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
        <section className="glass-card rounded-[6px] p-5 space-y-3">
          <div className="flex items-center justify-between">
            <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#f4c553]">
              Step 1 · Ask for help
            </span>
            <ArrowRight className="hidden lg:block h-4 w-4 text-[#f4c553]/60" />
          </div>
          <button
            type="button"
            onClick={() => onSelectAgent(activeContract?.requester_id ?? 'agent_scout_01')}
            className="flex items-center gap-2.5 text-left group cursor-pointer"
          >
            <AgentAvatar agentId={activeContract?.requester_id ?? 'agent_scout_01'} size="md" />
            <div>
              <div className="font-display text-2xl leading-none text-[#fff4ef] group-hover:text-[#f4c553]">
                Scout
              </div>
              <div className="font-mono text-[10px] text-[#ecc0b1]">Orchestrator</div>
            </div>
          </button>
          <p className="text-[12px] leading-relaxed text-[#ecd8d0]">
            {scoutPlan ??
              'Scout will plan the audit using Groq, then search the network without human help to hire a worker and an independent auditor.'}
          </p>
          {scoutMode && (
            <div className="inline-flex items-center gap-1 rounded-[3px] border border-[#f4c553]/35 bg-[#362b16]/60 px-2 py-0.5 font-mono text-[9.5px] text-[#fce08d]">
              <Sparkles className="h-2.5 w-2.5" />
              {scoutMode}{scoutMs ? ` · ${scoutMs}ms` : ''}
            </div>
          )}
          {activeContract && (
            <div className="rounded-[4px] border hairline bg-[#080e29]/75 p-2.5 font-mono text-[10.5px] text-[#cfd8fa] space-y-0.5">
              <div>Hired worker: <strong>{activeContract.worker_id}</strong></div>
              <div>Hired auditor: <strong>{activeContract.verifier_id}</strong></div>
            </div>
          )}
        </section>

        <section className="glass-card rounded-[6px] p-5 space-y-3">
          <div className="flex items-center justify-between">
            <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#7ea0ff]">
              Step 2 · Do the math
            </span>
            <ArrowRight className="hidden lg:block h-4 w-4 text-[#f4c553]/60" />
          </div>
          <button
            type="button"
            onClick={() => onSelectAgent(activeContract?.worker_id ?? 'agent_analyst_01')}
            className="flex items-center gap-2.5 text-left group cursor-pointer"
          >
            <AgentAvatar agentId={activeContract?.worker_id ?? 'agent_analyst_01'} size="md" />
            <div>
              <div className="font-display text-2xl leading-none text-[#fff4ef] group-hover:text-[#f4c553]">
                Data Analyst
              </div>
              <div className="font-mono text-[10px] text-[#ecc0b1]">Worker</div>
            </div>
          </button>
          {activeContract ? (
            <>
              <div className="grid grid-cols-2 gap-2 font-mono text-[10.5px]">
                <div className="rounded-[3px] border hairline bg-[#080e29]/75 p-2">
                  <div className="text-[9px] text-[#9aa6d8]">ROWS</div>
                  <div className="font-semibold text-[#fff4ef]">{String(output.row_count ?? '—')}</div>
                </div>
                <div className="rounded-[3px] border hairline bg-[#080e29]/75 p-2">
                  <div className="text-[9px] text-[#9aa6d8]">TOTAL</div>
                  <div className="font-semibold text-[#fff4ef]">{String(output.total_volume ?? '—')}</div>
                </div>
                <div className="rounded-[3px] border hairline bg-[#080e29]/75 p-2">
                  <div className="text-[9px] text-[#9aa6d8]">AVERAGE</div>
                  <div className="font-semibold text-[#fff4ef]">{String(output.mean_value ?? '—')}</div>
                </div>
                <div className="rounded-[3px] border hairline bg-[#080e29]/75 p-2">
                  <div className="text-[9px] text-[#9aa6d8]">&gt; {activeThreshold} BILLS</div>
                  <div className="font-semibold text-[#f4c553]">{String(output.anomaly_count ?? '—')}</div>
                </div>
              </div>
              {analystSummary && (
                <p className="text-[11.5px] leading-relaxed text-[#ecd8d0]">{analystSummary}</p>
              )}
              {analystMode && (
                <div className="inline-flex items-center gap-1 rounded-[3px] border border-[#f4c553]/35 bg-[#362b16]/60 px-2 py-0.5 font-mono text-[9.5px] text-[#fce08d]">
                  <Sparkles className="h-2.5 w-2.5" />
                  {analystMode}{analystMs ? ` · ${analystMs}ms` : ''}
                </div>
              )}
            </>
          ) : (
            <p className="text-[12px] leading-relaxed text-[#ecd8d0]">
              Analyst runs Python over all 1,000 real CSV rows, then uses Groq to turn the exact
              numbers into a plain-English summary.
            </p>
          )}
        </section>

        <section className="glass-card rounded-[6px] p-5 space-y-3">
          <div className="flex items-center justify-between">
            <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#ecc0b1]">
              Step 3 · Verify independently
            </span>
            <ArrowRight className="hidden lg:block h-4 w-4 text-[#f4c553]/60" />
          </div>
          <button
            type="button"
            onClick={() => onSelectAgent(activeContract?.verifier_id ?? 'agent_verifier_01')}
            className="flex items-center gap-2.5 text-left group cursor-pointer"
          >
            <AgentAvatar agentId={activeContract?.verifier_id ?? 'agent_verifier_01'} size="md" />
            <div>
              <div className="font-display text-2xl leading-none text-[#fff4ef] group-hover:text-[#f4c553]">
                Verifier
              </div>
              <div className="font-mono text-[10px] text-[#ecc0b1]">Independent Auditor</div>
            </div>
          </button>
          {activeContract ? (
            <>
              <div className="flex items-center gap-2 rounded-[4px] border hairline bg-[#080e29]/75 p-2.5">
                {report.passed ? (
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-[#6ee7b7]" />
                ) : (
                  <XCircle className="h-4 w-4 shrink-0 text-[#f0626f]" />
                )}
                <span className="font-mono text-[11px] font-semibold text-[#fff4ef]">
                  {report.passed ? 'All 7 numbers matched!' : 'Caught wrong numbers!'}
                </span>
              </div>
              {verifierReason && (
                <p className="text-[11.5px] leading-relaxed text-[#ecd8d0]">{verifierReason}</p>
              )}
              {verifierMode && (
                <div className="inline-flex items-center gap-1 rounded-[3px] border border-[#f4c553]/35 bg-[#362b16]/60 px-2 py-0.5 font-mono text-[9.5px] text-[#fce08d]">
                  <Sparkles className="h-2.5 w-2.5" />
                  {verifierMode}{verifierMs ? ` · ${verifierMs}ms` : ''}
                </div>
              )}
            </>
          ) : (
            <p className="text-[12px] leading-relaxed text-[#ecd8d0]">
              Verifier independently reloads the same CSV, compares every number and the SHA-256
              hash, and asks Groq to write the final audit verdict.
            </p>
          )}
        </section>

        <section className="glass-card rounded-[6px] p-5 space-y-3 border-[#f4c553]/35">
          <div className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#8df5d2]">
            Step 4 · Update trust
          </div>
          <div className="font-display text-2xl leading-none text-[#fff4ef]">
            {activeContract ? (report.passed ? 'Trust went UP' : 'Trust SLASHED') : 'Reward or penalize'}
          </div>
          {activeContract ? (
            <>
              <StatusBadge status={activeContract.status} />
              <p className="text-[12px] leading-relaxed text-[#ecd8d0]">
                {latestTeamwork && latestTeamwork.contract_id === activeContract.id
                  ? `${activeContract.worker_id}'s trust changed from ${latestTeamwork.trust_before[activeContract.worker_id ?? '']?.toFixed(4)} to ${latestTeamwork.trust_after[activeContract.worker_id ?? '']?.toFixed(4)} after the verifier submitted a signed review.`
                  : 'Reputation only changes when the independent auditor signs a review tied to a real finished contract.'}
              </p>
              {activeContract.status !== 'ROLLED_BACK' && (
                <button
                  type="button"
                  disabled={busyAction !== null}
                  onClick={() => onUndoContract(activeContract.id)}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-[4px] border border-[#f4c553]/50 bg-[#f4c553]/15 px-3 py-1.5 font-mono text-[10.5px] font-semibold uppercase text-[#fce08d] hover:bg-[#f4c553]/28 disabled:opacity-50 cursor-pointer"
                >
                  {busyAction === `undo-${activeContract.id}` ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Undo2 className="h-3.5 w-3.5" />
                  )}
                  Undo This Task
                </button>
              )}
            </>
          ) : (
            <p className="text-[12px] leading-relaxed text-[#ecd8d0]">
              Matching numbers earn a small positive trust bump. Mismatched numbers trigger an
              immediate -0.35 slash below the 0.40 hiring floor.
            </p>
          )}
        </section>
      </div>

      {/* Side-by-side Proof Table */}
      {activeContract && Object.keys(expected).length > 0 && (
        <section className="glass-panel rounded-[8px] overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b hairline px-5 py-3.5">
            <div>
              <h2 className="font-display text-2xl text-[#fff4ef]">
                Proof That Nobody Faked the Work (Contract #{shortId(activeContract.id)})
              </h2>
              <p className="text-xs text-[#c7d0f0]">
                Threshold used: <strong>&gt; {activeThreshold}</strong> · Left computed by Data Analyst, right recomputed independently by Verifier.
              </p>
            </div>
            <StatusBadge status={activeContract.status} />
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[12px]">
              <thead className="border-b hairline bg-[#080e29]/80 font-mono text-[10px] uppercase tracking-[0.08em] text-[#9aa6d8]">
                <tr>
                  <th className="px-5 py-2.5">What Was Checked</th>
                  <th className="px-4 py-2.5">Analyst’s Answer</th>
                  <th className="px-4 py-2.5">Verifier’s Own Answer</th>
                  <th className="px-5 py-2.5 text-right">Match?</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#ecc0b1]/10 font-mono text-[11.5px]">
                {VERIFIED_FIELDS.map(({ key, label }) => {
                  const isBad = key in mismatches;
                  return (
                    <tr key={key} className={isBad ? 'bg-[#2a1228]/55' : ''}>
                      <td className="px-5 py-2.5 font-sans text-[#f3ddd5]">{label}</td>
                      <td className="px-4 py-2.5 text-[#fff4ef] break-all">
                        {String(output[key] ?? '—')}
                      </td>
                      <td className="px-4 py-2.5 text-[#d6e2ff] break-all">
                        {String(expected[key] ?? '—')}
                      </td>
                      <td className="px-5 py-2.5 text-right">
                        <StatusBadge status={isBad ? 'MISMATCH' : 'MATCH'} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
