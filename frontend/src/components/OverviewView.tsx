import {
  ArrowRight,
  Compass,
  Play,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Users,
  Workflow,
} from 'lucide-react';
import { useState } from 'react';
import type { AgentPublic, AttackDemoResponse, NavTab, ReviewItem, TaskContract } from '../types';
import { AgentAvatar, StatusBadge, TrustBar, getAgentRoleMeta } from './ui';

const CORE_IDS = new Set(['agent_scout_01', 'agent_analyst_01', 'agent_verifier_01']);

export function OverviewView({
  agents,
  contracts,
  reviews,
  attackResults,
  busyAction,
  onSelectAgent,
  onNavigate,
  onRunTeamwork,
}: {
  agents: AgentPublic[];
  contracts: TaskContract[];
  reviews: ReviewItem[];
  attackResults: Record<string, AttackDemoResponse>;
  busyAction: string | null;
  onSelectAgent: (id: string) => void;
  onNavigate: (tab: NavTab) => void;
  onRunTeamwork: () => void;
}) {
  const [highlightRoster, setHighlightRoster] = useState(false);

  const coreAgents = agents.filter((a) => CORE_IDS.has(a.id));
  const extraAgents = agents.filter((a) => !CORE_IDS.has(a.id));
  const verifiedCount = contracts.filter((c) => c.status === 'VERIFIED' && !c.is_canary).length;
  const sybilCount = reviews.filter((r) => r.flagged_as_sybil).length;
  const survivedAttacks = Object.values(attackResults).filter((r) => r.survived).length;
  const isFresh = contracts.length === 0 && extraAgents.length === 0;

  const focusRoster = () => {
    const el = document.getElementById('agent-roster');
    el?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    setHighlightRoster(true);
    window.setTimeout(() => setHighlightRoster(false), 1800);
  };

  return (
    <div className="space-y-6">
      {/* Crisp Editorial Hero */}
      <section className="glass-panel rounded-[8px] p-7 md:p-8">
        <div className="flex flex-wrap items-start justify-between gap-6">
          <div className="max-w-2xl space-y-3">
            <div className="inline-flex items-center gap-2 rounded-[3px] border border-[#f4c553]/45 bg-[#362b16]/65 px-2.5 py-1 font-mono text-[10.5px] uppercase tracking-[0.12em] text-[#fce08d]">
              {isFresh ? 'Just started · 3 honest agents ready' : 'Live network running'}
            </div>
            <h1 className="font-display text-4xl leading-[1.04] tracking-tight text-[#fff4ef] md:text-5xl">
              Three AI agents find each other, prove who they are, and earn trust.
            </h1>
            <p className="text-[14px] leading-relaxed text-[#e8d2c9]">
              Every message is signed with Ed25519 keys. One agent hires the others without a human
              picking, they audit a real 1,000-row sales CSV (<code className="font-mono text-[#fce08d]">supermarket_Sales.csv</code>),
              and the network catches impersonation, fake reviews, and bad work.
            </p>
          </div>

          <div className="flex flex-col gap-2.5 sm:flex-row md:flex-col shrink-0">
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() => {
                onRunTeamwork();
                onNavigate('teamwork');
              }}
              className="inline-flex items-center justify-center gap-2 rounded-[4px] border border-[#f4c553]/70 bg-[#f4c553] px-5 py-2.5 text-[13px] font-semibold text-[#080e29] hover:bg-[#ffcf5e] disabled:opacity-50 transition-colors cursor-pointer"
            >
              <Play className="h-4 w-4" />
              Run 3-Agent Task
            </button>
            <button
              type="button"
              onClick={() => onNavigate('attacks')}
              className="inline-flex items-center justify-center gap-2 rounded-[4px] border border-[#f0626f]/60 bg-[#f0626f]/18 px-5 py-2.5 text-[13px] font-medium text-[#ffd4d8] hover:bg-[#f0626f]/30 transition-colors cursor-pointer"
            >
              <ShieldAlert className="h-4 w-4 text-[#ff9ea7]" />
              Try the 3 Attacks
            </button>
          </div>
        </div>

        {/* 4 Live Pulse Numbers */}
        <div className="mt-6 grid grid-cols-2 gap-3 border-t hairline pt-5 md:grid-cols-4">
          {[
            { label: 'Active Agents', value: agents.filter((a) => a.status === 'ACTIVE').length },
            { label: 'Completed Audits', value: verifiedCount },
            { label: 'Attacks Blocked', value: `${survivedAttacks} / 3` },
            { label: 'Fake Reviews Caught', value: sybilCount },
          ].map((stat) => (
            <div key={stat.label} className="rounded-[4px] border hairline bg-[#080e29]/65 px-4 py-3">
              <div className="font-mono text-[10px] uppercase tracking-[0.1em] text-[#9aa6d8]">
                {stat.label}
              </div>
              <div className="mt-1 font-display text-3xl leading-none text-[#fff4ef] tabular-nums">
                {stat.value}
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Core 3 Agent Cards (Clickable -> opens THAT agent's full profile) */}
      <section
        id="agent-roster"
        className={`space-y-3 rounded-[8px] transition-all duration-300 ${
          highlightRoster ? 'ring-2 ring-[#f4c553]/80 ring-offset-4 ring-offset-transparent p-2' : ''
        }`}
      >
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 className="font-display text-3xl leading-none text-[#fff4ef]">
              Pick Any Agent to Open Its Profile
            </h2>
            <p className="mt-1 text-xs text-[#c7d0f0]">
              Shows who owns the agent, what it can do, what is allowed vs denied, its Ed25519 public key, and its full history.
            </p>
          </div>
          <span className="font-mono text-[10.5px] text-[#f4c553]">3 starting agents</span>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          {coreAgents.map((agent) => {
            const role = getAgentRoleMeta(agent.id);
            return (
              <button
                key={agent.id}
                type="button"
                onClick={() => onSelectAgent(agent.id)}
                className="glass-card glass-card-hover flex flex-col justify-between rounded-[6px] p-5 text-left cursor-pointer"
              >
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-3">
                      <AgentAvatar agentId={agent.id} size="lg" status={agent.status} />
                      <div>
                        <h3 className="font-display text-2xl leading-none text-[#fff4ef]">
                          {agent.name}
                        </h3>
                        <div className="mt-1 font-mono text-[11px] text-[#ecc0b1]">
                          Owner: {agent.owner_id} · {role.label}
                        </div>
                      </div>
                    </div>
                    <StatusBadge status={agent.status} />
                  </div>

                  <p className="text-[12px] leading-relaxed text-[#dfd0ca]">{role.bio}</p>

                  <div className="flex flex-wrap gap-1.5">
                    {agent.capabilities.map((cap) => (
                      <span
                        key={cap}
                        className="rounded-[3px] border border-[#5a7aff]/40 bg-[#3156f0]/18 px-2 py-0.5 font-mono text-[10px] text-[#d0deff]"
                      >
                        {cap}
                      </span>
                    ))}
                  </div>
                </div>

                <div className="mt-4 space-y-3 border-t hairline pt-3.5">
                  <TrustBar score={agent.trust_score} floor={0.4} />
                  <div className="flex items-center justify-between font-mono text-[10.5px] text-[#b4bfeb]">
                    <span>{agent.completed_tasks} verified task{agent.completed_tasks === 1 ? '' : 's'}</span>
                    <span className="inline-flex items-center gap-1 text-[#f4c553]">
                      View {agent.name} <ArrowRight className="h-3 w-3" />
                    </span>
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* Extra / Test Attack Agents */}
      {extraAgents.length > 0 && (
        <section className="space-y-3">
          <div className="flex items-center gap-2">
            <Users className="h-4 w-4 text-[#f0626f]" />
            <h2 className="font-display text-2xl text-[#fff4ef]">
              Test Attack &amp; Extra Agents ({extraAgents.length})
            </h2>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {extraAgents.map((agent) => (
              <button
                key={agent.id}
                type="button"
                onClick={() => onSelectAgent(agent.id)}
                className="glass-card glass-card-hover rounded-[6px] p-3.5 text-left space-y-2.5 cursor-pointer"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <AgentAvatar agentId={agent.id} size="sm" status={agent.status} />
                    <div className="min-w-0">
                      <div className="truncate font-mono text-[11.5px] font-semibold text-[#fff2ec]">
                        {agent.id}
                      </div>
                      <div className="truncate font-mono text-[10px] text-[#b4bfeb]">
                        Owner: {agent.owner_id}
                      </div>
                    </div>
                  </div>
                  <StatusBadge status={agent.status} />
                </div>
                <TrustBar score={agent.trust_score} floor={0.4} compact />
                <div className="font-mono text-[10px] text-[#f4c553]">
                  trust {agent.trust_score.toFixed(4)} · open profile
                </div>
              </button>
            ))}
          </div>
        </section>
      )}

      {/* 5-Pillar Architecture Map */}
      <section className="space-y-3">
        <h2 className="font-display text-3xl leading-none text-[#fff4ef]">
          The 5 Parts of the System
        </h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {[
            {
              num: '01',
              title: 'Profiles',
              desc: 'Scroll up and click any agent card to inspect its full profile.',
              Icon: Users,
              onClick: focusRoster,
            },
            {
              num: '02',
              title: 'Discovery',
              desc: 'See how Scout picks a partner automatically using 4 simple rules.',
              Icon: Compass,
              onClick: () => onNavigate('discovery'),
            },
            {
              num: '03',
              title: 'Teamwork',
              desc: 'Watch Scout, Analyst, and Verifier audit a real sales spreadsheet.',
              Icon: Workflow,
              onClick: () => onNavigate('teamwork'),
            },
            {
              num: '04',
              title: 'Trust',
              desc: 'Leaderboard, fake-ring graph, and why cheating fails.',
              Icon: ShieldCheck,
              onClick: () => onNavigate('trust'),
            },
            {
              num: '05',
              title: 'Control',
              desc: 'Stop agents anytime, run canary traps, and undo mistakes.',
              Icon: SlidersHorizontal,
              onClick: () => onNavigate('control'),
            },
          ].map((item) => (
            <button
              key={item.num}
              type="button"
              onClick={item.onClick}
              className="glass-card glass-card-hover flex flex-col gap-2 rounded-[6px] p-4 text-left cursor-pointer"
            >
              <div className="flex items-center justify-between">
                <span className="font-mono text-[10px] font-semibold text-[#f4c553]">
                  {item.num}
                </span>
                <item.Icon className="h-4 w-4 text-[#9aa6d8]" />
              </div>
              <div className="font-display text-2xl leading-none text-[#fff4ef]">
                {item.title}
              </div>
              <p className="text-[11.5px] leading-relaxed text-[#d7c6bf]">{item.desc}</p>
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}
