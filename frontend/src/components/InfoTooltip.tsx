import React, { useState } from 'react';
import { HelpCircle, X } from 'lucide-react';
import { useAppSettings } from '../context/AppSettingsContext';
import { METRIC_TOOLTIPS } from '../utils/plainEnglish';

interface InfoTooltipProps {
  metricKey: keyof typeof METRIC_TOOLTIPS | string;
  align?: 'left' | 'right';
}

export const InfoTooltip: React.FC<InfoTooltipProps> = ({ metricKey, align = 'left' }) => {
  const [open, setOpen] = useState(false);
  const { viewMode } = useAppSettings();
  const meta = METRIC_TOOLTIPS[metricKey];
  if (!meta) return null;

  return (
    <span
      className="relative inline-flex items-center align-middle"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          setOpen((prev) => !prev);
        }}
        aria-label={`Explain ${meta.titleSimple}`}
        className="ml-1.5 inline-flex h-4 w-4 items-center justify-center rounded-full text-slate-400 hover:bg-indigo-100 hover:text-indigo-600 dark:hover:bg-indigo-950 dark:hover:text-indigo-300 transition"
      >
        <HelpCircle className="h-3.5 w-3.5" />
      </button>

      {open && (
        <div
          className={`absolute top-6 z-50 w-72 rounded-xl border border-slate-200 bg-white p-3.5 text-left shadow-xl dark:border-slate-700 dark:bg-slate-900 ${
            align === 'right' ? 'right-0' : 'left-0'
          }`}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="mb-1.5 flex items-start justify-between gap-2">
            <span className="text-xs font-bold text-indigo-600 dark:text-indigo-400">
              {viewMode === 'simple' ? meta.titleSimple : meta.titleArchitect}
            </span>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          <p className="mb-2 text-xs leading-relaxed text-slate-700 dark:text-slate-200">
            <span className="font-semibold">What it measures: </span>
            {meta.whatItMeasures}
          </p>
          <p className="mb-2 rounded-lg bg-slate-100 px-2 py-1.5 text-[11px] font-medium text-slate-800 dark:bg-slate-800 dark:text-slate-200">
            {meta.normalVsDanger}
          </p>
          <p className="text-[11px] italic text-emerald-700 dark:text-emerald-400">
            Analogy: {meta.analogy}
          </p>
        </div>
      )}
    </span>
  );
};
