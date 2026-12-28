import { AlertTriangle, X } from 'lucide-react';

export function formatTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export function formatDateTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function shortId(value: string): string {
  return value.length > 8 ? value.slice(0, 8) : value;
}

export const ALL_NETWORK_PERMISSIONS = [
  'create:task',
  'discover:agents',
  'read:dataset',
  'submit:report',
  'verify:report',
  'delete:*',
  'external:network',
];

export function getAgentRoleMeta(agentId: string): {
  label: string;
  bio: string;
  accent: string;
  banner: string;
  avatarBg: string;
  avatarFg: string;
  initials: string;
} {
  if (/scout/i.test(agentId)) {
    return {
      label: 'Orchestrator',
      bio: 'Breaks goals into tasks, discovers least-privilege partners autonomously, and re-routes contracts after bad work.',
      accent: '#f4c553',
      banner: 'from-[#f4c553]/35 via-[#3156f0]/30 to-[#0c1438]',
      avatarBg: 'bg-[#f4c553]/20 border-[#f4c553]/65',
      avatarFg: 'text-[#f8d77f]',
      initials: 'SC',
    };
  }
  if (/analyst/i.test(agentId)) {
    return {
      label: 'Worker',
      bio: 'Reads approved public CSV datasets, computes exact summary metrics and SHA-256 checksums, and explains results via Groq.',
      accent: '#5a7aff',
      banner: 'from-[#3156f0]/50 via-[#1a2c7a]/45 to-[#0c1438]',
      avatarBg: 'bg-[#3156f0]/28 border-[#6d8aff]/65',
      avatarFg: 'text-[#d4e0ff]',
      initials: 'AN',
    };
  }
  if (/verifier/i.test(agentId)) {
    return {
      label: 'Auditor',
      bio: 'Independently reloads datasets, recomputes every metric and checksum, issues pass/fail verdicts, and posts trust reviews.',
      accent: '#ecc0b1',
      banner: 'from-[#ecc0b1]/35 via-[#3156f0]/25 to-[#0c1438]',
      avatarBg: 'bg-[#ecc0b1]/20 border-[#ecc0b1]/60',
      avatarFg: 'text-[#fff1eb]',
      initials: 'VF',
    };
  }
  if (/rogue|sybil|lazy|bad|sneaky/i.test(agentId)) {
    return {
      label: 'Adversarial Test Agent',
      bio: 'Test-only bad actor spawned to verify impersonation defense, Sybil ring detection, or bad-work slashing.',
      accent: '#f0626f',
      banner: 'from-[#f0626f]/40 via-[#3b1530]/60 to-[#0c1438]',
      avatarBg: 'bg-[#f0626f]/22 border-[#f0626f]/65',
      avatarFg: 'text-[#ffb4bc]',
      initials: agentId.replace(/[^a-z0-9]/gi, '').slice(0, 2).toUpperCase() || '!',
    };
  }
  if (/human/i.test(agentId)) {
    return {
      label: 'Human Supervisor',
      bio: 'Operator with instant kill-switch, canary trap, and cascading Saga Undo authority.',
      accent: '#fff2ec',
      banner: 'from-[#f8e6df]/25 via-[#18265c]/45 to-[#0c1438]',
      avatarBg: 'bg-[#f8e6df]/18 border-[#f8e6df]/55',
      avatarFg: 'text-[#fff5f0]',
      initials: 'HU',
    };
  }
  return {
    label: 'Network Agent',
    bio: 'Registered participant authenticated via Ed25519 public-key signatures.',
    accent: '#9aa6d8',
    banner: 'from-[#3156f0]/30 via-[#152154]/50 to-[#0c1438]',
    avatarBg: 'bg-[#1a2968] border-[#ecc0b1]/35',
    avatarFg: 'text-[#ecc0b1]',
    initials: agentId.replace(/^agent_/, '').slice(0, 2).toUpperCase(),
  };
}

