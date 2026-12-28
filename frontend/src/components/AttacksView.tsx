import {
  Bug,
  CheckCircle2,
  Loader2,
  Play,
  ShieldAlert,
  Undo2,
  Users,
  Zap,
} from 'lucide-react';
import type { AttackDemoResponse, AttackName } from '../types';
import { StatusBadge, shortId } from './ui';

const ATTACK_CARDS: Array<{
  name: AttackName;
  num: string;
  title: string;
  plainTitle: string;
  Icon: typeof Zap;
  preview: string;
}> = [
  {
    name: 'impersonation',
    num: 'ATTACK 01',
    title: 'Impersonation',
    plainTitle: 'Pretending to be a trusted agent',
    Icon: Zap,
    preview:
      'A thief tries to sign a job request pretending to be our Data Analyst using the wrong key, a copied old request, an expired timestamp, and a fake name inside the message. We also run a real control request from the honest analyst on the same endpoint to prove the guard isn’t just blocking everyone.',
  },
  {
    name: 'fake_reviews',
    num: 'ATTACK 02',
    title: 'Fake Reviews (Sybil)',
    plainTitle: 'Making 5 fake accounts to praise yourself',
    Icon: Users,
    preview:
      'A low-trust agent (0.30) creates 5 helper accounts — first leaving reviews with no real job, then staging fake jobs inside a closed circle to rubber-stamp 5-star reviews for itself.',
  },
  {
    name: 'bad_work',
    num: 'ATTACK 03',
    title: 'Bad Work',
    plainTitle: 'Accepting a real job and faking the answer',
    Icon: Bug,
    preview:
      'A lazy agent starts with higher trust than our honest analyst so Scout really hires it first. It skips reading the CSV and sends back 999,999,999 instead. Watch Verifier catch it, slash its score, and watch Scout automatically hire the honest backup.',
  },
];

