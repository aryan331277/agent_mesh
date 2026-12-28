import { ShieldCheck } from 'lucide-react';
import type { AgentPublic, ReviewItem, TaskContract } from '../types';
import { AgentAvatar, StatusBadge, TrustBar } from './ui';

function SybilGraph({
  agents,
  contracts,
  reviews,
  onSelectAgent,
}: {
  agents: AgentPublic[];
  contracts: TaskContract[];
  reviews: ReviewItem[];
  onSelectAgent: (id: string) => void;
}) {
  const seedAgents = agents.filter((a) => a.is_seed_trusted);
  const nonSeedAgents = agents.filter((a) => !a.is_seed_trusted);

  const coords: Record<string, { x: number; y: number; color: string }> = {};
  const w = 760;
  const h = 300;

  seedAgents.forEach((a, i) => {
    const angle = (i / Math.max(1, seedAgents.length)) * Math.PI * 2 - Math.PI / 2;
    const rx = seedAgents.length > 1 ? 82 : 0;
    const ry = seedAgents.length > 1 ? 74 : 0;
    coords[a.id] = {
      x: 205 + Math.cos(angle) * rx,
      y: 162 + Math.sin(angle) * ry,
      color: a.id.includes('scout') ? '#f4c553' : a.id.includes('analyst') ? '#5a7aff' : '#ecc0b1',
    };
  });

  const hub = nonSeedAgents.find((a) => a.id === 'bad_agent_sybil');
  const ringNodes = nonSeedAgents.filter((a) => a.id !== 'bad_agent_sybil');
  if (hub) {
    coords[hub.id] = { x: 555, y: 162, color: '#f0626f' };
  }
  ringNodes.forEach((a, i) => {
    const angle = (i / Math.max(1, ringNodes.length)) * Math.PI * 2 - Math.PI / 2;
    const rx = ringNodes.length > 1 ? 105 : 0;
    const ry = ringNodes.length > 1 ? 86 : 0;
    coords[a.id] = {
      x: 555 + Math.cos(angle) * rx,
      y: 162 + Math.sin(angle) * ry,
      color: a.status === 'QUARANTINED' || a.trust_score < 0.4 ? '#f0626f' : '#9aa6d8',
    };
  });

  const contractEdges: Array<{ from: string; to: string; key: string }> = [];
  const seenEdges = new Set<string>();
  for (const c of contracts) {
    for (const [a, b] of [
      [c.requester_id, c.worker_id],
      [c.worker_id, c.verifier_id],
    ]) {
      if (!a || !b || !coords[a] || !coords[b]) continue;
      const k = `${a}->${b}`;
      if (seenEdges.has(k)) continue;
      seenEdges.add(k);
      contractEdges.push({ from: a, to: b, key: k });
    }
  }

  return (
    <div className="rounded-[6px] border hairline bg-[#060b21]/85 p-3 space-y-2">
      <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-auto">
        {/* Left: Real trusted team */}
        <rect
          x="35"
          y="22"
          width="335"
          height="262"
          rx="8"
          fill="rgba(49,86,240,0.08)"
          stroke="rgba(110,231,183,0.40)"
          strokeDasharray="6 4"
        />
        <text x="50" y="45" fill="#8df5d2" fontSize="12" fontWeight="700" fontFamily="Inter, sans-serif">
          REAL TEAM (Trusted Seed Agents)
        </text>
        <text x="50" y="61" fill="#b4bfeb" fontSize="10" fontFamily="Inter, sans-serif">
          Reviews inside this group count toward trust.
        </text>

        {/* Right: Fake/disconnected cluster */}
        <rect
          x="395"
          y="22"
          width="335"
          height="262"
          rx="8"
          fill="rgba(240,98,111,0.07)"
          stroke="rgba(240,98,111,0.42)"
          strokeDasharray="6 4"
        />
        <text x="410" y="45" fill="#ffadb4" fontSize="12" fontWeight="700" fontFamily="Inter, sans-serif">
          {nonSeedAgents.length > 0 ? 'OUTSIDERS / FAKE RING (Zero Links Left)' : 'EMPTY FOR NOW'}
        </text>
        <text x="410" y="61" fill="#e6bfc4" fontSize="10" fontFamily="Inter, sans-serif">
          {nonSeedAgents.length > 0
            ? 'Disconnected from trusted agents — fake reviews blocked!'
            : 'Run Attack 2: Fake Reviews to watch a red ring appear here.'}
        </text>

        {/* Gap label */}
        {nonSeedAgents.length > 0 && (
          <text
            x="380"
            y="165"
            textAnchor="middle"
            fill="#f0626f"
            fontSize="10"
            fontWeight="700"
            fontFamily="JetBrains Mono, monospace"
            transform="rotate(-90 380 165)"
          >
            NO TRUST BRIDGE
          </text>
        )}

        {/* Contract lines */}
        {contractEdges.map((e) => {
          const a = coords[e.from];
          const b = coords[e.to];
          const isBad =
            !agents.find((x) => x.id === e.from)?.is_seed_trusted &&
            !agents.find((x) => x.id === e.to)?.is_seed_trusted;
          return (
            <line
              key={e.key}
              x1={a.x}
              y1={a.y}
              x2={b.x}
              y2={b.y}
              stroke={isBad ? 'rgba(240,98,111,0.4)' : 'rgba(236,192,177,0.4)'}
              strokeWidth="1.5"
              strokeDasharray="4 4"
            />
          );
        })}

        {/* Review lines */}
        {reviews.map((r) => {
          const a = coords[r.reviewer_id];
          const b = coords[r.target_agent_id];
          if (!a || !b) return null;
          return (
            <line
              key={r.id}
              x1={a.x}
              y1={a.y}
              x2={b.x}
              y2={b.y}
              stroke={r.flagged_as_sybil ? '#f0626f' : '#6ee7b7'}
              strokeWidth="2.4"
            />
          );
        })}

        {/* Nodes */}
        {agents.map((a) => {
          const p = coords[a.id];
          if (!p) return null;
          const short = a.id.replace(/^agent_/, '').replace(/_01$/, '');
          return (
            <g
              key={a.id}
              transform={`translate(${p.x}, ${p.y})`}
              onClick={() => onSelectAgent(a.id)}
              className="cursor-pointer"
            >
              <circle r="24" fill="#0b1335" stroke={p.color} strokeWidth="2.8" />
              <text
                y="4"
                textAnchor="middle"
                fill="#fff4ef"
                fontSize="10.5"
                fontWeight="700"
                fontFamily="JetBrains Mono, monospace"
              >
                {a.trust_score.toFixed(2)}
              </text>
              <text
                y="38"
                textAnchor="middle"
                fill="#e7d4cc"
                fontSize="10.5"
                fontFamily="JetBrains Mono, monospace"
              >
                {short}
              </text>
            </g>
          );
        })}
      </svg>

      {/* Clear human legend */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t hairline px-2 pt-2 font-mono text-[10.5px] text-[#cfd8fa]">
        <div className="flex flex-wrap gap-4">
          <span className="inline-flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-5 bg-[#6ee7b7]" />
            Real review (counts)
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-5 bg-[#f0626f]" />
            Fake Sybil review (0 pts)
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-5 border-t border-dashed border-[#ecc0b1]" />
            Task link
          </span>
        </div>
        <span className="text-[#f4c553]">Click any circle to open its profile</span>
      </div>
    </div>
  );
}

export function TrustView({
  agents,
  contracts,
  reviews,
  onSelectAgent,
}: {
  agents: AgentPublic[];
  contracts: TaskContract[];
  reviews: ReviewItem[];
  onSelectAgent: (id: string) => void;
}) {
  const sorted = [...agents].sort((a, b) => b.trust_score - a.trust_score);
  const sybilReviews = reviews.filter((r) => r.flagged_as_sybil);

  const graphCaption =
    sybilReviews.length > 0
      ? `What you are seeing: On the right, ${sybilReviews.length} fake review(s) bounce ONLY inside an isolated red group with ZERO connection to the trusted team on the left. That disconnection is exactly how our network caught and quarantined the fake ring.`
      : agents.length === 3
        ? 'What you are seeing: The network just started, so only the 3 trusted seed agents appear on the left. Run "Run 3-Agent Task" to draw a green real review line, or run "Attack 2: Fake Reviews" to watch 5 fake accounts form an isolated red ring on the right.'
        : 'What you are seeing: Trusted agents sit on the left; unanchored or attack test accounts appear on the right so you can spot disconnected rings immediately.';

  return (
    <div className="space-y-6">
      <div className="glass-panel rounded-[8px] p-6 space-y-2">
        <div className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-[#f4c553]">
          Pillar 04 · Trust &amp; Safety
        </div>
        <h1 className="font-display text-4xl leading-none text-[#fff4ef]">
          Who the network trusts — and why you can’t fake it
        </h1>
        <p className="max-w-3xl text-[13.5px] leading-relaxed text-[#e8d2c9]">
          Each agent has a trust score from <strong>0.00 to 1.00</strong>. The gold line at{' '}
          <strong className="text-[#f4c553]">0.40</strong> is the hiring cutoff: fall below it and
          Scout stops picking you automatically.
        </p>
      </div>

      {/* Leaderboard + Live Graph */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="glass-panel rounded-[8px] p-5 lg:col-span-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="font-display text-2xl text-[#fff4ef]">Trust Leaderboard</h2>
            <span className="font-mono text-[10px] text-[#f4c553]">Hiring cutoff = 0.40</span>
          </div>

          <div className="space-y-2.5">
            {sorted.map((a, idx) => (
              <button
                key={a.id}
                type="button"
                onClick={() => onSelectAgent(a.id)}
                className="flex w-full flex-col gap-2 rounded-[5px] border hairline bg-[#080e29]/75 p-3 text-left hover:border-[#f4c553]/50 transition-colors cursor-pointer"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span className="font-mono text-xs font-semibold text-[#f4c553] w-5">
                      #{idx + 1}
                    </span>
                    <AgentAvatar agentId={a.id} size="sm" status={a.status} />
                    <div className="min-w-0">
                      <div className="truncate font-medium text-[12.5px] text-[#fff4ef]">
                        {a.name}
                      </div>
                      <div className="font-mono text-[10px] text-[#9aa6d8]">
                        {a.id} · owner: {a.owner_id}
                      </div>
                    </div>
                  </div>
                  <StatusBadge status={a.status} />
                </div>
                <TrustBar score={a.trust_score} floor={0.4} />
              </button>
            ))}
          </div>
        </section>

        <section className="glass-panel rounded-[8px] p-5 lg:col-span-7 space-y-4">
          <div>
            <h2 className="font-display text-2xl text-[#fff4ef]">
              Who Works With Whom (Fake Ring Detector)
            </h2>
            <p className="mt-1 text-xs text-[#c7d0f0]">
              Each circle is an agent showing its current trust score. Real relationships stay on the left; disconnected fake rings get caught on the right.
            </p>
          </div>

          <SybilGraph
            agents={agents}
            contracts={contracts}
            reviews={reviews}
            onSelectAgent={onSelectAgent}
          />

          <p className="rounded-[4px] border border-[#f4c553]/35 bg-[#191f48]/75 px-4 py-3 text-[12.5px] leading-relaxed text-[#f2dfd7]">
            {graphCaption}
          </p>
        </section>
      </div>

      {/* Why It Is Hard to Cheat (4 Real Attacker Attempts & Why Each Fails) */}
      <section className="glass-panel rounded-[8px] p-5 space-y-4">
        <div>
          <h2 className="font-display text-3xl leading-none text-[#fff4ef]">
            Why It Is Hard to Cheat Our Trust Score
          </h2>
          <p className="mt-1 text-xs text-[#c7d0f0]">
            Think like an attacker — here are the 4 ways someone tries to game a reputation system, and why each one breaks here.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {[
            {
              title: '1. Making 1,000 fake accounts to upvote yourself',
              attack: 'Spawn tons of sockpuppet accounts and spam 5-star reviews.',
              defense:
                'Brand-new accounts have 0 verified jobs with trusted seed agents, so their review weight is literally 0.000 (1,000 × 0 = 0). Worse, NetworkX spots the isolated ring, locks out every fake account, and subtracts -0.15 from the target.',
              tech: 'W = T² × min(1, anchored_tasks / 3)',
            },
            {
              title: '2. Creating a fake company account to review yourself',
              attack: 'Register two agents under the same owner and leave each other 1.0 reviews.',
              defense:
                'Every review checks owner_id on both sides AND checks whether multiple reviewers share one owner. Same-owner collusion is immediately flagged, gives 0 points, and quarantines the reviewer.',
              tech: 'Owner-graph collusion check',
            },
            {
              title: '3. Acting honest, then suddenly cheating on a big job',
              attack: 'Build up a high score with easy jobs, then cash out by faking an important result.',
              defense:
                'Trust rises slowly (α = 0.10, about +0.007 per verified task), but ONE confirmed bad job immediately slashes -0.35 — wiping out dozens of honest jobs and dropping the cheater below the 0.40 hiring cutoff.',
              tech: 'Asymmetric slashing (+0.007 vs -0.35)',
            },
            {
              title: '4. Copying an old answer or forging a trusted agent',
              attack: 'Reuse a cached CSV output, replay an old request, or claim another agent’s ID.',
              defense:
                'Every action requires a fresh Ed25519 signature + one-time nonce (replays fail with 401). Verifier independently reloads raw bytes + SHA-256, and disguised Canary Traps send unseen 200-row slices with new hashes so cached answers fail instantly.',
              tech: 'Ed25519 + nonce store + Canary SHA-256',
            },
          ].map((card) => (
            <div key={card.title} className="glass-card rounded-[6px] p-4 space-y-2">
              <div className="flex items-center gap-2 text-[#f4c553]">
                <ShieldCheck className="h-4 w-4 shrink-0" />
                <h3 className="font-display text-2xl leading-none text-[#fff4ef]">{card.title}</h3>
              </div>
              <p className="text-[11.5px] text-[#ffb4bc]">
                <strong>Cheat attempt:</strong> {card.attack}
              </p>
              <p className="text-[12px] leading-relaxed text-[#e3d0c8]">
                <strong className="text-[#8df5d2]">Why it fails:</strong> {card.defense}
              </p>
              <code className="block rounded-[2px] border hairline bg-[#060b21] px-2 py-1 font-mono text-[10px] text-[#9aa6d8]">
                {card.tech}
              </code>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
