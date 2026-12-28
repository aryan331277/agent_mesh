import {
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Compass,
  Loader2,
  XCircle,
} from 'lucide-react';
import { useState } from 'react';
import type { AgentPublic, DiscoveryFunnelResponse } from '../types';
import { AgentAvatar, StatusBadge } from './ui';

interface JobScenario {
  id: string;
  title: string;
  question: string;
  capability: string;
  permissions: string[];
  minTrust: number;
  excludeAgents: string[];
}

const JOB_SCENARIOS: JobScenario[] = [
  {
    id: 'analyze',
    title: 'Find someone to analyze a sales CSV',
    question: 'Needs skill: data_analysis · Allowed to read data & submit reports · Trust ≥ 0.40',
    capability: 'data_analysis',
    permissions: ['read:dataset', 'submit:report'],
    minTrust: 0.4,
    excludeAgents: [],
  },
  {
    id: 'verify',
    title: 'Find someone to double-check an answer',
    question: 'Needs skill: data_verification · Allowed to read data & verify reports · Trust ≥ 0.40',
    capability: 'data_verification',
    permissions: ['read:dataset', 'verify:report'],
    minTrust: 0.4,
    excludeAgents: [],
  },
  {
    id: 'backup',
    title: 'Simulate what happens if Analyst is blocked',
    question: 'Same CSV job, but excludes agent_analyst_01 so you can see who qualifies next.',
    capability: 'data_analysis',
    permissions: ['read:dataset', 'submit:report'],
    minTrust: 0.4,
    excludeAgents: ['agent_analyst_01'],
  },
];