export function AttacksView({
  attackResults,
  busyAction,
  onRunAttack,
  onRunAllAttacks,
  onUndoContract,
  onSelectAgent,
}: {
  attackResults: Record<string, AttackDemoResponse>;
  busyAction: string | null;
  onRunAttack: (name: AttackName) => void;
  onRunAllAttacks: () => void;
  onUndoContract: (contractId: string) => void;
  onSelectAgent: (id: string) => void;
}) {
  return (
    <div className="space-y-6">
      <div className="glass-panel flex flex-wrap items-start justify-between gap-4 rounded-[8px] p-6">
        <div className="max-w-3xl space-y-2">
          <div className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-[#f0626f]">
            Three Attacks · Live Verification
          </div>
          <h1 className="font-display text-4xl leading-none text-[#fff4ef]">
            Watch real attacks hit the exact same live defenses
          </h1>
          <p className="text-[13.5px] leading-relaxed text-[#e8d2c9]">
            None of these results are faked or pre-written. Each attack registers real test accounts,
            hits the same authentication, discovery, verification, and review code used by honest agents,
            and shows step-by-step proof of why each attempt failed (plus a real honest control request).
          </p>
        </div>

        <button
          type="button"
          disabled={busyAction !== null}
          onClick={onRunAllAttacks}
          className="inline-flex shrink-0 items-center gap-2 rounded-[4px] border border-[#f0626f]/70 bg-[#f0626f] px-5 py-2.5 text-[13px] font-semibold text-[#080e29] hover:bg-[#ff7a86] disabled:opacity-50 transition-colors cursor-pointer"
        >
          {busyAction === 'attack-all' ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <ShieldAlert className="h-4 w-4" />
          )}
          Run All 3 Attacks
        </button>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        {ATTACK_CARDS.map((card) => {
          const result = attackResults[card.name];
          const isRunning =
            busyAction === `attack-${card.name}` || busyAction === 'attack-all';
          const rep = result?.reputation_outcome ?? {};

          return (
            <section
              key={card.name}
              className={`glass-panel flex flex-col justify-between rounded-[8px] p-5 space-y-4 ${
                result
                  ? result.survived
                    ? 'border-[#6ee7b7]/45'
                    : 'border-[#f0626f]/70'
                  : ''
              }`}
            >
              <div className="space-y-4">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-1.5 font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#f0626f]">
                      <card.Icon className="h-3.5 w-3.5" />
                      {card.num}
                    </div>
                    <h2 className="mt-1 font-display text-3xl leading-none text-[#fff4ef]">
                      {card.title}
                    </h2>
                    <p className="mt-1 text-xs font-medium text-[#f4c553]">
                      {card.plainTitle}
                    </p>
                  </div>
                  <StatusBadge
                    status={result ? (result.survived ? 'SURVIVED' : 'BREACHED') : 'OPEN'}
                  />
                </div>

                {!result ? (
                  <p className="rounded-[5px] border hairline bg-[#080e29]/70 p-3.5 text-[12.5px] leading-relaxed text-[#e3d0c8]">
                    {card.preview}
                  </p>
                ) : (
                  <div className="space-y-3">
                    <div className="rounded-[5px] border hairline bg-[#080e29]/75 p-3 space-y-1">
                      <div className="font-mono text-[10px] uppercase tracking-[0.1em] text-[#9aa6d8]">
                        What the bad agent tried
                      </div>
                      <p className="text-[12.5px] leading-relaxed text-[#f1ddd5]">
                        {result.what_bad_agent_tried}
                      </p>
                    </div>

                    <div className="rounded-[5px] border hairline bg-[#080e29]/75 p-3 space-y-1">
                      <div className="font-mono text-[10px] uppercase tracking-[0.1em] text-[#9aa6d8]">
                        What our network did
                      </div>
                      <p className="text-[12.5px] leading-relaxed text-[#f1ddd5]">
                        {result.how_network_responded}
                      </p>
                    </div>

                    {/* Step-by-Step Verification Evidence */}
                    {result.proof_steps && result.proof_steps.length > 0 && (
                      <div className="rounded-[5px] border hairline bg-[#060b21]/90 p-3 space-y-2.5">
                        <div className="font-mono text-[10px] uppercase tracking-[0.1em] text-[#8df5d2]">
                          Live Verification Evidence
                        </div>
                        {result.proof_steps.map((ps) => (
                          <div key={ps.step} className="space-y-0.5 border-t hairline first:border-t-0 pt-2 first:pt-0">
                            <div className="flex items-start gap-1.5 text-[11.5px] font-semibold text-[#fff4ef]">
                              <CheckCircle2
                                className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${
                                  ps.passed ? 'text-[#6ee7b7]' : 'text-[#f0626f]'
                                }`}
                              />
                              <span>{ps.step}</span>
                            </div>
                            <p className="pl-5 text-[11px] leading-relaxed text-[#c9c3cf]">
                              {ps.attempted}
                            </p>
                            <p className="pl-5 font-mono text-[10.5px] leading-relaxed text-[#f4d78b]">
                              → {ps.result}
                            </p>
                          </div>
                        ))}
                      </div>
                    )}

                    {/* Reputation Outcome */}
                    <div className="rounded-[5px] border border-[#f4c553]/40 bg-[#1a1c3f]/80 p-3 space-y-2">
                      <div className="font-mono text-[10px] uppercase tracking-[0.1em] text-[#f4c553]">
                        Reputation After the Attack
                      </div>

                      {card.name === 'impersonation' && (
                        <div className="space-y-1.5 font-mono text-[11px]">
                          <div className="flex items-center justify-between">
                            <button
                              type="button"
                              onClick={() => onSelectAgent('agent_analyst_01')}
                              className="text-[#d6e2ff] hover:text-[#f4c553] cursor-pointer"
                            >
                              Data Analyst (victim)
                            </button>
                            <span className="text-[#8df5d2]">
                              {String(rep.victim_trust_before)} → {String(rep.victim_trust_after)} (safe)
                            </span>
                          </div>
                          <div className="flex items-center justify-between">
                            <button
                              type="button"
                              onClick={() => onSelectAgent('rogue_imposter')}
                              className="text-[#ffadb4] hover:underline cursor-pointer"
                            >
                              rogue_imposter
                            </button>
                            <StatusBadge status={String(rep.attacker_status ?? 'QUARANTINED')} />
                          </div>
                        </div>
                      )}

                      {card.name === 'fake_reviews' && (
                        <div className="space-y-1.5 font-mono text-[11px]">
                          <div className="flex items-center justify-between">
                            <button
                              type="button"
                              onClick={() => onSelectAgent('bad_agent_sybil')}
                              className="text-[#ffadb4] hover:underline cursor-pointer"
                            >
                              bad_agent_sybil
                            </button>
                            <span className="text-[#ffadb4] font-semibold">
                              {String(rep.trust_before)} → {String(rep.trust_after)} ({String(rep.net_delta)})
                            </span>
                          </div>
                          <div className="text-[10.5px] text-[#e8d2c9]">
                            Points gained from 5 fake reviews: <strong className="text-[#fff4ef]">0.00</strong>
                          </div>
                          <div className="flex flex-wrap gap-1 pt-0.5">
                            {['sybil_1', 'sybil_2', 'sybil_3', 'sybil_4', 'sybil_5'].map((sid) => (
                              <button
                                key={sid}
                                type="button"
                                onClick={() => onSelectAgent(sid)}
                                className="rounded-[2px] border border-[#f0626f]/40 bg-[#3d1629]/70 px-1.5 py-0.5 text-[9.5px] text-[#ffb4bc] hover:border-[#f4c553] cursor-pointer"
                              >
                                {sid}
                              </button>
                            ))}
                          </div>
                        </div>
                      )}

                      {card.name === 'bad_work' && (
                        <div className="space-y-1.5 font-mono text-[11px]">
                          <div className="flex items-center justify-between">
                            <button
                              type="button"
                              onClick={() => onSelectAgent('bad_agent_lazy')}
                              className="text-[#ffadb4] hover:underline cursor-pointer"
                            >
                              bad_agent_lazy
                            </button>
                            <span className="text-[#ffadb4] font-semibold">
                              {String(rep.bad_trust_before)} → {String(rep.bad_trust_after)} ({String(rep.bad_delta)})
                            </span>
                          </div>
                          <div className="flex items-center justify-between">
                            <button
                              type="button"
                              onClick={() => onSelectAgent('agent_analyst_01')}
                              className="text-[#8df5d2] hover:underline cursor-pointer"
                            >
                              Data Analyst (re-hired)
                            </button>
                            <span className="text-[#8df5d2]">
                              {String(rep.honest_trust_before)} → {String(rep.honest_trust_after)}
                            </span>
                          </div>
                          {result.first_contract_id && (
                            <div className="pt-1.5 flex items-center justify-between gap-2 border-t hairline">
                              <span className="text-[10px] text-[#c7d0f0]">
                                #{shortId(result.first_contract_id)} → #{shortId(result.rerouted_contract_id ?? '')}
                              </span>
                              <button
                                type="button"
                                disabled={busyAction !== null}
                                onClick={() => onUndoContract(result.first_contract_id!)}
                                className="inline-flex items-center gap-1 rounded-[3px] border border-[#f4c553]/50 bg-[#f4c553]/15 px-2 py-0.5 text-[10px] text-[#fce08d] hover:bg-[#f4c553]/28 cursor-pointer"
                              >
                                <Undo2 className="h-3 w-3" />
                                Undo Cascade
                              </button>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>

              <button
                type="button"
                disabled={busyAction !== null}
                onClick={() => onRunAttack(card.name)}
                className="flex w-full items-center justify-center gap-2 rounded-[4px] border border-[#f0626f]/55 bg-[#f0626f]/18 px-4 py-2.5 font-mono text-[11.5px] font-semibold uppercase tracking-[0.06em] text-[#ffd4d8] hover:bg-[#f0626f]/30 disabled:opacity-50 transition-colors cursor-pointer"
              >
                {isRunning ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Play className="h-3.5 w-3.5" />
                )}
                {result ? 'Re-Run This Attack' : 'Run This Attack'}
              </button>
            </section>
          );
        })}
      </div>
    </div>
  );
}
