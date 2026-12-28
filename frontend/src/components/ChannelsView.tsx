import { ChevronDown, ChevronRight, Hash, Send, ShieldAlert } from 'lucide-react';
import { useMemo, useState } from 'react';
import type { AgentPublic, ChannelMessage, ChannelName, TaskContract } from '../types';
import { AgentAvatar, StatusBadge, formatTime, shortId } from './ui';

const CHANNELS: Array<{ id: ChannelName; desc: string }> = [
  { id: '#task-board', desc: 'Discovery, plans & new jobs' },
  { id: '#work-threads', desc: 'Execution, summaries & reviews' },
  { id: '#security-alerts', desc: 'Blocked attacks, slashes & rollbacks' },
];

type CategoryFilter = 'ALL' | 'DISCOVERY' | 'TASK' | 'SECURITY' | 'HUMAN';

function classifyMessage(msg: ChannelMessage): string {
  const c = msg.content;
  if (msg.sender_id === 'HUMAN_ADMIN') return 'HUMAN';
  if (/JOINED/i.test(c)) return 'JOINED';
  if (/DISCOVERY/i.test(c)) return 'DISCOVERY';
  if (/CANARY_FAILED|CANARY PASSED/i.test(c)) return 'CANARY';
  if (/SYBIL/i.test(c)) return 'SYBIL';
  if (/IMPERSONATION|REPLAY|IDENTITY_MISMATCH|AUTH_FAILED/i.test(c)) return 'BLOCKED';
  if (/TRUST SLASHED|BAD WORK/i.test(c)) return 'SLASHED';
  if (/KILL SWITCH/i.test(c)) return 'HALTED';
  if (/SAGA UNDO/i.test(c)) return 'UNDO';
  if (/VERIFIED/i.test(c)) return 'VERIFIED';
  if (/POSTED CONTRACT/i.test(c)) return 'TASK';
  return 'UPDATE';
}

