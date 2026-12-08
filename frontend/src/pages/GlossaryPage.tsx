import React, { useEffect, useState } from 'react';
import { BookOpen, Search } from 'lucide-react';
import { useAppSettings } from '../context/AppSettingsContext';
import { apiFetch } from '../utils/apiClient';
import { INTERACTIVE_GLOSSARY } from '../utils/plainEnglish';

interface DataDictionaryEntry {
  dataset_name: string;
  column_name: string;
  data_type: string;
  unit_or_values: string;
  healthy_spec_range: string;
  fail_trigger_or_role: string;
  source_name: string;
}

export const GlossaryPage: React.FC = () => {
  const { viewMode } = useAppSettings();
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState<string>('All');
  const [dictEntries, setDictEntries] = useState<DataDictionaryEntry[]>([]);

  useEffect(() => {
    apiFetch<{ entries: DataDictionaryEntry[] }>('/api/glossary')
      .then((res) => setDictEntries(res.entries))
      .catch(() => {});
  }, []);

  const filteredGuide = INTERACTIVE_GLOSSARY.filter((item) => {
    const matchesCat = category === 'All' || item.category === category;
    const q = query.trim().toLowerCase();
    const matchesQuery =
      !q ||
      item.term.toLowerCase().includes(q) ||
      item.simpleName.toLowerCase().includes(q) ||
      item.plainExplanation.toLowerCase().includes(q) ||
      item.analogy.toLowerCase().includes(q);
    return matchesCat && matchesQuery;
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-extrabold text-slate-900 dark:text-white">
            <BookOpen className="h-6 w-6 text-indigo-600 dark:text-indigo-400" />
            Interactive Data Center Guide
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Every mysterious GPU, liquid-cooling, and supercomputer networking term translated into
            plain English with everyday analogies.
          </p>
        </div>

        <div className="relative w-full sm:w-72">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search XID, HBM, CDU, NCCL..."
            className="w-full rounded-xl border border-slate-200 bg-white py-2 pl-9 pr-3 text-xs outline-none focus:border-indigo-500 dark:border-slate-700 dark:bg-slate-900"
          />
        </div>
      </div>

      <div className="flex flex-wrap gap-2 text-xs font-bold">
        {['All', 'Chip Health', 'Cooling & Power', 'Networking & Launch'].map((cat) => (
          <button
            key={cat}
            type="button"
            onClick={() => setCategory(cat)}
            className={`rounded-xl px-3.5 py-1.5 transition ${
              category === cat
                ? 'bg-indigo-600 text-white'
                : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300'
            }`}
          >
            {cat}
          </button>
        ))}
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        {filteredGuide.map((item) => (
          <div key={item.term} className="card-surface p-5">
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="rounded-lg bg-indigo-100 px-2 py-0.5 text-[11px] font-bold text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
                {item.category}
              </span>
              <span className="font-mono text-[11px] text-slate-500">{item.term}</span>
            </div>
            <h2 className="mb-1.5 text-base font-extrabold text-slate-900 dark:text-white">
              {viewMode === 'simple' ? item.simpleName : item.term}
            </h2>
            <p className="mb-3 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
              {item.plainExplanation}
            </p>
            <div className="mb-3 rounded-xl bg-indigo-50/70 p-3 text-xs text-indigo-900 dark:bg-indigo-950/40 dark:text-indigo-200">
              <span className="font-bold">Everyday Analogy: </span>
              {item.analogy}
            </div>
            <div className="grid grid-cols-2 gap-2 text-[11px]">
              <div className="rounded-lg bg-emerald-50 px-2.5 py-1.5 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300">
                <span className="font-bold">Normal: </span>
                {item.normalRange}
              </div>
              <div className="rounded-lg bg-rose-50 px-2.5 py-1.5 text-rose-800 dark:bg-rose-950/40 dark:text-rose-300">
                <span className="font-bold">Alert: </span>
                {item.dangerTrigger}
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Live CSV Data Dictionary Reference */}
      {dictEntries.length > 0 && (
        <div className="card-surface p-5">
          <h3 className="mb-3 text-sm font-extrabold text-slate-900 dark:text-white">
            Dataset Schema &amp; Industry Engineering References ({dictEntries.length} fields)
          </h3>
          <div className="max-h-72 overflow-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-[11px] uppercase text-slate-500 dark:border-slate-800">
                <tr>
                  <th className="py-2 pr-3">Agent / Dataset</th>
                  <th className="py-2 pr-3">Telemetry Field</th>
                  <th className="py-2 pr-3">Healthy Spec</th>
                  <th className="py-2 pr-3">Trigger / Role</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {dictEntries.map((row, idx) => (
                  <tr key={idx}>
                    <td className="py-2 pr-3 font-semibold">{row.dataset_name}</td>
                    <td className="py-2 pr-3 font-mono text-[11px] text-indigo-600 dark:text-indigo-400">
                      {row.column_name}
                    </td>
                    <td className="py-2 pr-3">{row.healthy_spec_range}</td>
                    <td className="py-2 pr-3 text-slate-600 dark:text-slate-300">
                      {row.fail_trigger_or_role}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
