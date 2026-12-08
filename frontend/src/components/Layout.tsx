import React, { useEffect, useState } from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import {
  AlertOctagon,
  BookOpen,
  Bot,
  Cpu,
  FileBarChart2,
  Flame,
  Gauge,
  HelpCircle,
  KeyRound,
  LogOut,
  Menu,
  Moon,
  Pause,
  Play,
  Rocket,
  SkipForward,
  Sun,
  Terminal,
  X,
} from 'lucide-react';
import { useAppSettings } from '../context/AppSettingsContext';
import { useAuth } from '../context/AuthContext';
import { useLiveOps } from '../context/LiveOpsContext';
import { LLMConfig } from '../types/api';
import { apiFetch } from '../utils/apiClient';
import { CopilotDrawer } from './CopilotDrawer';
import { LLMSettingsModal } from './LLMSettingsModal';
import { WelcomeTourModal } from './WelcomeTourModal';

const NAV_ITEMS = [
  { to: '/dashboard', label: 'Mission Control', icon: Gauge },
  { to: '/agents/node-failure', label: 'Health Watchdog', icon: Cpu },
  { to: '/agents/power-thermal', label: 'Cooling & Power', icon: Flame },
  { to: '/agents/test-orchestration', label: 'Cluster Launchpad', icon: Rocket },
  { to: '/agents/alert-triage', label: 'Alert Triage Agent', icon: AlertOctagon },
  { to: '/reports', label: 'Reports & Audit', icon: FileBarChart2 },
  { to: '/glossary', label: 'Data Center Guide', icon: BookOpen },
];

