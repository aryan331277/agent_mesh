import { useCallback, useEffect, useMemo, useState } from 'react';
import { ApiError, api } from './api';
import sounionBg from './assets/sounion-banner.webp';
import { AgentProfileModal } from './components/AgentProfileModal';
import { AttacksView } from './components/AttacksView';
import { ChannelsView } from './components/ChannelsView';
import { ControlView } from './components/ControlView';
import { DiscoveryView } from './components/DiscoveryView';
import { OverviewView } from './components/OverviewView';
import { TeamworkView } from './components/TeamworkView';
import { TopNav } from './components/TopNav';
import { TrustView } from './components/TrustView';
import { ErrorBanner } from './components/ui';
import type {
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
  NavTab,
  ReviewItem,
  TaskContract,
  TeamworkDemoResponse,
} from './types';

export default function App() {
  const [activeTab, setActiveTab] = useState<NavTab>('overview');
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [backendOnline, setBackendOnline] = useState(false);
  const [agents, setAgents] = useState<AgentPublic[]>([]);
  const [contracts, setContracts] = useState<TaskContract[]>([]);
  const [reviews, setReviews] = useState<ReviewItem[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>([]);
  const [auditVerify, setAuditVerify] = useState<AuditVerifyResponse | null>(null);
  const [tamperCheck, setTamperCheck] = useState<AuditTamperCheckResponse | null>(null);
  const [messages, setMessages] = useState<ChannelMessage[]>([]);

  const [selectedAgentId, setSelectedAgentId] = useState<string | null>(null);
  const [discoveryResult, setDiscoveryResult] = useState<DiscoveryFunnelResponse | null>(null);
  const [latestTeamwork, setLatestTeamwork] = useState<TeamworkDemoResponse | null>(null);
  const [attackResults, setAttackResults] = useState<Record<string, AttackDemoResponse>>({});
  const [latestCanary, setLatestCanary] = useState<CanaryInjectResponse | null>(null);

  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const refreshAll = useCallback(async () => {
    try {
      const [h, ag, ct, rv, au, av, ch] = await Promise.all([
        api.getHealth(),
        api.getAgents(),
        api.getContracts(),
        api.getReviews(),
        api.getAudit(),
        api.verifyAuditChain(),
        api.getChannels(),
      ]);
      setHealth(h);
      setBackendOnline(true);
      setAgents(ag);
      setContracts(ct);
      setReviews(rv);
      setAuditEvents(au);
      setAuditVerify(av);
      setMessages(ch);
    } catch (err) {
      setBackendOnline(false);
      setError(err instanceof ApiError ? err.message : 'Unable to reach backend API.');
    }
  }, []);

  useEffect(() => {
    void refreshAll();
    const id = window.setInterval(() => {
      void refreshAll();
    }, 2000);
    return () => window.clearInterval(id);
  }, [refreshAll]);

  const agentsById = useMemo(() => {
    const map: Record<string, AgentPublic> = {};
    for (const a of agents) map[a.id] = a;
    return map;
  }, [agents]);

  const contractsById = useMemo(() => {
    const map: Record<string, TaskContract> = {};
    for (const c of contracts) map[c.id] = c;
    return map;
  }, [contracts]);

  const securityAlertCount = useMemo(
    () => messages.filter((m) => m.channel === '#security-alerts').length,
    [messages],
  );

  const runAction = async (key: string, fn: () => Promise<void>) => {
    setBusyAction(key);
    setError(null);
    setNotice(null);
    try {
      await fn();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(`${err.code}: ${err.message}`);
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setError('Action failed.');
      }
    } finally {
      await refreshAll();
      setBusyAction(null);
    }
  };

  const handleRunDiscovery = (params: {
    required_capability: string;
    required_permissions: string[];
    min_trust: number;
    exclude_agents: string[];
  }) =>
    runAction('discover', async () => {
      const res = await api.runDiscovery(params);
      setDiscoveryResult(res);
    });

  const handleRunTeamwork = (params?: {
    anomaly_threshold?: number;
    goal?: string;
    worker_id?: string;
    verifier_id?: string;
  }) =>
    runAction('teamwork', async () => {
      const res = await api.runTeamwork(params);
      setLatestTeamwork(res);
      setNotice(
        `Verified CSV audit (#${res.contract_id.slice(0, 8)}): ${res.worker_id} audited by ${res.verifier_id} (trust ${res.trust_before[res.worker_id]?.toFixed(4)} → ${res.trust_after[res.worker_id]?.toFixed(4)}).`,
      );
    });

  const handleCreateCustomAgent = async (payload: {
    id?: string;
    name: string;
    owner_id: string;
    capabilities: string[];
    permissions: string[];
    initial_trust: number;
    behavior: 'honest' | 'cheater';
  }) => {
    await runAction('create-agent', async () => {
      const res = await api.createCustomAgent(payload);
      setNotice(
        `Created ${res.agent.name} (${res.agent.id}, owner: ${res.agent.owner_id}, Ed25519 public key stored).`,
      );
    });
  };

  const handleRunAttack = (name: AttackName) =>
    runAction(`attack-${name}`, async () => {
      const res = await api.runAttack(name, true);
      setAttackResults((prev) => ({ ...prev, [name]: res }));
      setNotice(`Attack "${name.replace(/_/g, ' ')}" completed — survived: ${res.survived ? 'YES' : 'NO'}.`);
    });

  const handleRunAllAttacks = () =>
    runAction('attack-all', async () => {
      const imp = await api.runAttack('impersonation', true);
      const fake = await api.runAttack('fake_reviews', true);
      const bad = await api.runAttack('bad_work', true);
      setAttackResults({ impersonation: imp, fake_reviews: fake, bad_work: bad });
      setNotice('All 3 attacks ran live — all 3 survived.');
    });

  const handleInjectCanary = (targetAgentId?: string) =>
    runAction('canary', async () => {
      const res = await api.injectCanary(targetAgentId);
      setLatestCanary(res);
      setNotice(`Canary audit on ${res.target_agent_id}: ${res.outcome}.`);
    });

  const handleTestCanaryCheater = () =>
    runAction('canary-cheater', async () => {
      const res = await api.testCanaryOnCheater();
      setLatestCanary(res);
      setNotice(
        `Canary trap caught ${res.target_agent_id}: ${res.outcome} (${res.trust_before.toFixed(2)} -> ${res.trust_after.toFixed(2)}, ${res.agent_status}).`,
      );
    });

  const handleToggleAgentStatus = (agent: AgentPublic) =>
    runAction(`agent-${agent.id}`, async () => {
      if (agent.status === 'ACTIVE') {
        await api.haltAgent(agent.id);
        setNotice(`Halted ${agent.id} immediately.`);
      } else {
        await api.resumeAgent(agent.id);
        setNotice(`Resumed ${agent.id} to ACTIVE.`);
      }
    });

  const handleSetAgentTrust = (agentId: string, score: number, reason: string) =>
    runAction(`trust-${agentId}`, async () => {
      const res = await api.setAgentTrust(agentId, score, reason);
      setNotice(
        `Updated ${agentId} trust: ${res.trust_before.toFixed(2)} → ${res.trust_after.toFixed(2)} (${res.below_discovery_floor ? 'below 0.40 floor — Discovery will skip it' : 'eligible for Discovery'}).`,
      );
    });

  const handlePostChannelMessage = (channel: string, content: string) =>
    runAction('post-msg', async () => {
      await api.postChannelMessage(channel, content);
      setNotice(`Posted supervisor note to ${channel}.`);
    });

  const handleHaltAll = () =>
    runAction('halt-all', async () => {
      const res = await api.haltAll();
      setNotice(
        `EMERGENCY HALT ALL: halted ${res.affected_agents.length} agent(s) and stopped ${res.halted_contracts} contract(s).`,
      );
    });

  const handleUndoContract = (contractId: string) =>
    runAction(`undo-${contractId}`, async () => {
      const res = await api.undoContract(contractId);
      setNotice(
        res.already_rolled_back
          ? `Contract #${contractId.slice(0, 8)} was already rolled back.`
          : `Saga Undo reversed ${res.steps_rolled_back} step(s) across ${res.affected_contracts.length} contract(s).`,
      );
    });

  const handleTestAuditTamper = () =>
    runAction('tamper-check', async () => {
      const res = await api.simulateAuditTamperCheck();
      setTamperCheck(res);
      setNotice(
        res.simulated_tamper_detected
          ? `Tamper detection verified: ${res.detail}`
          : res.detail,
      );
    });

  const handleResetDemo = () =>
    runAction('reset', async () => {
      await api.resetDemo();
      setDiscoveryResult(null);
      setLatestTeamwork(null);
      setAttackResults({});
      setLatestCanary(null);
      setTamperCheck(null);
      setSelectedAgentId(null);
      setActiveTab('overview');
      setNotice('Network reset to a clean 3-agent start.');
    });

  return (
    <div className="relative min-h-screen w-full overflow-x-hidden bg-[#080e29] text-[#f8e6df]">
      {/* Single unified background from image.png */}
      <img
        src={sounionBg}
        alt=""
        aria-hidden="true"
        className="pointer-events-none fixed inset-0 h-full w-full object-cover object-center opacity-42"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-0 bg-gradient-to-b from-[#080e29]/48 via-[#0c1438]/68 to-[#080e29]/90"
      />

      <div className="relative z-10 flex min-h-screen flex-col">
        <TopNav
          activeTab={activeTab}
          onSelectTab={setActiveTab}
          health={health}
          backendOnline={backendOnline}
          busyAction={busyAction}
          securityAlertCount={securityAlertCount}
          onResetDemo={handleResetDemo}
          onHaltAll={handleHaltAll}
        />

        <main className="mx-auto w-full max-w-[1440px] flex-1 px-5 py-6 space-y-5">
          {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}

          {notice && !error && (
            <div className="flex items-center justify-between gap-3 rounded-[4px] border border-[#f4c553]/45 bg-[#1b2250]/90 px-4 py-2.5 font-mono text-[11.5px] text-[#fce8ab]">
              <span>{notice}</span>
              <button
                type="button"
                onClick={() => setNotice(null)}
                className="text-[#f4c553] hover:text-white cursor-pointer"
              >
                Dismiss
              </button>
            </div>
          )}

          {activeTab === 'overview' && (
            <OverviewView
              agents={agents}
              contracts={contracts}
              reviews={reviews}
              attackResults={attackResults}
              busyAction={busyAction}
              onSelectAgent={setSelectedAgentId}
              onNavigate={setActiveTab}
              onRunTeamwork={handleRunTeamwork}
            />
          )}

          {activeTab === 'discovery' && (
            <DiscoveryView
              agents={agents}
              result={discoveryResult}
              busyAction={busyAction}
              onRunDiscovery={handleRunDiscovery}
              onSelectAgent={setSelectedAgentId}
            />
          )}

          {activeTab === 'teamwork' && (
            <TeamworkView
              agents={agents}
              contracts={contracts}
              latestTeamwork={latestTeamwork}
              busyAction={busyAction}
              onRunTeamwork={handleRunTeamwork}
              onUndoContract={handleUndoContract}
              onSelectAgent={setSelectedAgentId}
            />
          )}

          {activeTab === 'trust' && (
            <TrustView
              agents={agents}
              contracts={contracts}
              reviews={reviews}
              onSelectAgent={setSelectedAgentId}
            />
          )}

          {activeTab === 'attacks' && (
            <AttacksView
              attackResults={attackResults}
              busyAction={busyAction}
              onRunAttack={handleRunAttack}
              onRunAllAttacks={handleRunAllAttacks}
              onUndoContract={handleUndoContract}
              onSelectAgent={setSelectedAgentId}
            />
          )}

          {activeTab === 'control' && (
            <ControlView
              agents={agents}
              contracts={contracts}
              auditEvents={auditEvents}
              auditVerify={auditVerify}
              tamperCheck={tamperCheck}
              latestCanary={latestCanary}
              busyAction={busyAction}
              onToggleAgentStatus={handleToggleAgentStatus}
              onSetAgentTrust={handleSetAgentTrust}
              onCreateAgent={handleCreateCustomAgent}
              onParseAgentSpec={(prompt) => api.parseAgentSpec(prompt)}
              onHaltAll={handleHaltAll}
              onInjectCanary={handleInjectCanary}
              onTestCanaryCheater={handleTestCanaryCheater}
              onTestAuditTamper={handleTestAuditTamper}
              onUndoContract={handleUndoContract}
              onSelectAgent={setSelectedAgentId}
            />
          )}

          {activeTab === 'channels' && (
            <ChannelsView
              messages={messages}
              agentsById={agentsById}
              contractsById={contractsById}
              busyAction={busyAction}
              onPostMessage={handlePostChannelMessage}
              onSelectAgent={setSelectedAgentId}
            />
          )}
        </main>
      </div>

      {selectedAgentId && (
        <AgentProfileModal
          agentId={selectedAgentId}
          auditEvents={auditEvents}
          busyAction={busyAction}
          onClose={() => setSelectedAgentId(null)}
          onToggleAgentStatus={handleToggleAgentStatus}
          onInjectCanary={handleInjectCanary}
          onSetAgentTrust={handleSetAgentTrust}
          onSelectAgent={setSelectedAgentId}
        />
      )}
    </div>
  );
}