export function DiscoveryView({
  agents,
  result,
  busyAction,
  onRunDiscovery,
  onSelectAgent,
}: {
  agents: AgentPublic[];
  result: DiscoveryFunnelResponse | null;
  busyAction: string | null;
  onRunDiscovery: (params: {
    required_capability: string;
    required_permissions: string[];
    min_trust: number;
    exclude_agents: string[];
  }) => void;
  onSelectAgent: (id: string) => void;
}) {
  const [activeJob, setActiveJob] = useState<JobScenario>(JOB_SCENARIOS[0]);
  const [showCustom, setShowCustom] = useState(false);
  const [minTrust, setMinTrust] = useState(0.4);
  const [excluded, setExcluded] = useState<string[]>([]);

  const runJob = (job: JobScenario) => {
    setActiveJob(job);
    setMinTrust(job.minTrust);
    setExcluded(job.excludeAgents);
    onRunDiscovery({
      required_capability: job.capability,
      required_permissions: job.permissions,
      min_trust: job.minTrust,
      exclude_agents: job.excludeAgents,
    });
  };

  // Build exact 4-rule checklist rows for EVERY registered agent.
  const evaluatedRows = agents.map((agent) => {
    const isRequester = agent.id === 'agent_scout_01';
    const isExcluded = excluded.includes(agent.id);
    const isActive = agent.status === 'ACTIVE';
    const hasSkill = agent.capabilities.includes(activeJob.capability);
    const hasPerms = activeJob.permissions.every((p) => agent.permissions.includes(p));
    const meetsTrust = agent.trust_score >= minTrust;
    const isWinner = result?.selected?.agent_id === agent.id;
    const isBackup =
      !isWinner && Boolean(result?.candidates.some((c) => c.agent_id === agent.id));

    return {
      agent,
      isRequester,
      isExcluded,
      isActive,
      hasSkill,
      hasPerms,
      meetsTrust,
      passedAll: !isRequester && !isExcluded && isActive && hasSkill && hasPerms && meetsTrust,
      statusLabel: isWinner
        ? 'PICKED'
        : isBackup
          ? 'BACKUP'
          : isRequester
            ? 'ASKING'
            : 'SKIPPED',
    };
  });

  const passedCount = evaluatedRows.filter((r) => r.passedAll).length;

  return (
    <div className="space-y-6">
      {/* Plain-English Question Header */}
      <div className="glass-panel rounded-[8px] p-6 space-y-2">
        <div className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-[#f4c553]">
          Pillar 02 · Autonomous Discovery
        </div>
        <h1 className="font-display text-4xl leading-none text-[#fff4ef]">
          Scout needs to hire a helper. Who should it pick?
        </h1>
        <p className="max-w-3xl text-[13.5px] leading-relaxed text-[#e8d2c9]">
          No human chooses the partner. Click one of the 3 plain-English jobs below — Scout checks
          every agent against <strong>4 simple rules</strong> (active, right skill, right permissions,
          trust ≥ {minTrust.toFixed(2)}) and automatically picks the highest-scoring agent that passes.
        </p>
      </div>

      {/* 3 Big One-Click Job Buttons */}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        {JOB_SCENARIOS.map((job) => {
          const isSelected = activeJob.id === job.id;
          return (
            <button
              key={job.id}
              type="button"
              disabled={busyAction !== null}
              onClick={() => runJob(job)}
              className={`glass-card glass-card-hover flex flex-col justify-between gap-3 rounded-[6px] p-4 text-left cursor-pointer disabled:opacity-50 ${
                isSelected && result ? 'border-[#f4c553]/70 bg-[#182663]/90' : ''
              }`}
            >
              <div className="space-y-1.5">
                <div className="font-display text-2xl leading-tight text-[#fff4ef]">
                  {job.title}
                </div>
                <p className="text-[11.5px] leading-relaxed text-[#cfd8fa]">{job.question}</p>
              </div>
              <div className="flex items-center gap-1.5 font-mono text-[11px] font-semibold text-[#f4c553]">
                {busyAction === 'discover' && isSelected ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Compass className="h-3.5 w-3.5" />
                )}
                Click to run match <ArrowRight className="h-3.5 w-3.5" />
              </div>
            </button>
          );
        })}
      </div>

      {/* Visual 3-Step Funnel Summary */}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <div className="glass-card rounded-[6px] p-4 space-y-1">
          <div className="font-mono text-[10px] uppercase tracking-[0.1em] text-[#9aa6d8]">
            Step 1 · Checked Everyone
          </div>
          <div className="font-display text-3xl text-[#fff4ef]">{agents.length} agents</div>
          <p className="text-xs text-[#cfd8fa]">Every registered agent in the network is evaluated fairly.</p>
        </div>

        <div className="glass-card rounded-[6px] p-4 space-y-1">
          <div className="font-mono text-[10px] uppercase tracking-[0.1em] text-[#9aa6d8]">
            Step 2 · Passed All 4 Rules
          </div>
          <div className="font-display text-3xl text-[#8df5d2]">
            {result ? result.candidates.length : passedCount} qualified
          </div>
          <p className="text-xs text-[#cfd8fa]">
            Active? Has skill? Has permissions? Trust ≥ {minTrust.toFixed(2)}?
          </p>
        </div>

        <div className="glass-card rounded-[6px] border-[#f4c553]/45 p-4 space-y-1">
          <div className="font-mono text-[10px] uppercase tracking-[0.1em] text-[#f4c553]">
            Step 3 · Automatically Picked
          </div>
          {result?.selected ? (
            <button
              type="button"
              onClick={() => onSelectAgent(result.selected!.agent_id)}
              className="flex items-center gap-2 text-left group cursor-pointer"
            >
              <AgentAvatar agentId={result.selected.agent_id} size="sm" status="ACTIVE" />
              <div>
                <div className="font-display text-2xl leading-none text-[#fff4ef] group-hover:text-[#f4c553]">
                  {result.selected.name}
                </div>
                <div className="font-mono text-[10px] text-[#8df5d2]">
                  trust {result.selected.trust_score.toFixed(4)} (highest)
                </div>
              </div>
            </button>
          ) : result ? (
            <div className="font-display text-2xl text-[#ffadb4]">No one qualified</div>
          ) : (
            <div className="font-display text-2xl text-[#b4bfeb]">Click a job above</div>
          )}
        </div>
      </div>

      {/* Plain-English Decision Sentence */}
      {result && (
        <div
          className={`rounded-[6px] border px-5 py-3.5 text-[13px] leading-relaxed ${
            result.selected
              ? 'border-[#6ee7b7]/45 bg-[#143d3b]/55 text-[#d7fff0]'
              : 'border-[#f0626f]/55 bg-[#3d1629]/65 text-[#ffd4d8]'
          }`}
        >
          <strong>Decision: </strong>
          {result.selected
            ? `Scout automatically picked ${result.selected.name} (${result.selected.agent_id}) with trust ${result.selected.trust_score.toFixed(2)}. It skipped ${result.filtered_out_count} other agent(s) that failed a rule below — no human intervened.`
            : `No agent passed all 4 rules (${result.filtered_out_count} skipped). Try lowering the trust floor or picking a different job.`}
        </div>
      )}

      {/* Agent-by-Agent Checklist Table */}
      <section className="glass-panel rounded-[8px] overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b hairline px-5 py-3.5">
          <div>
            <h2 className="font-display text-2xl text-[#fff4ef]">
              Every Agent Checked Against the 4 Rules
            </h2>
            <p className="text-[11.5px] text-[#c7d0f0]">
              Job: <strong>{activeJob.title}</strong> · Click any agent to view its full profile.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setShowCustom((v) => !v)}
            className="inline-flex items-center gap-1 rounded-[3px] border hairline bg-[#080e29]/80 px-2.5 py-1 font-mono text-[10.5px] text-[#ecc0b1] hover:border-[#f4c553]/60 cursor-pointer"
          >
            {showCustom ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
            Customize rules
          </button>
        </div>

        {showCustom && (
          <div className="flex flex-wrap items-center gap-6 border-b hairline bg-[#080e29]/75 px-5 py-3">
            <div className="flex items-center gap-3 font-mono text-[11px]">
              <span className="text-[#b4bfeb]">Min trust floor:</span>
              <input
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={minTrust}
                onChange={(e) => setMinTrust(parseFloat(e.target.value))}
                className="accent-[#f4c553] cursor-pointer"
              />
              <span className="font-semibold text-[#f4c553] w-9">{minTrust.toFixed(2)}</span>
            </div>
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() =>
                onRunDiscovery({
                  required_capability: activeJob.capability,
                  required_permissions: activeJob.permissions,
                  min_trust: minTrust,
                  exclude_agents: excluded,
                })
              }
              className="rounded-[3px] border border-[#f4c553]/65 bg-[#f4c553] px-3 py-1 font-mono text-[10.5px] font-semibold uppercase text-[#080e29] hover:bg-[#ffcf5e] cursor-pointer"
            >
              Re-run with floor {minTrust.toFixed(2)}
            </button>
          </div>
        )}

        <div className="overflow-x-auto">
          <table className="w-full text-left text-[12px]">
            <thead className="border-b hairline bg-[#080e29]/80 font-mono text-[10px] uppercase tracking-[0.08em] text-[#9aa6d8]">
              <tr>
                <th className="px-5 py-3">Agent</th>
                <th className="px-3 py-3 text-center">1. Active?</th>
                <th className="px-3 py-3 text-center">2. Right Skill?</th>
                <th className="px-3 py-3 text-center">3. Permissions?</th>
                <th className="px-3 py-3 text-center">4. Trust ≥ {minTrust.toFixed(2)}?</th>
                <th className="px-5 py-3 text-right">Outcome</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#ecc0b1]/10">
              {evaluatedRows.map((row) => {
                const icon = (ok: boolean) =>
                  ok ? (
                    <CheckCircle2 className="mx-auto h-4 w-4 text-[#6ee7b7]" />
                  ) : (
                    <XCircle className="mx-auto h-4 w-4 text-[#f0626f]" />
                  );

                return (
                  <tr
                    key={row.agent.id}
                    className={
                      row.statusLabel === 'PICKED'
                        ? 'bg-[#f4c553]/10'
                        : 'hover:bg-[#121d4d]/45'
                    }
                  >
                    <td className="px-5 py-3">
                      <button
                        type="button"
                        onClick={() => onSelectAgent(row.agent.id)}
                        className="flex items-center gap-2.5 text-left group cursor-pointer"
                      >
                        <AgentAvatar agentId={row.agent.id} size="sm" status={row.agent.status} />
                        <div>
                          <div className="font-medium text-[#fff4ef] group-hover:text-[#f4c553]">
                            {row.agent.name}
                          </div>
                          <div className="font-mono text-[10px] text-[#9aa6d8]">
                            {row.agent.id} · trust {row.agent.trust_score.toFixed(2)}
                          </div>
                        </div>
                      </button>
                    </td>
                    <td className="px-3 py-3 text-center">
                      {row.isExcluded ? (
                        <span className="font-mono text-[10px] text-[#ffadb4]">EXCLUDED</span>
                      ) : (
                        icon(row.isActive)
                      )}
                    </td>
                    <td className="px-3 py-3 text-center">{icon(row.hasSkill)}</td>
                    <td className="px-3 py-3 text-center">{icon(row.hasPerms)}</td>
                    <td className="px-3 py-3 text-center">
                      <div className="inline-flex flex-col items-center gap-0.5">
                        {icon(row.meetsTrust)}
                        <span className="font-mono text-[9.5px] text-[#b4bfeb]">
                          {row.agent.trust_score.toFixed(2)}
                        </span>
                      </div>
                    </td>
                    <td className="px-5 py-3 text-right">
                      <StatusBadge
                        status={
                          row.statusLabel === 'PICKED'
                            ? 'VERIFIED'
                            : row.statusLabel === 'SKIPPED'
                              ? 'BLOCKED'
                              : row.statusLabel === 'ASKING'
                                ? 'OPEN'
                                : 'SUBMITTED'
                        }
                      />
                      <span className="ml-2 font-mono text-[10px] text-[#c7d0f0]">
                        {row.statusLabel}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