export const Layout: React.FC = () => {
  const { user, signout } = useAuth();
  const { viewMode, toggleViewMode, theme, toggleTheme, openTour, maybeOpenFirstVisitTour } =
    useAppSettings();
  const { overview, wsConnected, controlEngine } = useLiveOps();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [llmOpen, setLlmOpen] = useState(false);
  const [copilotOpen, setCopilotOpen] = useState(false);
  const [llmConfig, setLlmConfig] = useState<LLMConfig | null>(null);

  useEffect(() => {
    maybeOpenFirstVisitTour();
  }, [maybeOpenFirstVisitTour]);

  useEffect(() => {
    apiFetch<LLMConfig>('/api/llm/config')
      .then(setLlmConfig)
      .catch(() => {});
  }, []);

  const engine = overview?.engine;
  const canControl = user?.role === 'operator' || user?.role === 'admin';

  return (
    <div className="flex h-screen overflow-hidden bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <WelcomeTourModal />
      <LLMSettingsModal
        open={llmOpen}
        onClose={() => setLlmOpen(false)}
        config={llmConfig}
        onConfigUpdated={setLlmConfig}
      />
      <CopilotDrawer
        open={copilotOpen}
        onClose={() => setCopilotOpen(false)}
        llmConfig={llmConfig}
        onOpenSettings={() => setLlmOpen(true)}
      />

      {/* Mobile Sidebar Backdrop */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-slate-950/50 lg:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* Persistent Static Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex h-full w-64 shrink-0 flex-col border-r border-slate-200 bg-white transition-transform duration-200 dark:border-slate-800 dark:bg-slate-900 lg:static lg:translate-x-0 ${
          sidebarOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex h-16 shrink-0 items-center justify-between border-b border-slate-200 px-5 dark:border-slate-800">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-600 to-cyan-500 text-white font-black shadow-sm">
              CW
            </div>
            <div>
              <div className="text-sm font-extrabold tracking-tight">CoreWeave AI Ops</div>
              <div className="text-[11px] text-slate-500 dark:text-slate-400">
                Autonomous GPU Fleet
              </div>
            </div>
          </div>
          <button
            type="button"
            className="rounded-lg p-1 text-slate-500 lg:hidden"
            onClick={() => setSidebarOpen(false)}
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto p-3">
          {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              onClick={() => setSidebarOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-semibold transition ${
                  isActive
                    ? 'bg-indigo-50 text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-300'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800'
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="shrink-0 border-t border-slate-200 p-4 dark:border-slate-800">
          <div className="rounded-xl bg-slate-100 p-3 dark:bg-slate-800/70">
            <div className="truncate text-xs font-bold text-slate-800 dark:text-slate-100">
              {user?.full_name}
            </div>
            <div className="truncate text-[11px] text-slate-500 dark:text-slate-400">
              {user?.email} • <span className="uppercase font-semibold">{user?.role}</span>
            </div>
          </div>
        </div>
      </aside>

      {/* Main Content Shell */}
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <header className="z-20 shrink-0 border-b border-slate-200 bg-white/95 px-4 py-2 backdrop-blur dark:border-slate-800 dark:bg-slate-900/95 lg:flex lg:h-16 lg:items-center lg:px-5 xl:px-6 lg:py-0">
          <div className="flex w-full flex-wrap items-center justify-between gap-2 lg:flex-nowrap">
            {/* Left Zone: Mobile Menu + Unified Live Engine & Playback Controls */}
            <div className="flex min-w-0 items-center gap-2.5">
              <button
                type="button"
                onClick={() => setSidebarOpen(true)}
                className="rounded-lg p-1.5 text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800 lg:hidden"
                aria-label="Open navigation"
              >
                <Menu className="h-5 w-5" />
              </button>

              <div className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50/90 p-1 dark:border-slate-800 dark:bg-slate-800/60">
                {/* Autonomous Live Status Pill */}
                <div
                  data-testid="autonomous-status-pill"
                  className={`inline-flex items-center gap-2 whitespace-nowrap rounded-lg px-2.5 py-1 text-xs font-bold ${
                    engine?.paused
                      ? 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300'
                      : 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                  }`}
                >
                  <span
                    className={`h-2 w-2 shrink-0 rounded-full ${
                      engine?.paused ? 'bg-amber-500' : 'bg-emerald-500 animate-pulse'
                    }`}
                  />
                  <span>{engine?.paused ? 'PAUSED' : 'LIVE • AUTONOMOUS'}</span>
                  {engine && (
                    <span className="font-mono text-[11px] opacity-80">
                      • Tick #{engine.current_tick} ({wsConnected ? 'WS' : 'Sync'})
                    </span>
                  )}
                </div>

                {/* Playback controls for operator/admin */}
                {engine && canControl && (
                  <>
                    <div className="hidden h-4 w-px bg-slate-200 dark:bg-slate-700 sm:block" />
                    <div className="hidden sm:flex items-center gap-0.5">
                      <button
                        type="button"
                        onClick={() => controlEngine(engine.paused ? 'resume' : 'pause')}
                        className="inline-flex items-center gap-1 whitespace-nowrap rounded-lg px-2 py-1 text-xs font-semibold text-slate-700 transition hover:bg-white hover:shadow-sm dark:text-slate-200 dark:hover:bg-slate-700"
                        title={engine.paused ? 'Resume Autonomous Loop' : 'Pause Autonomous Loop'}
                      >
                        {engine.paused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
                        <span className="hidden xl:inline">{engine.paused ? 'Resume' : 'Pause'}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => controlEngine('step_once')}
                        className="inline-flex items-center gap-1 whitespace-nowrap rounded-lg px-2 py-1 text-xs font-semibold text-slate-700 transition hover:bg-white hover:shadow-sm dark:text-slate-200 dark:hover:bg-slate-700"
                        title="Advance 1 tick immediately"
                      >
                        <SkipForward className="h-3.5 w-3.5" />
                        <span className="hidden xl:inline">Step</span>
                      </button>
                      <select
                        aria-label="Replay speed"
                        value={engine.speed_multiplier}
                        onChange={(e) => controlEngine('set_speed', Number(e.target.value))}
                        className="rounded-lg bg-transparent px-1.5 py-1 text-xs font-semibold text-slate-700 outline-none hover:bg-white dark:text-slate-200 dark:hover:bg-slate-700"
                      >
                        <option value={0.5}>0.5x</option>
                        <option value={1}>1x</option>
                        <option value={2}>2x</option>
                        <option value={4}>4x</option>
                      </select>
                    </div>
                  </>
                )}
              </div>
            </div>

            {/* Right Zone: AI Copilot Cluster | Telemetry View Mode | Workspace Utilities */}
            <div className="flex shrink-0 items-center gap-2">
              {/* Group 1: Ask AI Copilot + LLM Settings */}
              <div className="inline-flex items-center rounded-xl border border-slate-200 bg-slate-50/90 p-0.5 dark:border-slate-700 dark:bg-slate-800/70">
                <button
                  type="button"
                  data-testid="copilot-open-btn"
                  onClick={() => setCopilotOpen(true)}
                  className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg bg-gradient-to-r from-indigo-600 to-cyan-600 px-2.5 py-1.5 text-xs font-bold text-white shadow-sm transition hover:opacity-95"
                  title="Open AI Ops Copilot"
                >
                  <Bot className="h-3.5 w-3.5" />
                  <span>Ask AI</span>
                </button>

                <button
                  type="button"
                  data-testid="llm-settings-btn"
                  onClick={() => setLlmOpen(true)}
                  className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg px-2 py-1.5 text-xs font-bold transition ${
                    llmConfig?.has_api_key
                      ? llmConfig.bypass_ssl
                        ? 'text-amber-700 hover:bg-amber-50 dark:text-amber-300 dark:hover:bg-amber-950/60'
                        : 'text-emerald-700 hover:bg-emerald-50 dark:text-emerald-300 dark:hover:bg-emerald-950/60'
                      : 'text-slate-600 hover:bg-white dark:text-slate-300 dark:hover:bg-slate-700'
                  }`}
                  title="Configure Groq (Default) or Corporate OpenAI + SSL Bypass"
                  aria-label="Configure LLM provider and API key"
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  <span className="hidden 2xl:inline">
                    {llmConfig
                      ? `${llmConfig.provider === 'groq' ? 'Groq' : 'OpenAI'}${
                          llmConfig.bypass_ssl ? ' (SSL)' : ''
                        }`
                      : 'LLM'}
                  </span>
                </button>
              </div>

              {/* Group 2: Global View Mode Toggle */}
              <button
                type="button"
                data-testid="view-mode-toggle"
                onClick={toggleViewMode}
                title={
                  viewMode === 'simple'
                    ? 'Simple Mode (Plain English) — Switch to Architect Mode'
                    : 'Architect Mode (Raw Telemetry) — Switch to Simple Mode'
                }
                className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-xl border px-2.5 py-1.5 text-xs font-bold transition ${
                  viewMode === 'simple'
                    ? 'border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100/70 dark:border-indigo-800 dark:bg-indigo-950/70 dark:text-indigo-300'
                    : 'border-cyan-300 bg-cyan-50 text-cyan-800 hover:bg-cyan-100/70 dark:border-cyan-800 dark:bg-cyan-950/70 dark:text-cyan-300'
                }`}
              >
                <Terminal className="h-3.5 w-3.5 shrink-0" />
                <span>
                  {viewMode === 'simple' ? 'Simple Mode' : 'Architect Mode'}
                  <span className="sr-only xl:not-sr-only">
                    {viewMode === 'simple' ? ' (Plain English)' : ' (Raw Telemetry)'}
                  </span>
                </span>
              </button>

              {/* Group 3: Workspace Utilities (Tour, Theme, Sign Out) */}
              <div className="inline-flex items-center gap-0.5 rounded-xl border border-slate-200 bg-white p-0.5 dark:border-slate-700 dark:bg-slate-800/80">
                <button
                  type="button"
                  onClick={openTour}
                  aria-label="3-Step Welcome Tour"
                  className="inline-flex items-center gap-1 whitespace-nowrap rounded-lg px-2 py-1.5 text-xs font-semibold text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-700"
                  title="3-Step Welcome Tour"
                >
                  <HelpCircle className="h-3.5 w-3.5" />
                  <span className="hidden 2xl:inline">Tour</span>
                </button>

                <button
                  type="button"
                  onClick={toggleTheme}
                  aria-label="Toggle Light/Dark Mode"
                  title={theme === 'light' ? 'Switch to Dark Mode' : 'Switch to Light Mode'}
                  className="rounded-lg p-1.5 text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-700"
                >
                  {theme === 'light' ? <Moon className="h-3.5 w-3.5" /> : <Sun className="h-3.5 w-3.5" />}
                </button>

                <div className="h-4 w-px bg-slate-200 dark:bg-slate-700" />

                <button
                  type="button"
                  onClick={signout}
                  className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg px-2 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-rose-50 hover:text-rose-700 dark:text-slate-200 dark:hover:bg-rose-950/50 dark:hover:text-rose-300"
                  title="Sign Out & Switch Account"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">Sign Out</span>
                </button>
              </div>
            </div>
          </div>
        </header>

        <div className="flex-1 overflow-y-auto">
          <main className="mx-auto w-full max-w-7xl p-4 lg:p-6">
            <Outlet />
          </main>
        </div>
      </div>
    </div>
  );
};
