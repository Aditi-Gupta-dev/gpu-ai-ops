import React, { useEffect, useState } from 'react';
import {
  CheckCircle2,
  Eye,
  EyeOff,
  KeyRound,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  Wifi,
  X,
  XCircle,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { LLMConfig, LLMProviderType, LLMTestResponse } from '../types/api';
import { apiFetch } from '../utils/apiClient';

interface LLMSettingsModalProps {
  open: boolean;
  onClose: () => void;
  config: LLMConfig | null;
  onConfigUpdated: (cfg: LLMConfig) => void;
}

const GROQ_PRESET = {
  base_url: 'https://api.groq.com/openai/v1',
  model: 'llama-3.3-70b-versatile',
  bypass_ssl: false,
};

const OPENAI_CORPORATE_PRESET = {
  base_url: 'https://api.openai.com/v1',
  model: 'gpt-4o-mini',
  bypass_ssl: true,
};

export const LLMSettingsModal: React.FC<LLMSettingsModalProps> = ({
  open,
  onClose,
  config,
  onConfigUpdated,
}) => {
  const { user } = useAuth();
  const canEdit = user?.role === 'operator' || user?.role === 'admin';

  const [provider, setProvider] = useState<LLMProviderType>('groq');
  const [apiKey, setApiKey] = useState('');
  const [showKey, setShowKey] = useState(false);
  const [baseUrl, setBaseUrl] = useState(GROQ_PRESET.base_url);
  const [model, setModel] = useState(GROQ_PRESET.model);
  const [bypassSsl, setBypassSsl] = useState(false);

  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<LLMTestResponse | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (open && config) {
      setProvider(config.provider);
      setBaseUrl(config.base_url);
      setModel(config.model);
      setBypassSsl(config.bypass_ssl);
      setApiKey('');
      setTestResult(null);
      setStatusMsg(null);
      setErrorMsg(null);
    }
  }, [open, config]);

  if (!open) return null;

  const selectProvider = (next: LLMProviderType) => {
    setProvider(next);
    setTestResult(null);
    if (next === 'groq') {
      setBaseUrl(GROQ_PRESET.base_url);
      setModel(GROQ_PRESET.model);
      setBypassSsl(GROQ_PRESET.bypass_ssl);
    } else {
      setBaseUrl(OPENAI_CORPORATE_PRESET.base_url);
      setModel(OPENAI_CORPORATE_PRESET.model);
      setBypassSsl(OPENAI_CORPORATE_PRESET.bypass_ssl);
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canEdit) return;
    setSaving(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const payload: Record<string, unknown> = {
        provider,
        base_url: baseUrl.trim(),
        model: model.trim(),
        bypass_ssl: bypassSsl,
      };
      if (apiKey.trim()) {
        payload.api_key = apiKey.trim();
      }
      const updated = await apiFetch<LLMConfig>('/api/llm/config', {
        method: 'PUT',
        body: JSON.stringify(payload),
      });
      onConfigUpdated(updated);
      setApiKey('');
      setStatusMsg(
        `Saved ${updated.provider === 'groq' ? 'Groq (Default)' : 'Corporate OpenAI'}${
          updated.bypass_ssl ? ' with SSL bypass enabled' : ''
        }.`
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to save LLM settings.');
    } finally {
      setSaving(false);
    }
  };

  const handleReset = async () => {
    if (!canEdit) return;
    setSaving(true);
    setErrorMsg(null);
    setStatusMsg(null);
    setTestResult(null);
    try {
      const resetCfg = await apiFetch<LLMConfig>('/api/llm/reset', { method: 'POST' });
      onConfigUpdated(resetCfg);
      setProvider(resetCfg.provider);
      setBaseUrl(resetCfg.base_url);
      setModel(resetCfg.model);
      setBypassSsl(resetCfg.bypass_ssl);
      setApiKey('');
      setStatusMsg('Reset to default Groq provider.');
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to reset LLM settings.');
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    if (!canEdit) return;
    setTesting(true);
    setTestResult(null);
    setErrorMsg(null);
    try {
      const res = await apiFetch<LLMTestResponse>('/api/llm/test', {
        method: 'POST',
        body: JSON.stringify({
          provider,
          api_key: apiKey.trim() || undefined,
          base_url: baseUrl.trim(),
          model: model.trim(),
          bypass_ssl: bypassSsl,
        }),
      });
      setTestResult(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Connection test failed.');
    } finally {
      setTesting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm">
      <div className="w-full max-w-xl rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-800 dark:bg-slate-900">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-100 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
              <KeyRound className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
                AI / LLM Provider Settings
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Loaded from <code>.env</code> (Groq default) • Override with Corporate OpenAI + SSL Bypass
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close LLM settings"
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Provider Quick Cards */}
        <div className="mb-4 grid grid-cols-2 gap-3">
          <button
            type="button"
            disabled={!canEdit}
            onClick={() => selectProvider('groq')}
            className={`rounded-xl border p-3 text-left transition ${
              provider === 'groq'
                ? 'border-indigo-500 bg-indigo-50/70 dark:border-indigo-500 dark:bg-indigo-950/50'
                : 'border-slate-200 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/50'
            }`}
          >
            <div className="flex items-center justify-between text-xs font-extrabold text-slate-900 dark:text-white">
              <span>Groq LLM (Default)</span>
              <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] text-indigo-700 dark:bg-indigo-900 dark:text-indigo-200">
                DEFAULT
              </span>
            </div>
            <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
              Ultra-fast Llama 3.3 70B via <code>api.groq.com</code> (standard TLS).
            </p>
          </button>

          <button
            type="button"
            disabled={!canEdit}
            onClick={() => selectProvider('openai_corporate')}
            className={`rounded-xl border p-3 text-left transition ${
              provider === 'openai_corporate'
                ? 'border-amber-500 bg-amber-50/70 dark:border-amber-500 dark:bg-amber-950/40'
                : 'border-slate-200 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/50'
            }`}
          >
            <div className="flex items-center justify-between text-xs font-extrabold text-slate-900 dark:text-white">
              <span>OpenAI / Corporate Net</span>
              <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] text-amber-800 dark:bg-amber-900 dark:text-amber-200">
                SSL BYPASS
              </span>
            </div>
            <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
              Uses OpenAI API key + Base URL with TLS verification bypassed.
            </p>
          </button>
        </div>

        <form onSubmit={handleSave} className="space-y-3.5 text-xs">
          <div>
            <div className="mb-1 flex items-center justify-between">
              <label className="font-bold text-slate-700 dark:text-slate-300">
                API Key {provider === 'groq' ? '(Groq)' : '(OpenAI / Corporate)'}
              </label>
              {config?.has_api_key && (
                <span className="font-mono text-[11px] text-emerald-600 dark:text-emerald-400">
                  Saved: {config.api_key_preview}
                </span>
              )}
            </div>
            <div className="relative">
              <input
                type={showKey ? 'text' : 'password'}
                disabled={!canEdit}
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={
                  config?.has_api_key
                    ? 'Leave blank to keep saved key, or paste a new key...'
                    : provider === 'groq'
                    ? 'gsk_...'
                    : 'sk-...'
                }
                className="w-full rounded-xl border border-slate-300 bg-white py-2 pl-3 pr-9 text-xs outline-none focus:border-indigo-500 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
              />
              <button
                type="button"
                onClick={() => setShowKey((s) => !s)}
                className="absolute right-2.5 top-2 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                aria-label={showKey ? 'Hide API key' : 'Show API key'}
              >
                {showKey ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-bold text-slate-700 dark:text-slate-300">
                Base URL
              </label>
              <input
                type="url"
                required
                disabled={!canEdit}
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                placeholder="https://api.groq.com/openai/v1"
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-mono text-[11px] outline-none focus:border-indigo-500 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
              />
            </div>

            <div>
              <label className="mb-1 block font-bold text-slate-700 dark:text-slate-300">
                Model Name
              </label>
              <input
                type="text"
                required
                disabled={!canEdit}
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder={provider === 'groq' ? 'llama-3.3-70b-versatile' : 'gpt-4o-mini'}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-mono text-[11px] outline-none focus:border-indigo-500 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
              />
            </div>
          </div>

          <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50/60 p-3 dark:border-amber-900/60 dark:bg-amber-950/30">
            <input
              type="checkbox"
              disabled={!canEdit}
              checked={bypassSsl}
              onChange={(e) => setBypassSsl(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
            />
            <div>
              <div className="flex items-center gap-1.5 font-bold text-amber-900 dark:text-amber-200">
                <ShieldAlert className="h-3.5 w-3.5" />
                Bypass SSL Verification (Open Corporate Network / Proxy)
              </div>
              <p className="mt-0.5 text-[11px] text-amber-800/90 dark:text-amber-300/80">
                Enable when using an OpenAI corporate network gateway or self-signed SSL proxy.
              </p>
            </div>
          </label>

          {statusMsg && (
            <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 font-semibold text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{statusMsg}</span>
            </div>
          )}

          {errorMsg && (
            <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 font-semibold text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">
              <XCircle className="h-4 w-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          {testResult && (
            <div
              className={`rounded-xl border px-3 py-2.5 ${
                testResult.ok
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200'
                  : 'border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200'
              }`}
            >
              <div className="flex items-center justify-between font-bold">
                <span className="flex items-center gap-1.5">
                  {testResult.ok ? (
                    <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  ) : (
                    <XCircle className="h-4 w-4 text-rose-600" />
                  )}
                  {testResult.ok ? 'LLM Connection Verified' : 'Connection Failed'}
                </span>
                <span className="font-mono text-[11px]">{testResult.latency_ms} ms</span>
              </div>
              <p className="mt-1 text-[11px]">
                {testResult.ok ? `Reply: "${testResult.reply_preview}"` : testResult.error}
              </p>
            </div>
          )}

          {!canEdit && (
            <p className="text-[11px] text-slate-500">
              Sign in as an <strong>Operator</strong> or <strong>Admin</strong> to edit LLM credentials.
            </p>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
            <button
              type="button"
              disabled={!canEdit || saving}
              onClick={handleReset}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-2 font-bold text-slate-600 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset to Groq Default
            </button>

            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={!canEdit || testing}
                onClick={handleTest}
                className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2 font-bold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300"
              >
                <Wifi className="h-3.5 w-3.5" />
                {testing ? 'Testing...' : 'Test Connection'}
              </button>

              <button
                type="submit"
                disabled={!canEdit || saving}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                <Sparkles className="h-3.5 w-3.5" />
                {saving ? 'Saving...' : 'Save Settings'}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
};
