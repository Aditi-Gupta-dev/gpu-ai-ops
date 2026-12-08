import React, { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Download, FileBarChart2, Sparkles } from 'lucide-react';
import { NarrativeCard } from '../components/NarrativeCard';
import { SelfLearningMLPanel } from '../components/SelfLearningMLPanel';
import { useAppSettings } from '../context/AppSettingsContext';
import { ExecutiveBriefResponse, SystemReport } from '../types/api';
import { apiDownloadFile, apiFetch } from '../utils/apiClient';

export const ReportsPage: React.FC = () => {
  const { viewMode } = useAppSettings();
  const [report, setReport] = useState<SystemReport | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);
  const [brief, setBrief] = useState<ExecutiveBriefResponse | null>(null);
  const [briefLoading, setBriefLoading] = useState(false);

  useEffect(() => {
    apiFetch<SystemReport>('/api/reports/summary')
      .then(setReport)
      .catch(() => {});
  }, []);

  const handleExport = async (fmt: 'json' | 'csv' | 'markdown') => {
    setDownloading(fmt);
    try {
      const ext = fmt === 'markdown' ? 'md' : fmt;
      await apiDownloadFile(`/api/reports/export?format=${fmt}`, `coreweave-ai-ops-report.${ext}`);
    } finally {
      setDownloading(null);
    }
  };

  const handleGenerateBrief = async () => {
    setBriefLoading(true);
    try {
      const res = await apiFetch<ExecutiveBriefResponse>('/api/reports/executive-brief', {
        method: 'POST',
      });
      setBrief(res);
    } finally {
      setBriefLoading(false);
    }
  };

  if (!report) {
    return (
      <div className="flex h-64 items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-4 border-indigo-600 border-t-transparent" />
      </div>
    );
  }

  const energyChartData = Object.entries(report.energy_efficiency.by_cooling_architecture).map(
    ([arch, kwh]) => ({ arch, kwh })
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-extrabold text-slate-900 dark:text-white">
            <FileBarChart2 className="h-6 w-6 text-indigo-600 dark:text-indigo-400" />
            {viewMode === 'simple'
              ? 'Reports, AI Accuracy & Decision History'
              : 'System Reports, ML Backtests & Autonomous Audit Log'}
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Download complete JSON, CSV, or Markdown reports anytime.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            data-testid="generate-ai-brief-btn"
            disabled={briefLoading}
            onClick={handleGenerateBrief}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-60"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {briefLoading ? 'Generating Brief...' : 'AI Executive Brief'}
          </button>
          {(['json', 'csv', 'markdown'] as const).map((fmt) => (
            <button
              key={fmt}
              type="button"
              data-testid={`export-${fmt}-btn`}
              disabled={downloading !== null}
              onClick={() => handleExport(fmt)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-bold text-slate-800 shadow-sm hover:bg-indigo-50 hover:border-indigo-300 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              <Download className="h-3.5 w-3.5" />
              Export {fmt.toUpperCase()}
            </button>
          ))}
        </div>
      </div>

      {/* AI Executive Shift-Handoff Brief */}
      {brief && (
        <div className="card-surface border-2 border-indigo-200 bg-indigo-50/40 p-5 dark:border-indigo-900 dark:bg-indigo-950/30">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 text-sm font-extrabold text-indigo-950 dark:text-indigo-200">
              <Sparkles className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />
              AI Executive Shift-Handoff Brief
            </h2>
            <span className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-bold text-indigo-700 shadow-sm dark:bg-slate-900 dark:text-indigo-300">
              {brief.used_llm
                ? `${brief.provider === 'groq' ? 'Groq' : 'OpenAI'}${
                    brief.ssl_bypassed ? ' (SSL Bypass)' : ''
                  } • ${brief.model}`
                : 'Deterministic Grounded Brief'}
            </span>
          </div>
          <div className="whitespace-pre-wrap text-xs leading-relaxed text-slate-800 dark:text-slate-200">
            {brief.brief_markdown}
          </div>
        </div>
      )}

      {/* ML Backtest Accuracy Cards */}
      <div className="grid gap-4 md:grid-cols-2">
        {report.ml_metrics.map((m) => (
          <div key={m.target} className="card-surface p-5">
            <div className="mb-2 flex items-center justify-between">
              <h2 className="text-sm font-extrabold text-slate-900 dark:text-white">
                {m.model_name}
              </h2>
              <span className="rounded-lg bg-indigo-100 px-2 py-0.5 font-mono text-[11px] font-bold text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
                {m.target}
              </span>
            </div>
            <p className="mb-3 text-[11px] text-slate-500">
              Time-Split Holdout ({m.test_rows} future test rows: {m.test_time_range})
            </p>
            <div className="grid grid-cols-4 gap-2 text-center text-xs">
              <div className="rounded-xl bg-slate-50 p-2.5 dark:bg-slate-800">
                <div className="text-[10px] text-slate-500">Precision</div>
                <div className="text-base font-black text-indigo-600 dark:text-indigo-400">
                  {(m.precision * 100).toFixed(1)}%
                </div>
              </div>
              <div className="rounded-xl bg-slate-50 p-2.5 dark:bg-slate-800">
                <div className="text-[10px] text-slate-500">Recall</div>
                <div className="text-base font-black text-emerald-600 dark:text-emerald-400">
                  {(m.recall * 100).toFixed(1)}%
                </div>
              </div>
              <div className="rounded-xl bg-slate-50 p-2.5 dark:bg-slate-800">
                <div className="text-[10px] text-slate-500">F1 Score</div>
                <div className="text-base font-black">{(m.f1 * 100).toFixed(1)}%</div>
              </div>
              <div className="rounded-xl bg-slate-50 p-2.5 dark:bg-slate-800">
                <div className="text-[10px] text-slate-500">ROC-AUC</div>
                <div className="text-base font-black text-cyan-600 dark:text-cyan-400">
                  {m.roc_auc.toFixed(3)}
                </div>
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Energy & Readiness Summary */}
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="card-surface p-5 lg:col-span-6">
          <h3 className="mb-3 text-sm font-extrabold text-slate-900 dark:text-white">
            Energy Efficiency by Cooling Architecture (kWh / GPU-hr)
          </h3>
          <div className="h-52 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={energyChartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#94a3b8" opacity={0.2} />
                <XAxis dataKey="arch" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="kwh" name="Avg kWh/GPU-hr" fill="#06b6d4" radius={[8, 8, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="card-surface p-5 lg:col-span-6">
          <h3 className="mb-3 text-sm font-extrabold text-slate-900 dark:text-white">
            Throttling Impact &amp; Cluster Launch Readiness
          </h3>
          <div className="grid grid-cols-2 gap-3 text-xs">
            <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/70">
              <div className="text-slate-500">Throttled Job Readings</div>
              <div className="mt-1 text-xl font-black text-amber-600 dark:text-amber-400">
                {report.throttling_impact.throttled_readings} ({report.throttling_impact.throttled_pct}%)
              </div>
            </div>
            <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/70">
              <div className="text-slate-500">Cluster Launch Pass Rate</div>
              <div className="mt-1 text-xl font-black text-emerald-600 dark:text-emerald-400">
                {report.cluster_readiness.overall_pass_rate_pct}%
              </div>
            </div>
            <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/70">
              <div className="text-slate-500">Fleet Avg PUE</div>
              <div className="mt-1 text-xl font-black">
                {report.energy_efficiency.fleet_avg_pue}
              </div>
            </div>
            <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/70">
              <div className="text-slate-500">Total Logged Audit Decisions</div>
              <div className="mt-1 text-xl font-black">{report.recent_decisions.length}</div>
            </div>
          </div>
        </div>
      </div>

      {/* Self-Learning ML Model Evolution */}
      <SelfLearningMLPanel />

      {/* Full Autonomous Decision Audit History */}
      <div className="card-surface p-5">
        <h3 className="mb-4 text-sm font-extrabold text-slate-900 dark:text-white">
          Autonomous Decision Audit Trail
        </h3>
        <div className="grid gap-3 md:grid-cols-2">
          {report.recent_decisions.slice(0, 12).map((d) => (
            <NarrativeCard key={d.id} decision={d} />
          ))}
        </div>
      </div>
    </div>
  );
};
