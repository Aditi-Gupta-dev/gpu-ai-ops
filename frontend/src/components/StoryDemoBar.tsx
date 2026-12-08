import React, { useState } from 'react';
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Loader2,
  Play,
  ShieldAlert,
  Sparkles,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useLiveOps } from '../context/LiveOpsContext';
import { EntityLifecycleState } from '../types/api';
import { apiFetch } from '../utils/apiClient';

interface StoryDemoBarProps {
  onOpenStory: (entityId: string) => void;
}

export const StoryDemoBar: React.FC<StoryDemoBarProps> = ({ onOpenStory }) => {
  const { user } = useAuth();
  const { refreshOverview } = useLiveOps();
  const [busyScenario, setBusyScenario] = useState<'auto_recovery' | 'persistent_fault' | null>(null);
  const [activeEntityId, setActiveEntityId] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);

  const canRun =
    user?.role === 'operator' ||
    user?.role === 'admin' ||
    user?.role === 'compute_sre' ||
    user?.role === 'facilities_ops';

  const triggerStory = async (
    entityId: string,
    scenario: 'auto_recovery' | 'persistent_fault'
  ) => {
    setBusyScenario(scenario);
    setStatusError(null);
    try {
      const res = await apiFetch<EntityLifecycleState>('/api/lifecycle/trigger', {
        method: 'POST',
        body: JSON.stringify({
          entity_id: entityId,
          scenario,
          step_delay_sec: 2.6,
        }),
      });
      setActiveEntityId(res.entity_id);
      await refreshOverview();
      onOpenStory(res.entity_id);
    } catch (err) {
      setStatusError(err instanceof Error ? err.message : 'Unable to launch story walkthrough.');
    } finally {
      setBusyScenario(null);
    }
  };

  return (
    <div
      className="card-surface flex flex-wrap items-center justify-between gap-3 border border-indigo-200/80 bg-gradient-to-r from-indigo-50/80 via-white to-emerald-50/60 px-4 py-3 dark:border-indigo-900/60 dark:from-indigo-950/30 dark:via-slate-900 dark:to-emerald-950/20"
      data-testid="story-demo-bar"
    >
      <div className="flex items-start gap-2.5">
        <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
          <Sparkles className="h-4 w-4" />
        </div>
        <div>
          <div className="flex items-center gap-2 text-xs font-extrabold uppercase tracking-wider text-indigo-700 dark:text-indigo-300">
            <span>Run Story Demo • End-to-End Restoration Walkthrough (~15s)</span>
          </div>
          <p className="mt-0.5 text-[11px] text-slate-600 dark:text-slate-300">
            Watch an alert fire → automatic recovery run → 4 deterministic production benchmarks → live{' '}
            <span className="font-bold text-emerald-600 dark:text-emerald-400">Emerald Green Restored</span> or{' '}
            <span className="font-bold text-rose-600 dark:text-rose-400">Coral Red Manual Intervention</span> outcome.
          </p>
          {statusError && (
            <div className="mt-1 flex items-center gap-1 text-[11px] font-bold text-rose-600">
              <AlertTriangle className="h-3 w-3" />
              <span>{statusError}</span>
            </div>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          data-testid="demo-story-auto-recovery"
          disabled={!canRun || busyScenario !== null}
          onClick={() => triggerStory('cw-node-014', 'auto_recovery')}
          className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-emerald-700 disabled:opacity-50"
        >
          {busyScenario === 'auto_recovery' ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <CheckCircle2 className="h-3.5 w-3.5" />
          )}
          <span>Simulate Auto-Recovery (Turns Green)</span>
        </button>

        <button
          type="button"
          data-testid="demo-story-manual-fault"
          disabled={!canRun || busyScenario !== null}
          onClick={() => triggerStory('cw-node-008', 'persistent_fault')}
          className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-3.5 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-rose-700 disabled:opacity-50"
        >
          {busyScenario === 'persistent_fault' ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <ShieldAlert className="h-3.5 w-3.5" />
          )}
          <span>Simulate Hardware Fault (Manual Intervention)</span>
        </button>

        {activeEntityId && (
          <button
            type="button"
            onClick={() => onOpenStory(activeEntityId)}
            className="inline-flex items-center gap-1 rounded-xl border border-indigo-300 bg-white px-3 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-800 dark:bg-slate-900 dark:text-indigo-300"
          >
            <Bot className="h-3.5 w-3.5" />
            <span>View {activeEntityId.replace('cw-node-', 'N')} Story</span>
            <Play className="h-3 w-3" />
          </button>
        )}
      </div>
    </div>
  );
};
