import React, { useState } from 'react';
import { Bot, KeyRound, Send, Sparkles, X } from 'lucide-react';
import { CopilotAskResponse, LLMConfig } from '../types/api';
import { apiFetch } from '../utils/apiClient';

interface CopilotDrawerProps {
  open: boolean;
  onClose: () => void;
  llmConfig: LLMConfig | null;
  onOpenSettings: () => void;
}

interface ChatTurn {
  role: 'user' | 'assistant';
  content: string;
  meta?: string;
}

const SUGGESTED_PROMPTS = [
  'Summarize fleet health & top risks right now',
  'Which GPUs have 72h warnings and what repair slots were booked?',
  'Are any racks showing broken sensors vs. real overheating?',
  'Which nodes are quarantined or cluster-held right now?',
];

export const CopilotDrawer: React.FC<CopilotDrawerProps> = ({
  open,
  onClose,
  llmConfig,
  onOpenSettings,
}) => {
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [turns, setTurns] = useState<ChatTurn[]>([
    {
      role: 'assistant',
      content:
        'Hi! I am the CoreWeave AI Ops Copilot. Ask me anything about live GPU health, 72-hour predictions, cooling/power alerts, or cluster launch gates.',
    },
  ]);

  if (!open) return null;

  const sendQuestion = async (q: string) => {
    const trimmed = q.trim();
    if (!trimmed || loading) return;

    const nextTurns: ChatTurn[] = [...turns, { role: 'user', content: trimmed }];
    setTurns(nextTurns);
    setInput('');
    setLoading(true);

    try {
      const res = await apiFetch<CopilotAskResponse>('/api/copilot/ask', {
        method: 'POST',
        body: JSON.stringify({
          question: trimmed,
          history: nextTurns.slice(-6).map((t) => ({ role: t.role, content: t.content })),
        }),
      });
      const modeLabel = res.used_llm
        ? `${res.provider === 'groq' ? 'Groq' : 'OpenAI'}${res.ssl_bypassed ? ' (SSL Bypass)' : ''} • ${res.model}`
        : 'Grounded Telemetry Fallback';
      setTurns((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: res.answer,
          meta: `Tick #${res.grounded_tick} • ${modeLabel}`,
        },
      ]);
    } catch (err) {
      setTurns((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: err instanceof Error ? err.message : 'Unable to reach AI Copilot right now.',
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/40 backdrop-blur-[1px]">
      <div className="flex h-full w-full max-w-md flex-col border-l border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-900">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3.5 dark:border-slate-800">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-600 to-cyan-500 text-white">
              <Bot className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-extrabold text-slate-900 dark:text-white">
                AI Ops Copilot
              </div>
              <div className="text-[11px] text-slate-500 dark:text-slate-400">
                {llmConfig?.has_api_key
                  ? `${llmConfig.provider === 'groq' ? 'Groq' : 'OpenAI'}${
                      llmConfig.bypass_ssl ? ' (SSL Bypass)' : ''
                    } • ${llmConfig.model}`
                  : 'Groq Default (Add key in LLM Settings)'}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={onOpenSettings}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-[11px] font-bold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
              title="Configure Groq / Corporate OpenAI Key"
            >
              <KeyRound className="h-3 w-3" />
              Keys
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close Copilot"
              className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Quick Prompts */}
        <div className="border-b border-slate-100 bg-slate-50/70 px-4 py-2.5 dark:border-slate-800 dark:bg-slate-950/40">
          <div className="mb-1.5 flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider text-slate-500">
            <Sparkles className="h-3 w-3 text-indigo-500" />
            Quick Questions
          </div>
          <div className="flex flex-wrap gap-1.5">
            {SUGGESTED_PROMPTS.map((q) => (
              <button
                key={q}
                type="button"
                disabled={loading}
                onClick={() => sendQuestion(q)}
                className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-left text-[11px] font-medium text-slate-700 hover:border-indigo-300 hover:bg-indigo-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
              >
                {q}
              </button>
            ))}
          </div>
        </div>

        {/* Messages */}
        <div className="flex-1 space-y-3 overflow-y-auto p-4 text-xs">
          {turns.map((t, idx) => (
            <div
              key={idx}
              className={`flex flex-col ${t.role === 'user' ? 'items-end' : 'items-start'}`}
            >
              <div
                className={`max-w-[88%] whitespace-pre-wrap rounded-2xl px-3.5 py-2.5 leading-relaxed ${
                  t.role === 'user'
                    ? 'bg-indigo-600 text-white'
                    : 'border border-slate-200 bg-slate-50 text-slate-800 dark:border-slate-800 dark:bg-slate-800/80 dark:text-slate-100'
                }`}
              >
                {t.content}
              </div>
              {t.meta && (
                <span className="mt-1 px-1 text-[10px] text-slate-400">{t.meta}</span>
              )}
            </div>
          ))}
          {loading && (
            <div className="inline-flex items-center gap-2 rounded-xl bg-slate-100 px-3 py-2 text-xs text-slate-500 dark:bg-slate-800">
              <span className="h-2 w-2 animate-ping rounded-full bg-indigo-500" />
              Analyzing live telemetry...
            </div>
          )}
        </div>

        {/* Input */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendQuestion(input);
          }}
          className="flex items-center gap-2 border-t border-slate-200 p-3 dark:border-slate-800"
        >
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask about nodes, racks, jobs, or quarantines..."
            className="flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs outline-none focus:border-indigo-500 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
          />
          <button
            type="submit"
            disabled={loading || !input.trim()}
            aria-label="Send question"
            className="inline-flex items-center justify-center rounded-xl bg-indigo-600 p-2.5 text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            <Send className="h-4 w-4" />
          </button>
        </form>
      </div>
    </div>
  );
};
