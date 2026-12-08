import React from 'react';
import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  Bot,
  CheckCircle2,
  Cpu,
  Flame,
  Rocket,
  Wrench,
} from 'lucide-react';
import { useAppSettings } from '../context/AppSettingsContext';
import { AutonomousDecision } from '../types/api';
import { AGENT_FRIENDLY_META } from '../utils/plainEnglish';

interface NarrativeCardProps {
  decision: AutonomousDecision;
}

const SEVERITY_BADGES: Record<string, { simple: string; architect: string; cls: string }> = {
  OK: {
    simple: 'All Good',
    architect: 'PASS • OK',
    cls: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/70 dark:text-emerald-300',
  },
  WARNING: {
    simple: 'Heads Up',
    architect: 'WARNING',
    cls: 'bg-amber-100 text-amber-800 dark:bg-amber-950/70 dark:text-amber-300',
  },
  CRITICAL: {
    simple: 'Action Taken',
    architect: 'CRITICAL • FAIL',
    cls: 'bg-rose-100 text-rose-800 dark:bg-rose-950/70 dark:text-rose-300',
  },
  SENSOR_FAULT: {
    simple: 'Broken Sensor',
    architect: 'SENSOR_FAULT',
    cls: 'bg-sky-100 text-sky-800 dark:bg-sky-950/70 dark:text-sky-300',
  },
};

export const NarrativeCard: React.FC<NarrativeCardProps> = ({ decision }) => {
  const { viewMode } = useAppSettings();
  const meta = AGENT_FRIENDLY_META[decision.agent_name] ?? AGENT_FRIENDLY_META.supervisor_correlator;
  const badge = SEVERITY_BADGES[decision.severity] ?? SEVERITY_BADGES.OK;

  const AgentIcon =
    decision.agent_name === 'node_failure_watchdog'
      ? Cpu
      : decision.agent_name === 'power_thermal_guardian'
      ? Flame
      : decision.agent_name === 'test_orchestrator'
      ? Rocket
      : decision.agent_name === 'alert_triage_agent'
      ? AlertOctagon
      : Bot;

  const StatusIcon =
    decision.severity === 'OK'
      ? CheckCircle2
      : decision.severity === 'SENSOR_FAULT'
      ? Wrench
      : decision.severity === 'WARNING'
      ? Activity
      : AlertTriangle;

  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 transition hover:border-indigo-300 dark:border-slate-800 dark:bg-slate-900/70 dark:hover:border-indigo-700">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-100 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
            <AgentIcon className="h-4 w-4" />
          </span>
          <div>
            <div className="text-xs font-bold uppercase tracking-wide text-slate-600 dark:text-slate-400">
              {viewMode === 'simple' ? meta.simpleName : meta.architectName}
            </div>
            <div className="text-[11px] text-slate-500 dark:text-slate-400">
              Tick #{decision.tick_id} • {decision.sim_timestamp_utc} • {decision.entity_id}
            </div>
          </div>
        </div>
        <span
          className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${badge.cls}`}
        >
          <StatusIcon className="h-3.5 w-3.5" />
          {viewMode === 'simple' ? badge.simple : badge.architect}
        </span>
      </div>

      <h4 className="mb-1.5 text-sm font-bold text-slate-900 dark:text-white">
        {decision.plain_title}
      </h4>

      {viewMode === 'simple' ? (
        <div className="space-y-1.5 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
          <p>{decision.what_happened}</p>
          <p className="rounded-lg bg-indigo-50/80 px-2.5 py-1.5 text-indigo-900 dark:bg-indigo-950/50 dark:text-indigo-200">
            <span className="font-semibold">Real-life analogy: </span>
            {decision.everyday_analogy}
          </p>
          <p className="text-slate-600 dark:text-slate-400">
            <span className="font-semibold text-slate-800 dark:text-slate-200">
              What the AI did automatically:{' '}
            </span>
            {decision.what_agent_did_automatically}
          </p>
        </div>
      ) : (
        <div className="space-y-2 text-xs">
          <p className="text-slate-700 dark:text-slate-300">{decision.what_happened}</p>
          <pre className="max-h-40 overflow-auto rounded-lg bg-slate-900 p-2.5 font-mono text-[11px] text-emerald-300 dark:bg-black/60">
            {JSON.stringify(
              {
                verdict: decision.verdict,
                cluster_id: decision.cluster_id,
                entity_id: decision.entity_id,
                action: decision.what_agent_did_automatically,
                ...decision.technical_payload,
              },
              null,
              2
            )}
          </pre>
        </div>
      )}
    </div>
  );
};
