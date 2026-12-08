import React, { useEffect, useState } from 'react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { AlertTriangle, Bell, CheckCircle2, Flame, ShieldCheck, Wrench } from 'lucide-react';
import { InfoTooltip } from '../components/InfoTooltip';
import { TelemetryHeatmap } from '../components/TelemetryHeatmap';
import { TileInspectorDrawer } from '../components/TileInspectorDrawer';
import { useAppSettings } from '../context/AppSettingsContext';
import { useLiveOps } from '../context/LiveOpsContext';
import { AlertOutboxItem, PowerThermalEvaluationResult, RackBaselineSummary } from '../types/api';
import { apiFetch } from '../utils/apiClient';
import { COOLING_HEATMAP_CATEGORIES, mapRackEvalToTile } from '../utils/heatmapMappers';

interface PowerThermalResponse {
  tick_id: number;
  sim_timestamp_utc: string;
  read_only_guarantee: string;
  total_racks: number;
  thermal_emergencies: number;
  sensor_faults: number;
  throttled_jobs: number;
  avg_energy_kwh_per_gpu_hr: number;
  evaluations: PowerThermalEvaluationResult[];
  baselines: RackBaselineSummary[];
  outbox_alerts: AlertOutboxItem[];
}

interface RackHistoryPoint {
  timestamp_utc: string;
  gpu_core_temp_c: number;
  hbm_memory_temp_c: number;
  thermal_margin_tlimit_c: number;
  cdu_flow_rate_lpm: number;
  rack_power_draw_kw: number;
  rack_power_cap_kw: number;
  energy_kwh_per_gpu_hr: number;
  baseline_gpu_temp_c: number;
  baseline_flow_lpm: number;
}

