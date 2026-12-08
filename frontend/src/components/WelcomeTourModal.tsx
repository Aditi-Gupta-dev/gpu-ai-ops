import React, { useState } from 'react';
import { ArrowRight, Cpu, Flame, Rocket, Sparkles, X } from 'lucide-react';
import { useAppSettings } from '../context/AppSettingsContext';

const STEPS = [
  {
    icon: Cpu,
    badge: 'Step 1 of 3 • Health Watchdog',
    title: 'Spotting Sick GPUs up to 3 Days Early',
    description:
      'Think of our first AI agent like a smart fitness watch for 50 supercomputer nodes. Instead of waiting for a chip to crash mid-training, it watches memory repairs and data retries so it can warn us 72 hours early and schedule repairs during quiet windows.',
    tip: 'Look for the "3-Day Warning Score" and auto-picked Zero-Disruption Repair Slots on the Health Watchdog tab.',
  },
  {
    icon: Flame,
    badge: 'Step 2 of 3 • Cooling & Power Guardian',
    title: 'Real Overheating vs. Broken Thermometers',
    description:
      'Supercomputer racks pull massive electricity and run liquid cooling loops. Our Guardian watches heat and coolant flow 24/7 — and knows how to tell a broken sensor (saying -12°C while chips are cool) apart from a real cooling emergency without shutting down healthy jobs!',
    tip: 'This agent is strictly read-only for safety: it sends alerts to engineers and never touches cooling valves automatically.',
  },
  {
    icon: Rocket,
    badge: 'Step 3 of 3 • Cluster Launchpad',
    title: '6-Step Pre-Flight Check & Repeat-Offender Lock',
    description:
      'Before new GPU clusters serve customers, Launchpad runs Firmware, Passive, Stress, Speed (NCCL >= 92% & 100% InfiniBand links), and 24-hour Burn-In tests. Transient glitches retry up to twice; repeat offenders lock in Quarantine automatically!',
    tip: 'Switch between "Simple Mode (Plain English)" and "Architect Mode (Raw Telemetry)" anytime in the top bar!',
  },
];

export const WelcomeTourModal: React.FC = () => {
  const { tourOpen, closeTour } = useAppSettings();
  const [stepIdx, setStepIdx] = useState(0);

  if (!tourOpen) return null;

  const step = STEPS[stepIdx];
  const Icon = step.icon;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm">
      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-800 dark:bg-slate-900">
        <div className="mb-4 flex items-center justify-between">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-indigo-100 px-3 py-1 text-xs font-bold text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
            <Sparkles className="h-3.5 w-3.5" />
            {step.badge}
          </span>
          <button
            type="button"
            onClick={() => {
              setStepIdx(0);
              closeTour(true);
            }}
            aria-label="Close welcome tour"
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="mb-4 flex items-center gap-3">
          <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-cyan-500 text-white shadow-md">
            <Icon className="h-6 w-6" />
          </div>
          <h3 className="text-xl font-extrabold text-slate-900 dark:text-white">{step.title}</h3>
        </div>

        <p className="mb-4 text-sm leading-relaxed text-slate-700 dark:text-slate-300">
          {step.description}
        </p>

        <div className="mb-6 rounded-xl border border-emerald-200 bg-emerald-50/70 p-3 text-xs text-emerald-900 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-200">
          <span className="font-bold">Pro Tip: </span>
          {step.tip}
        </div>

        <div className="flex items-center justify-between">
          <div className="flex gap-1.5">
            {STEPS.map((_, idx) => (
              <span
                key={idx}
                className={`h-2 rounded-full transition-all ${
                  idx === stepIdx ? 'w-6 bg-indigo-600' : 'w-2 bg-slate-300 dark:bg-slate-700'
                }`}
              />
            ))}
          </div>

          <div className="flex items-center gap-2">
            {stepIdx > 0 && (
              <button
                type="button"
                onClick={() => setStepIdx((i) => i - 1)}
                className="rounded-xl px-3.5 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
              >
                Back
              </button>
            )}
            {stepIdx < STEPS.length - 1 ? (
              <button
                type="button"
                onClick={() => setStepIdx((i) => i + 1)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
              >
                Next
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            ) : (
              <button
                type="button"
                onClick={() => {
                  setStepIdx(0);
                  closeTour(true);
                }}
                className="rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
              >
                Let&apos;s Explore Mission Control
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
