import React, { useMemo, useState } from 'react';
import { Loader2, Lock, Wrench } from 'lucide-react';
import { LifecycleStageType } from '../types/api';

export type HeatmapTier = 'HEALTHY' | 'WARNING' | 'HIGH_WARNING' | 'CRITICAL';
export type HeatmapFilter = 'all' | 'critical' | 'warning' | 'locked';

export interface HeatmapCategoryOption {
  id: string;
  label: string;
}

export interface TelemetryTileItem {
  id: string; // e.g., cw-node-001 or rack-01
  shortId: string; // e.g., N001 or R01
  primaryMetric: string; // e.g., 99%, 102°C, $420/m
  secondaryLabel?: string;
  tier: HeatmapTier;
  tileHex?: string; // Server-computed semantic hex (#2EC48B, #F8C136, #EC9208, #F9576E)
  isLocked: boolean;
  lockLabel?: string;
  activeGpus: number;
  revenueAtRiskUsd: number;
  tooltipLines: { label: string; value: string }[];
  subtitle?: string;
  lifecycleStage?: LifecycleStageType | null;
  lifecycleProgress?: string | null;
  lifecycleJustRestored?: boolean;
}

interface TelemetryHeatmapProps {
  title: string;
  subtitle?: string;
  variant: 'node' | 'rack';
  items: TelemetryTileItem[];
  categories: HeatmapCategoryOption[];
  activeCategory: string;
  onCategoryChange: (catId: string) => void;
  selectedId?: string | null;
  onSelectTile: (item: TelemetryTileItem) => void;
  headerRightSlot?: React.ReactNode;
}

const TIER_COLORS: Record<HeatmapTier, { bg: string; text: string; label: string }> = {
  HEALTHY: { bg: '#2EC48B', text: '#FFFFFF', label: 'Healthy' },
  WARNING: { bg: '#F8C136', text: '#0F172A', label: 'Warning' },
  HIGH_WARNING: { bg: '#EC9208', text: '#0F172A', label: 'High Warning' },
  CRITICAL: { bg: '#F9576E', text: '#FFFFFF', label: 'Critical' },
};

function resolveTileTextColor(bgHex: string, tier: HeatmapTier): string {
  const norm = bgHex.toUpperCase();
  if (norm === '#F8C136' || norm === '#EC9208') return '#0F172A';
  if (norm === '#2EC48B' || norm === '#F9576E') return '#FFFFFF';
  return TIER_COLORS[tier].text;
}