export const PowerThermalPage: React.FC = () => {
  const { viewMode } = useAppSettings();
  const { lastUpdatedAt } = useLiveOps();

  const [data, setData] = useState<PowerThermalResponse | null>(null);
  const [selectedRackId, setSelectedRackId] = useState<string>('rack-01');
  const [history, setHistory] = useState<RackHistoryPoint[]>([]);
  const [heatmapCategory, setHeatmapCategory] = useState<string>('temp');
  const [drawerOpen, setDrawerOpen] = useState(false);

  const reloadPowerThermal = () => {
    apiFetch<PowerThermalResponse>('/api/agents/power-thermal')
      .then((res) => {
        setData(res);
        if (res.evaluations.length > 0 && !res.evaluations.some((r) => r.rack_id === selectedRackId)) {
          setSelectedRackId(res.evaluations[0].rack_id);
        }
      })
      .catch(() => {});
  };

  useEffect(() => {
    reloadPowerThermal();
  }, [lastUpdatedAt, selectedRackId]);

  useEffect(() => {
    if (!selectedRackId) return;
    apiFetch<{ rack_id: string; points: RackHistoryPoint[] }>(
      `/api/agents/power-thermal/history/${selectedRackId}`
    )
      .then((res) => setHistory(res.points))
      .catch(() => {});
  }, [selectedRackId, lastUpdatedAt]);

  if (!data) {
    return (
      <div className="flex h-64 items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-4 border-cyan-600 border-t-transparent" />
      </div>
    );
  }

  const selected =
    data.evaluations.find((e) => e.rack_id === selectedRackId) ?? data.evaluations[0];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-extrabold text-slate-900 dark:text-white">
            <Flame className="h-6 w-6 text-cyan-600 dark:text-cyan-400" />
            {viewMode === 'simple'
              ? 'Cooling & Power Guardian'
              : 'Agent 2 • Power, Cooling Baselines & Sensor Separation'}
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            {viewMode === 'simple'
              ? 'Keeps GPUs cool and safe — and knows when a broken thermometer is lying so healthy AI jobs never get killed.'
              : `Tick #${data.tick_id} • ${data.sim_timestamp_utc} • Hierarchical Baselines (rack -> arch -> fleet)`}
          </p>
        </div>

        <div className="inline-flex items-center gap-2 rounded-xl border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-bold text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">
          <ShieldCheck className="h-4 w-4" />
          <span>
            {viewMode === 'simple'
              ? 'Read-Only Safety Mode (Alerts Only — Never Touches Valves)'
              : data.read_only_guarantee}
          </span>
        </div>
      </div>

      {/* Top KPI Row */}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <div className="card-surface p-4">
          <div className="text-xs font-semibold text-slate-500">
            {viewMode === 'simple' ? 'Real Heat / Power Alerts' : 'Thermal Emergencies'}
          </div>
          <div className="mt-1 text-2xl font-black text-rose-600 dark:text-rose-400">
            {data.thermal_emergencies}
          </div>
        </div>
        <div className="card-surface p-4">
          <div className="text-xs font-semibold text-slate-500">
            {viewMode === 'simple' ? 'Broken Sensors Caught' : 'Sensor Telemetry Faults'}
          </div>
          <div className="mt-1 text-2xl font-black text-sky-600 dark:text-sky-400">
            {data.sensor_faults}
          </div>
        </div>
        <div className="card-surface p-4">
          <div className="text-xs font-semibold text-slate-500">
            {viewMode === 'simple' ? 'Slowed-Down AI Jobs' : 'Throttled Active Jobs'}
          </div>
          <div className="mt-1 text-2xl font-black text-amber-600 dark:text-amber-400">
            {data.throttled_jobs}
          </div>
        </div>
        <div className="card-surface p-4">
          <div className="flex items-center text-xs font-semibold text-slate-500">
            {viewMode === 'simple' ? 'Avg Power / Chip' : 'Energy (kWh/GPU-hr)'}
            <InfoTooltip metricKey="energy_kpi" align="right" />
          </div>
          <div className="mt-1 text-2xl font-black text-emerald-600 dark:text-emerald-400">
            {data.avg_energy_kwh_per_gpu_hr}
          </div>
        </div>
      </div>

      {/* Cooling Optimization Goodput & Efficiency Row */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <div className="card-surface p-3.5">
          <div className="flex items-center justify-between text-[11px] font-bold text-slate-500">
            <span>Avg Goodput Preserved</span>
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-500" />
          </div>
          <div className="mt-1 text-xl font-black text-emerald-600 dark:text-emerald-400">
            {(
              data.evaluations.reduce((acc, e) => acc + (e.goodput_preserved_pct ?? 98), 0) /
              Math.max(1, data.evaluations.length)
            ).toFixed(1)}
            %
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">Projected Power Savings</div>
          <div className="mt-1 text-xl font-black text-cyan-600 dark:text-cyan-400">
            {data.evaluations
              .reduce((acc, e) => acc + (e.projected_power_savings_kw ?? 0), 0)
              .toFixed(1)}{' '}
            kW
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">Avg Cooling Efficiency</div>
          <div className="mt-1 text-xl font-black text-indigo-600 dark:text-indigo-400">
            {(
              data.evaluations.reduce((acc, e) => acc + (e.cooling_efficiency_pct ?? 95), 0) /
              Math.max(1, data.evaluations.length)
            ).toFixed(1)}
            %
          </div>
        </div>
        <div className="card-surface p-3.5">
          <div className="text-[11px] font-bold text-slate-500">Pending / Active Overrides</div>
          <div className="mt-1 text-xl font-black text-amber-600 dark:text-amber-400">
            {data.evaluations.filter((e) => e.hitl_lock_state && e.hitl_lock_state !== 'NONE').length}
          </div>
        </div>
      </div>

      {/* Dedicated Agent 2 Cooling Heatmap (R01-R25) */}
      <TelemetryHeatmap
        title="Cooling Optimization Rack Heatmap (R01–R25)"
        subtitle="Click any rack tile to inspect thermal baselines, LLM trade-off synthesis, and approve HITL cooling setpoint overrides."
        variant="rack"
        items={data.evaluations.map((e) => mapRackEvalToTile(e, heatmapCategory))}
        categories={COOLING_HEATMAP_CATEGORIES}
        activeCategory={heatmapCategory}
        onCategoryChange={setHeatmapCategory}
        selectedId={selectedRackId}
        onSelectTile={(tile) => {
          setSelectedRackId(tile.id);
          setDrawerOpen(true);
        }}
      />

      {/* Split View: 25 Rack Gauges + Selected Rack Chart & Outbox */}
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="card-surface p-4 lg:col-span-5">
          <h2 className="mb-3 text-sm font-extrabold text-slate-900 dark:text-white">
            All 25 Racks — Real Cooling Problem vs. Broken Sensor
          </h2>
          <div className="max-h-[560px] space-y-2 overflow-y-auto pr-1">
            {data.evaluations.map((r) => {
              const isSel = r.rack_id === selected.rack_id;
              return (
                <button
                  key={r.rack_id}
                  type="button"
                  onClick={() => setSelectedRackId(r.rack_id)}
                  className={`flex w-full items-center justify-between rounded-xl border p-3 text-left text-xs transition ${
                    isSel
                      ? 'border-cyan-500 bg-cyan-50/70 dark:bg-cyan-950/40'
                      : 'border-slate-200 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/60'
                  }`}
                >
                  <div>
                    <div className="flex items-center gap-2 font-bold">
                      <span>{r.rack_id}</span>
                      <span className="text-[11px] font-normal text-slate-500">
                        {r.cooling_architecture}
                      </span>
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                      HBM: {Number(r.raw_telemetry.hbm_memory_temp_c).toFixed(1)}°C • Flow:{' '}
                      {Number(r.raw_telemetry.cdu_flow_rate_lpm).toFixed(2)} L/m •{' '}
                      {r.energy_kwh_per_gpu_hr} kWh/hr
                    </div>
                  </div>
                  <div>
                    {r.is_sensor_fault ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-sky-100 px-2.5 py-0.5 text-[11px] font-bold text-sky-800 dark:bg-sky-950 dark:text-sky-300">
                        <Wrench className="h-3 w-3" />
                        {viewMode === 'simple' ? 'Broken Sensor' : 'SENSOR_FAULT'}
                      </span>
                    ) : r.is_real_thermal_emergency ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2.5 py-0.5 text-[11px] font-bold text-rose-800 dark:bg-rose-950 dark:text-rose-300">
                        <AlertTriangle className="h-3 w-3" />
                        {viewMode === 'simple' ? 'Real Cooling Problem' : 'THERMAL_ALERT'}
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-bold text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                        <CheckCircle2 className="h-3 w-3" />
                        {viewMode === 'simple' ? 'Cool & Steady' : 'OPTIMAL'}
                      </span>
                    )}
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        <div className="space-y-4 lg:col-span-7">
          <div className="card-surface p-5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-lg font-extrabold text-slate-900 dark:text-white">
                  {selected.rack_id} ({selected.cdu_id}) • {selected.gpu_model}
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Baseline Source: <span className="font-mono font-semibold">{selected.baseline_source}</span>{' '}
                  • Active Job: {selected.active_job_id}
                  {selected.job_throttled_flag === 'YES' && (
                    <span className="ml-2 rounded bg-amber-200 px-1.5 py-0.5 font-bold text-amber-950">
                      JOB THROTTLED
                    </span>
                  )}
                </p>
              </div>
              <span className="rounded-xl bg-slate-100 px-3 py-1 text-xs font-bold dark:bg-slate-800">
                {selected.fault_class}
              </span>
            </div>

            <div className="mb-4 rounded-xl bg-slate-50 p-3.5 text-xs dark:bg-slate-800/70">
              <div className="font-bold text-slate-900 dark:text-white">
                {selected.narrative.plain_title}
              </div>
              <p className="mt-1 text-slate-700 dark:text-slate-300">
                {selected.narrative.what_happened}
              </p>
              {viewMode === 'simple' && (
                <p className="mt-1.5 italic text-cyan-700 dark:text-cyan-300">
                  Analogy: {selected.narrative.everyday_analogy}
                </p>
              )}
            </div>

            {/* Visual Gauges */}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-800">
                <div className="flex items-center text-[11px] font-semibold text-slate-500">
                  {viewMode === 'simple' ? 'Safety Cushion' : 'TLIMIT Margin'}
                  <InfoTooltip metricKey="thermal_margin" />
                </div>
                <div className="mt-1 text-lg font-extrabold">
                  {Number(selected.raw_telemetry.thermal_margin_tlimit_c).toFixed(1)}°C
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-800">
                <div className="flex items-center text-[11px] font-semibold text-slate-500">
                  {viewMode === 'simple' ? 'Memory Temp' : 'HBM Temp'}
                </div>
                <div className="mt-1 text-lg font-extrabold">
                  {Number(selected.raw_telemetry.hbm_memory_temp_c).toFixed(1)}°C
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-800">
                <div className="flex items-center text-[11px] font-semibold text-slate-500">
                  {viewMode === 'simple' ? 'Pump Flow' : 'CDU Flow / kPa'}
                  <InfoTooltip metricKey="cdu_flow" />
                </div>
                <div className="mt-1 text-lg font-extrabold">
                  {Number(selected.raw_telemetry.cdu_flow_rate_lpm).toFixed(2)} L/m
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-800">
                <div className="text-[11px] font-semibold text-slate-500">
                  {viewMode === 'simple' ? 'Rack Power' : 'PDU Draw / Cap'}
                </div>
                <div className="mt-1 text-lg font-extrabold">
                  {Number(selected.raw_telemetry.rack_power_draw_kw).toFixed(1)} /{' '}
                  {Number(selected.raw_telemetry.rack_power_cap_kw).toFixed(0)} kW
                </div>
              </div>
            </div>
          </div>

          {/* Rack Baseline vs Live Chart */}
          <div className="card-surface p-5">
            <h3 className="mb-3 flex items-center text-sm font-extrabold text-slate-900 dark:text-white">
              {viewMode === 'simple'
                ? `${selected.rack_id} Temperature vs Normal Baseline`
                : `Rack Baseline vs. Live Telemetry (${selected.rack_id})`}
              <InfoTooltip metricKey="thermal_margin" />
            </h3>
            <div className="h-52 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={history}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#94a3b8" opacity={0.2} />
                  <XAxis
                    dataKey="timestamp_utc"
                    tickFormatter={(v) => String(v).slice(5, 16)}
                    tick={{ fontSize: 10 }}
                  />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <ReferenceLine y={95} stroke="#ef4444" strokeDasharray="4 4" label="95°C HBM Limit" />
                  <Line
                    type="monotone"
                    dataKey="hbm_memory_temp_c"
                    name={viewMode === 'simple' ? 'Memory Temp (°C)' : 'hbm_memory_temp_c'}
                    stroke="#06b6d4"
                    strokeWidth={2}
                    dot={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="gpu_core_temp_c"
                    name={viewMode === 'simple' ? 'Chip Temp (°C)' : 'gpu_core_temp_c'}
                    stroke="#6366f1"
                    strokeWidth={2}
                    dot={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="baseline_gpu_temp_c"
                    name="Normal Rack Baseline"
                    stroke="#10b981"
                    strokeDasharray="5 5"
                    dot={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>

          {/* Pluggable Alert Outbox */}
          <div className="card-surface p-5">
            <h3 className="mb-3 flex items-center gap-2 text-sm font-extrabold text-slate-900 dark:text-white">
              <Bell className="h-4 w-4 text-amber-500" />
              Read-Only Alert Outbox (Webhook &amp; Email Dispatch Log)
            </h3>
            <div className="max-h-48 space-y-2 overflow-y-auto text-xs">
              {data.outbox_alerts.slice(0, 8).map((a, idx) => (
                <div
                  key={a.id ?? idx}
                  className="flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-800 dark:bg-slate-800/50"
                >
                  <div>
                    <span className="mr-2 rounded bg-slate-200 px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase dark:bg-slate-700">
                      {a.channel}
                    </span>
                    <span className="font-bold">{a.rack_id}</span> — {a.plain_summary}
                  </div>
                  <span className="text-[10px] font-bold text-emerald-600 dark:text-emerald-400">
                    {a.status}
                  </span>
                </div>
              ))}
              {data.outbox_alerts.length === 0 && (
                <p className="text-slate-500">No facility alerts emitted in recent ticks.</p>
              )}
            </div>
          </div>
        </div>
      </div>

      <TileInspectorDrawer
        open={drawerOpen}
        mode="rack"
        entityId={selectedRackId}
        onClose={() => setDrawerOpen(false)}
        onActionUpdated={reloadPowerThermal}
      />
    </div>
  );
};