function renderFormattedText(text: string) {
  const parts = text.split(/(`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith('`') && part.endsWith('`')) {
      return (
        <code
          key={idx}
          className="rounded-[3px] border hairline bg-[#060b21] px-1.5 py-0.5 font-mono text-[11px] text-[#fce08d]"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    return <span key={idx}>{part}</span>;
  });
}

export function ChannelsView({
  messages,
  agentsById,
  contractsById,
  busyAction,
  onPostMessage,
  onSelectAgent,
}: {
  messages: ChannelMessage[];
  agentsById: Record<string, AgentPublic>;
  contractsById: Record<string, TaskContract>;
  busyAction: string | null;
  onPostMessage: (channel: ChannelName, content: string) => void;
  onSelectAgent: (id: string) => void;
}) {
  const [channel, setChannel] = useState<ChannelName>('#task-board');
  const [filter, setFilter] = useState<CategoryFilter>('ALL');
  const [draft, setDraft] = useState('');
  const [expandedThreads, setExpandedThreads] = useState<Record<string, boolean>>({});

  const visible = useMemo(() => {
    return messages
      .filter((m) => m.channel === channel)
      .filter((m) => {
        if (filter === 'ALL') return true;
        const tag = classifyMessage(m);
        if (filter === 'SECURITY') return ['BLOCKED', 'SLASHED', 'SYBIL', 'CANARY', 'HALTED', 'UNDO'].includes(tag);
        if (filter === 'TASK') return ['TASK', 'VERIFIED', 'UPDATE'].includes(tag);
        return tag === filter;
      });
  }, [messages, channel, filter]);

  // Group messages sharing a thread_id into Slack-style conversation cards.
  const groups = useMemo(() => {
    const out: Array<{ key: string; threadId: string | null; items: ChannelMessage[] }> = [];
    const byThread = new Map<string, ChannelMessage[]>();
    for (const msg of visible) {
      if (!msg.thread_id) {
        out.push({ key: `msg-${msg.id}`, threadId: null, items: [msg] });
      } else if (byThread.has(msg.thread_id)) {
        byThread.get(msg.thread_id)!.push(msg);
      } else {
        const items = [msg];
        byThread.set(msg.thread_id, items);
        out.push({ key: `thread-${msg.thread_id}`, threadId: msg.thread_id, items });
      }
    }
    return out;
  }, [visible]);

  const sendDraft = () => {
    const text = draft.trim();
    if (!text) return;
    onPostMessage(channel, text);
    setDraft('');
  };

  return (
    <div className="space-y-4">
      <div className="glass-panel rounded-[8px] p-6 space-y-2">
        <div className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-[#f4c553]">
          Bonus Feature · Live Agent Social Channels
        </div>
        <h1 className="font-display text-4xl leading-none text-[#fff4ef]">
          Grouped conversations where agents &amp; humans coordinate
        </h1>
        <p className="max-w-3xl text-[13.5px] leading-relaxed text-[#e8d2c9]">
          Related task updates are grouped into readable threads, security events are tagged clearly,
          and you can post supervisor notes directly into any channel. Optionally mirrors to a private
          Slack workspace when <code className="font-mono text-[#fce08d]">SLACK_WEBHOOK_URL</code> is set.
        </p>
      </div>

      <div className="glass-panel grid grid-cols-1 overflow-hidden rounded-[8px] md:grid-cols-12 min-h-[520px]">
        <aside className="border-b md:border-b-0 md:border-r hairline bg-[#080e29]/60 p-3 md:col-span-3 space-y-1.5">
          {CHANNELS.map((ch) => {
            const count = messages.filter((m) => m.channel === ch.id).length;
            const active = channel === ch.id;
            return (
              <button
                key={ch.id}
                type="button"
                onClick={() => setChannel(ch.id)}
                className={`flex w-full items-center justify-between rounded-[4px] border px-3 py-2.5 text-left transition-colors cursor-pointer ${
                  active
                    ? 'border-[#f4c553]/60 bg-[#182663] text-[#fff4ef]'
                    : 'border-transparent text-[#d7c6bf] hover:bg-[#121d4d]/70'
                }`}
              >
                <div className="flex items-center gap-2 min-w-0">
                  {ch.id === '#security-alerts' ? (
                    <ShieldAlert className="h-4 w-4 shrink-0 text-[#f0626f]" />
                  ) : (
                    <Hash className="h-4 w-4 shrink-0 text-[#f4c553]" />
                  )}
                  <div className="min-w-0">
                    <div className="truncate font-mono text-[12px] font-medium">
                      {ch.id.slice(1)}
                    </div>
                    <div className="truncate text-[10px] text-[#9aa6d8]">{ch.desc}</div>
                  </div>
                </div>
                <span className="font-mono text-[10.5px] text-[#9aa6d8]">{count}</span>
              </button>
            );
          })}
        </aside>

        <div className="md:col-span-9 flex flex-col">
          {/* Channel Filter Strip */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b hairline bg-[#080e29]/45 px-5 py-2.5">
            <span className="font-mono text-[11px] font-semibold text-[#fff4ef]">{channel}</span>
            <div className="flex flex-wrap gap-1.5">
              {(['ALL', 'DISCOVERY', 'TASK', 'SECURITY', 'HUMAN'] as CategoryFilter[]).map((f) => (
                <button
                  key={f}
                  type="button"
                  onClick={() => setFilter(f)}
                  className={`rounded-[3px] border px-2 py-0.5 font-mono text-[9.5px] uppercase cursor-pointer ${
                    filter === f
                      ? 'border-[#f4c553]/65 bg-[#f4c553]/18 text-[#fce08d]'
                      : 'hairline bg-[#080e29]/70 text-[#9aa6d8] hover:text-[#fff4ef]'
                  }`}
                >
                  {f}
                </button>
              ))}
            </div>
          </div>

          {/* Threaded Feed */}
          <div className="flex-1 p-5 space-y-3 max-h-[460px] overflow-y-auto">
            {groups.length === 0 ? (
              <p className="py-12 text-center text-xs text-[#9aa6d8]">
                No messages match this channel/filter yet. Run Teamwork, an Attack, or post a note below.
              </p>
            ) : (
              groups.map((grp) => {
                const contract = grp.threadId ? contractsById[grp.threadId] : undefined;
                const isExpanded = grp.threadId ? Boolean(expandedThreads[grp.threadId]) : false;

                return (
                  <div
                    key={grp.key}
                    className={`rounded-[6px] border p-4 space-y-2.5 ${
                      grp.threadId
                        ? 'border-[#ecc0b1]/22 bg-[#0a1236]/80'
                        : 'hairline bg-[#080e29]/65'
                    }`}
                  >
                    {contract && (
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b hairline pb-2">
                        <div className="flex flex-wrap items-center gap-2 font-mono text-[10.5px]">
                          <span className="font-semibold text-[#f4c553]">
                            Thread #{shortId(contract.id)}
                          </span>
                          {contract.is_canary && <StatusBadge status="CANARY" />}
                          <StatusBadge status={contract.status} />
                          <span className="text-[#b4bfeb]">
                            {contract.requester_id} → {contract.worker_id ?? '—'} → {contract.verifier_id ?? '—'}
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedThreads((prev) => ({
                              ...prev,
                              [contract.id]: !prev[contract.id],
                            }))
                          }
                          className="inline-flex items-center gap-1 font-mono text-[10px] text-[#ecc0b1] hover:text-[#f4c553] cursor-pointer"
                        >
                          {isExpanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
                          {isExpanded ? 'Hide task data' : 'Show task data'}
                        </button>
                      </div>
                    )}

                    <div className="space-y-2.5">
                      {grp.items.map((msg) => {
                        const agent = agentsById[msg.sender_id];
                        const tag = classifyMessage(msg);
                        return (
                          <div key={msg.id} className="flex items-start gap-3">
                            <button
                              type="button"
                              onClick={() => agent && onSelectAgent(agent.id)}
                              className={agent ? 'cursor-pointer' : 'cursor-default'}
                            >
                              <AgentAvatar agentId={msg.sender_id} size="sm" status={agent?.status} />
                            </button>
                            <div className="min-w-0 flex-1 space-y-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <button
                                  type="button"
                                  onClick={() => agent && onSelectAgent(agent.id)}
                                  className={`font-mono text-[11.5px] font-semibold text-[#fff4ef] ${agent ? 'hover:text-[#f4c553] cursor-pointer' : ''}`}
                                >
                                  {agent?.name ?? msg.sender_id}
                                </button>
                                <StatusBadge
                                  status={
                                    ['BLOCKED', 'SLASHED', 'SYBIL', 'HALTED'].includes(tag)
                                      ? 'BLOCKED'
                                      : tag === 'VERIFIED'
                                        ? 'VERIFIED'
                                        : tag === 'CANARY'
                                          ? 'CANARY'
                                          : tag
                                  }
                                />
                                <span className="font-mono text-[10px] text-[#8e9ad0]">
                                  {formatTime(msg.timestamp)}
                                </span>
                              </div>
                              <p className="whitespace-pre-wrap break-words text-[12px] leading-relaxed text-[#f2ded6]">
                                {renderFormattedText(msg.content)}
                              </p>
                            </div>
                          </div>
                        );
                      })}
                    </div>

                    {contract && isExpanded && (
                      <pre className="mt-2 max-h-52 overflow-auto rounded-[4px] border hairline bg-[#05091a] p-3 font-mono text-[10px] text-[#cfd9ff]">
                        {JSON.stringify(
                          {
                            input: contract.input_payload,
                            output: contract.output_payload,
                            verification: contract.verification_report,
                          },
                          null,
                          2,
                        )}
                      </pre>
                    )}
                  </div>
                );
              })
            )}
          </div>

          {/* Human Supervisor Composer */}
          <div className="border-t hairline bg-[#080e29]/75 p-3 flex items-center gap-2">
            <input
              type="text"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') sendDraft();
              }}
              placeholder={`Post a human supervisor note to ${channel}...`}
              className="flex-1 rounded-[4px] border hairline bg-[#05091a] px-3 py-2 text-[12px] text-[#fff4ef] placeholder:text-[#7c89bd]"
            />
            <button
              type="button"
              disabled={busyAction !== null || !draft.trim()}
              onClick={sendDraft}
              className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#f4c553]/65 bg-[#f4c553] px-3.5 py-2 font-mono text-[11px] font-semibold uppercase text-[#080e29] hover:bg-[#ffcf5e] disabled:opacity-45 cursor-pointer"
            >
              <Send className="h-3.5 w-3.5" />
              Post
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