export const TelemetryHeatmap: React.FC<TelemetryHeatmapProps> = ({
  title,
  subtitle,
  variant,
  items,
  categories,
  activeCategory,
  onCategoryChange,
  selectedId,
  onSelectTile,
  headerRightSlot,
}) => {
  const [filter, setFilter] = useState<HeatmapFilter>('all');
  const [hoveredTile, setHoveredTile] = useState<TelemetryTileItem | null>(null);

  const counts = useMemo(() => {
    let critical = 0;
    let warning = 0;
    let locked = 0;
    for (const item of items) {
      if (item.tier === 'CRITICAL') critical += 1;
      if (item.tier === 'WARNING' || item.tier === 'HIGH_WARNING') warning += 1;
      if (item.isLocked) locked += 1;
    }
    return { all: items.length, critical, warning, locked };
  }, [items]);

  const filteredItems = useMemo(() => {
    return items.filter((item) => {
      if (filter === 'critical') return item.tier === 'CRITICAL';
      if (filter === 'warning') return item.tier === 'WARNING' || item.tier === 'HIGH_WARNING';
      if (filter === 'locked') return item.isLocked;
      return true;
    });
  }, [items, filter]);

  const gridClass =
    variant === 'node'
      ? 'grid grid-cols-5 gap-2 sm:grid-cols-10'
      : 'grid grid-cols-2 gap-2.5 sm:grid-cols-5';

  return (
    <div className="card-surface p-5">
      {/* Header + Category Toggle Tabs */}
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-extrabold text-slate-900 dark:text-white">{title}</h2>
          {subtitle && (
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{subtitle}</p>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {headerRightSlot}
          <div className="inline-flex flex-wrap rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs font-bold dark:border-slate-700 dark:bg-slate-800">
            {categories.map((cat) => (
              <button
                key={cat.id}
                type="button"
                onClick={() => onCategoryChange(cat.id)}
                className={`rounded-lg px-2.5 py-1 transition ${
                  activeCategory === cat.id
                    ? 'bg-white text-indigo-700 shadow-sm dark:bg-slate-900 dark:text-indigo-300'
                    : 'text-slate-600 hover:text-slate-900 dark:text-slate-300 dark:hover:text-white'
                }`}
              >
                {cat.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Filter Bar & Semantic Legend */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-y border-slate-100 py-2.5 dark:border-slate-800">
        <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-bold">
          {(
            [
              ['all', `All (${counts.all})`],
              ['critical', `Critical (${counts.critical})`],
              ['warning', `Warning (${counts.warning})`],
              ['locked', `Locked / Pending HITL (${counts.locked})`],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => setFilter(key)}
              className={`rounded-lg border px-2.5 py-1 transition ${
                filter === key
                  ? 'border-indigo-500 bg-indigo-50 text-indigo-700 dark:border-indigo-400 dark:bg-indigo-950/60 dark:text-indigo-300'
                  : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300'
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {/* Dynamic Semantic Color Legend */}
        <div className="flex flex-wrap items-center gap-3 text-[11px] font-semibold text-slate-600 dark:text-slate-300">
          {(['HEALTHY', 'WARNING', 'HIGH_WARNING', 'CRITICAL'] as HeatmapTier[]).map((t) => (
            <span key={t} className="inline-flex items-center gap-1.5">
              <span
                className="h-3 w-3 rounded-sm shadow-xs"
                style={{ backgroundColor: TIER_COLORS[t].bg }}
              />
              <span>{TIER_COLORS[t].label}</span>
            </span>
          ))}
          <span className="inline-flex items-center gap-1">
            <span className="inline-flex h-4 w-4 items-center justify-center rounded-full bg-slate-900 text-white">
              <Lock className="h-2.5 w-2.5" />
            </span>
            <span>HITL / Locked</span>
          </span>
        </div>
      </div>

      {/* Responsive NOC Cluster Grid */}
      {filteredItems.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-200 py-8 text-center text-xs text-slate-500 dark:border-slate-800">
          No tiles match the active filter.
        </div>
      ) : (
        <div className={gridClass}>
          {filteredItems.map((tile) => {
            const bgHex = tile.tileHex || TIER_COLORS[tile.tier].bg;
            const fgHex = resolveTileTextColor(bgHex, tile.tier);
            const isSelected = selectedId === tile.id;
            const isHovered = hoveredTile?.id === tile.id;
            const lc = tile.lifecycleStage;
            const isAlertFlash = lc === 'ALERT_RAISED';
            const isTesting = lc === 'REMEDIATING' || lc === 'BENCHMARK_TESTING';
            const isManualFault = lc === 'MANUAL_INTERVENTION_NEEDED';
            const isRestored = lc === 'RESOLVED' || Boolean(tile.lifecycleJustRestored);

            return (
              <div key={tile.id} className="relative">
                <button
                  type="button"
                  data-testid={`heatmap-tile-${tile.id}`}
                  onClick={() => onSelectTile(tile)}
                  onMouseEnter={() => setHoveredTile(tile)}
                  onMouseLeave={() => setHoveredTile((cur) => (cur?.id === tile.id ? null : cur))}
                  style={{ backgroundColor: bgHex, color: fgHex }}
                  className={`relative flex w-full flex-col items-center justify-center rounded-xl transition-all duration-500 hover:scale-[1.03] hover:shadow-md ${
                    variant === 'node' ? 'px-1.5 py-2.5' : 'px-3 py-3'
                  } ${
                    isAlertFlash ? 'animate-pulse ring-2 ring-rose-300' : ''
                  } ${
                    isTesting ? 'ring-2 ring-amber-200' : ''
                  } ${
                    isManualFault ? 'ring-2 ring-rose-200' : ''
                  } ${
                    isSelected
                      ? 'ring-2 ring-indigo-600 ring-offset-2 dark:ring-indigo-400 dark:ring-offset-slate-900'
                      : ''
                  }`}
                >
                  <span
                    className={`font-extrabold tracking-tight ${
                      variant === 'node' ? 'text-xs' : 'text-sm'
                    }`}
                  >
                    {tile.shortId}
                  </span>
                  <span
                    className={`mt-0.5 flex items-center gap-0.5 font-bold opacity-95 ${
                      variant === 'node' ? 'text-[10px]' : 'text-xs'
                    }`}
                  >
                    {isTesting && <Loader2 className="h-2.5 w-2.5 animate-spin" />}
                    <span>{tile.lifecycleProgress || tile.primaryMetric}</span>
                  </span>
                  {tile.secondaryLabel && variant === 'rack' && (
                    <span className="mt-0.5 text-[10px] font-semibold opacity-80">
                      {tile.secondaryLabel}
                    </span>
                  )}

                  {tile.isLocked && (
                    <span
                      title={tile.lockLabel || 'Locked / Pending HITL approval'}
                      className={`absolute -right-1 -top-1 inline-flex items-center justify-center gap-0.5 rounded-full bg-slate-950 text-white shadow ring-1 ring-white dark:ring-slate-900 ${
                        isManualFault ? 'h-4 px-1' : 'h-4 w-4'
                      }`}
                    >
                      <Lock className="h-2.5 w-2.5" />
                      {isManualFault && <Wrench className="h-2.5 w-2.5 text-rose-400" />}
                    </span>
                  )}

                  {!tile.isLocked && isRestored && (
                    <span className="absolute -bottom-1.5 rounded-full bg-emerald-950 px-1.5 py-0.2 text-[8px] font-extrabold text-emerald-200 shadow ring-1 ring-white">
                      Restored
                    </span>
                  )}
                </button>

                {/* Rich Hover Tooltip */}
                {isHovered && (
                  <div className="pointer-events-none absolute bottom-full left-1/2 z-40 mb-2 w-56 -translate-x-1/2 rounded-xl border border-slate-700 bg-slate-900 p-3 text-left text-[11px] text-slate-100 shadow-xl">
                    <div className="flex items-center justify-between border-b border-slate-700 pb-1.5 font-extrabold">
                      <span>{tile.id}</span>
                      <span
                        className="rounded px-1.5 py-0.5 text-[10px] font-bold"
                        style={{ backgroundColor: bgHex, color: fgHex }}
                      >
                        {tile.primaryMetric}
                      </span>
                    </div>
                    {tile.subtitle && (
                      <div className="mt-1 text-[10px] text-slate-300">{tile.subtitle}</div>
                    )}
                    <div className="mt-1.5 space-y-1">
                      {tile.tooltipLines.map((line) => (
                        <div key={line.label} className="flex justify-between gap-2">
                          <span className="text-slate-400">{line.label}:</span>
                          <span className="font-mono font-semibold text-white">{line.value}</span>
                        </div>
                      ))}
                      <div className="flex justify-between gap-2 border-t border-slate-800 pt-1">
                        <span className="text-slate-400">Active Job GPUs:</span>
                        <span className="font-mono font-bold text-cyan-300">{tile.activeGpus}</span>
                      </div>
                      {tile.isLocked && (
                        <div className="mt-1 rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-bold text-amber-300">
                          Lock: {tile.lockLabel || 'HITL Pending'}
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