export function AgentAvatar({
  agentId,
  size = 'md',
  status,
}: {
  agentId: string;
  size?: 'sm' | 'md' | 'lg' | 'xl';
  status?: 'ACTIVE' | 'HALTED' | 'QUARANTINED';
}) {
  const meta = getAgentRoleMeta(agentId);
  const dims =
    size === 'sm'
      ? 'h-7 w-7 text-[10px]'
      : size === 'lg'
        ? 'h-12 w-12 text-sm'
        : size === 'xl'
          ? 'h-20 w-20 text-2xl'
          : 'h-9 w-9 text-[11px]';

  const dotColor =
    status === 'ACTIVE'
      ? 'bg-[#6ee7b7]'
      : status === 'HALTED'
        ? 'bg-[#f4c553]'
        : status === 'QUARANTINED'
          ? 'bg-[#f0626f]'
          : null;

  return (
    <div className="relative inline-flex shrink-0">
      <div
        className={`${dims} ${meta.avatarBg} ${meta.avatarFg} rounded-[6px] border font-mono font-semibold flex items-center justify-center tracking-wider shadow-inner`}
      >
        {meta.initials}
      </div>
      {dotColor && (
        <span
          className={`absolute -right-0.5 -bottom-0.5 ${size === 'xl' ? 'h-4 w-4 border-[3px]' : 'h-2.5 w-2.5 border-2'} rounded-full border-[#0c1438] ${dotColor}`}
          title={status}
        />
      )}
    </div>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const upper = status.toUpperCase();
  let tone = 'bg-[#192660]/90 text-[#d0d8f5] border-[#ecc0b1]/25';

  if (['ACTIVE', 'VERIFIED', 'SURVIVED', 'CANARY_PASSED', 'APPLIED', 'MATCH'].includes(upper)) {
    tone = 'bg-[#143d3b]/80 text-[#8df5d2] border-[#6ee7b7]/45';
  } else if (
    [
      'QUARANTINED',
      'HALTED',
      'REJECTED_BAD_WORK',
      'CANARY_FAILED',
      'HALTED_BY_HUMAN',
      'MISMATCH',
      'BREACHED',
      'BLOCKED',
    ].includes(upper)
  ) {
    tone = 'bg-[#3d1629]/85 text-[#ffb4bc] border-[#f0626f]/55';
  } else if (['ROLLED_BACK', 'CANARY', 'SUBMITTED', 'ASSIGNED', 'OPEN', 'SEED'].includes(upper)) {
    tone = 'bg-[#362b16]/85 text-[#fce08d] border-[#f4c553]/50';
  }

  return (
    <span
      className={`inline-flex items-center rounded-[3px] border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-[0.06em] whitespace-nowrap ${tone}`}
    >
      {status.replace(/_/g, ' ')}
    </span>
  );
}

export function TrustBar({
  score,
  floor = 0.4,
  compact = false,
}: {
  score: number;
  floor?: number;
  compact?: boolean;
}) {
  const pct = Math.max(0, Math.min(100, score * 100));
  const floorPct = floor * 100;
  const belowFloor = score < floor;

  const fillClass = belowFloor
    ? 'bg-gradient-to-r from-[#d94654] to-[#f0626f]'
    : score >= 0.7
      ? 'bg-gradient-to-r from-[#3156f0] to-[#f4c553]'
      : 'bg-gradient-to-r from-[#3156f0] to-[#7f9bff]';

  return (
    <div className="space-y-1.5">
      {!compact && (
        <div className="flex items-baseline justify-between font-mono text-[11px]">
          <span className="text-[#9aa6d8] uppercase tracking-[0.08em] text-[10px]">
            Trust Score
          </span>
          <span className={belowFloor ? 'text-[#ff9ea7] font-semibold' : 'text-[#fff2ec] font-semibold'}>
            {score.toFixed(4)} / 1.00
          </span>
        </div>
      )}
      <div className={`relative ${compact ? 'h-2' : 'h-2.5'} w-full rounded-[2px] bg-[#060b21] border border-[#ecc0b1]/20 overflow-hidden`}>
        <div
          className={`h-full transition-all duration-500 ${fillClass}`}
          style={{ width: `${pct}%` }}
        />
        <div
          className="absolute top-0 bottom-0 w-[2px] bg-[#f4c553]"
          style={{ left: `${floorPct}%` }}
          title={`Discovery floor (${floor.toFixed(2)})`}
        />
      </div>
      {!compact && (
        <div className="flex items-center justify-between font-mono text-[10px]">
          <span className="text-[#f4c553]/90">▲ Floor {floor.toFixed(2)}</span>
          <span className={belowFloor ? 'text-[#ff9ea7]' : 'text-[#8df5d2]'}>
            {belowFloor ? 'Blocked from discovery' : 'Eligible for discovery'}
          </span>
        </div>
      )}
    </div>
  );
}

export function ErrorBanner({ message, onDismiss }: { message: string; onDismiss: () => void }) {
  return (
    <div className="flex items-start gap-2.5 rounded-[4px] border border-[#f0626f]/55 bg-[#2a1228]/92 px-4 py-3 text-xs text-[#ffd0d4]">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#f0626f]" />
      <p className="flex-1 leading-relaxed font-mono text-[11px]">{message}</p>
      <button
        type="button"
        onClick={onDismiss}
        className="text-[#f0626f] hover:text-[#ffe0e3] transition-colors cursor-pointer"
        aria-label="Dismiss error"
      >
        <X className="h-4 w-4" />
      </button>
    </div>
  );
}
