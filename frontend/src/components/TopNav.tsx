import {
  Compass,
  LayoutGrid,
  Loader2,
  MessageSquare,
  OctagonX,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Workflow,
} from 'lucide-react';
import type { HealthResponse, NavTab } from '../types';

const NAV_ITEMS: Array<{ id: NavTab; label: string; Icon: typeof LayoutGrid }> = [
  { id: 'overview', label: 'Overview', Icon: LayoutGrid },
  { id: 'discovery', label: 'Discovery', Icon: Compass },
  { id: 'teamwork', label: 'Teamwork', Icon: Workflow },
  { id: 'trust', label: 'Trust', Icon: ShieldCheck },
  { id: 'attacks', label: 'Attacks', Icon: ShieldAlert },
  { id: 'control', label: 'Human Control', Icon: SlidersHorizontal },
  { id: 'channels', label: 'Channels', Icon: MessageSquare },
];

export function TopNav({
  activeTab,
  onSelectTab,
  health,
  backendOnline,
  busyAction,
  securityAlertCount,
  onResetDemo,
  onHaltAll,
}: {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  health: HealthResponse | null;
  backendOnline: boolean;
  busyAction: string | null;
  securityAlertCount: number;
  onResetDemo: () => void;
  onHaltAll: () => void;
}) {
  const isBusy = busyAction !== null;

  return (
    <header className="sticky top-0 z-30 border-b hairline bg-[#091030]/88 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-5 py-3">
        {/* Brand */}
        <button
          type="button"
          onClick={() => onSelectTab('overview')}
          className="flex items-center gap-3 text-left cursor-pointer"
        >
          <span className="font-display text-[30px] leading-none tracking-tight text-[#fff2ec]">
            AgentMesh
          </span>
          <span
            className={`hidden sm:inline-flex items-center gap-1.5 rounded-[3px] border px-2 py-0.5 font-mono text-[10px] uppercase tracking-[0.06em] ${
              backendOnline
                ? 'border-[#6ee7b7]/45 bg-[#143d3b]/60 text-[#8df5d2]'
                : 'border-[#f0626f]/55 bg-[#3d1629]/75 text-[#ffb4bc]'
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                backendOnline ? 'bg-[#6ee7b7] animate-pulse' : 'bg-[#f0626f]'
              }`}
            />
            {backendOnline ? `${health?.auth_scheme ?? 'ed25519'} · live` : 'offline'}
          </span>
        </button>

        {/* Primary Tabs */}
        <nav className="flex flex-wrap items-center gap-1">
          {NAV_ITEMS.map(({ id, label, Icon }) => {
            const active = activeTab === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => onSelectTab(id)}
                className={`inline-flex items-center gap-1.5 rounded-[4px] border px-3 py-1.5 text-[12px] font-medium transition-colors cursor-pointer ${
                  active
                    ? 'border-[#f4c553]/65 bg-[#182663] text-[#fff4ef]'
                    : 'border-transparent text-[#c9c0cb] hover:border-[#ecc0b1]/20 hover:bg-[#121d4d]/70 hover:text-[#fff2ec]'
                }`}
              >
                <Icon className={`h-3.5 w-3.5 ${active ? 'text-[#f4c553]' : 'text-[#8f9bcf]'}`} />
                <span>{label}</span>
                {id === 'attacks' && securityAlertCount > 0 && (
                  <span className="ml-0.5 rounded-[2px] bg-[#f0626f] px-1 py-0 font-mono text-[9.5px] font-bold text-[#080e29]">
                    {securityAlertCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        {/* Global Controls */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={isBusy}
            onClick={onResetDemo}
            className="inline-flex items-center gap-1.5 rounded-[4px] border hairline-strong bg-[#111b48]/85 px-2.5 py-1.5 font-mono text-[11px] uppercase tracking-[0.06em] text-[#f2d4c8] hover:border-[#f4c553]/60 hover:text-[#fae19d] disabled:opacity-50 transition-colors cursor-pointer"
            title="Wipe all activity and return to a clean 3-agent start"
          >
            {busyAction === 'reset' ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <RotateCcw className="h-3.5 w-3.5" />
            )}
            Reset
          </button>

          <button
            type="button"
            disabled={isBusy}
            onClick={onHaltAll}
            className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#f0626f]/70 bg-[#f0626f]/22 px-3 py-1.5 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-[#ffd4d8] hover:bg-[#f0626f]/34 disabled:opacity-50 transition-colors cursor-pointer"
          >
            {busyAction === 'halt-all' ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <OctagonX className="h-3.5 w-3.5 text-[#ff9ea7]" />
            )}
            Halt All
          </button>
        </div>
      </div>
    </header>
  );
}
