import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowRight, Cpu, ShieldCheck, Sparkles } from 'lucide-react';
import { useAuth } from '../context/AuthContext';

export const SignInPage: React.FC = () => {
  const {
    user,
    signin,
    signout,
    tryDemoAccount,
    tryDemoComputeSreAccount,
    tryDemoFacilitiesOpsAccount,
  } = useAuth();
  const navigate = useNavigate();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!email.includes('@')) {
      setError('Please enter a valid email address.');
      return;
    }
    if (!password) {
      setError('Please enter your password.');
      return;
    }
    setSubmitting(true);
    try {
      await signin(email, password);
      navigate('/dashboard');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to sign in.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleDemoLogin = async () => {
    setError(null);
    setSubmitting(true);
    try {
      await tryDemoAccount();
      navigate('/dashboard');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Demo login failed.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleDemoComputeSreLogin = async () => {
    setError(null);
    setSubmitting(true);
    try {
      await tryDemoComputeSreAccount();
      navigate('/agents/alert-triage');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Compute SRE demo login failed.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleDemoFacilitiesOpsLogin = async () => {
    setError(null);
    setSubmitting(true);
    try {
      await tryDemoFacilitiesOpsAccount();
      navigate('/agents/alert-triage');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Facilities Ops demo login failed.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-slate-100 via-indigo-50/40 to-cyan-50/50 p-4 dark:from-slate-950 dark:via-slate-900 dark:to-indigo-950/30">
      <div className="grid w-full max-w-4xl overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-900 md:grid-cols-2">
        {/* Left Hero */}
        <div className="flex flex-col justify-between bg-gradient-to-br from-indigo-600 via-indigo-700 to-cyan-600 p-8 text-white">
          <div>
            <div className="mb-6 inline-flex items-center gap-2 rounded-full bg-white/15 px-3 py-1 text-xs font-bold backdrop-blur">
              <Sparkles className="h-3.5 w-3.5" />
              Autonomous GPU Data Center AI Ops
            </div>
            <h1 className="mb-3 text-3xl font-extrabold leading-tight">
              CoreWeave Fleet Mission Control
            </h1>
            <p className="text-sm leading-relaxed text-indigo-100">
              Four autonomous AI agents watch 50 GPU nodes, 25 cooling racks, launch pipelines,
              and incident triage &amp; remediation 24/7 — explained in plain English for everyone.
            </p>
          </div>
          <div className="mt-8 space-y-3 text-xs text-indigo-100">
            <div className="flex items-center gap-2.5">
              <Cpu className="h-4 w-4 text-cyan-300" />
              <span>72-hour early chip failure forecasting + zero-disruption repair slots</span>
            </div>
            <div className="flex items-center gap-2.5">
              <ShieldCheck className="h-4 w-4 text-emerald-300" />
              <span>Sensor fault separation + strictly read-only cooling safety</span>
            </div>
          </div>
        </div>

        {/* Right Form */}
        <div className="p-8">
          <h2 className="mb-1 text-2xl font-extrabold text-slate-900 dark:text-white">Sign In</h2>
          <p className="mb-6 text-xs text-slate-500 dark:text-slate-400">
            Access live autonomous GPU operations or launch instantly with the demo account.
          </p>

          {user && (
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2.5 text-xs text-indigo-900 dark:border-indigo-900 dark:bg-indigo-950/60 dark:text-indigo-200">
              <span>
                Signed in as <strong>{user.email}</strong>
              </span>
              <div className="flex items-center gap-2">
                <Link to="/dashboard" className="font-bold underline">
                  Go to Dashboard
                </Link>
                <button
                  type="button"
                  onClick={signout}
                  className="rounded-lg bg-white px-2 py-1 font-bold text-rose-600 shadow-sm hover:bg-rose-50 dark:bg-slate-900 dark:text-rose-400"
                >
                  Clear Session
                </button>
              </div>
            </div>
          )}

          {error && (
            <div
              role="alert"
              className="mb-4 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs font-semibold text-rose-700 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-300"
            >
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label className="mb-1.5 block text-xs font-bold text-slate-700 dark:text-slate-300">
                Email Address
              </label>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="operator@coreweave-ai.ops"
                className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
              />
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-bold text-slate-700 dark:text-slate-300">
                Password
              </label>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
              />
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-60 transition"
            >
              <span>{submitting ? 'Signing In...' : 'Sign In'}</span>
              <ArrowRight className="h-4 w-4" />
            </button>
          </form>

          <div className="my-5 flex items-center gap-3 text-xs text-slate-400">
            <div className="h-px flex-1 bg-slate-200 dark:bg-slate-800" />
            <span>OR</span>
            <div className="h-px flex-1 bg-slate-200 dark:bg-slate-800" />
          </div>

          <div className="space-y-2">
            <button
              type="button"
              data-testid="demo-login-btn"
              disabled={submitting}
              onClick={handleDemoLogin}
              className="flex w-full items-center justify-center gap-2 rounded-xl border-2 border-indigo-200 bg-indigo-50/70 px-4 py-2.5 text-sm font-bold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300 dark:hover:bg-indigo-900/60 transition"
            >
              <Sparkles className="h-4 w-4" />
              Try Demo Account (1-Click)
            </button>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                data-testid="demo-compute-sre-btn"
                disabled={submitting}
                onClick={handleDemoComputeSreLogin}
                className="flex items-center justify-center rounded-xl border border-cyan-200 bg-cyan-50/60 px-2.5 py-2 text-[11px] font-bold text-cyan-800 hover:bg-cyan-100 dark:border-cyan-800 dark:bg-cyan-950/40 dark:text-cyan-300 transition"
              >
                Compute SRE RBAC
              </button>
              <button
                type="button"
                data-testid="demo-facilities-ops-btn"
                disabled={submitting}
                onClick={handleDemoFacilitiesOpsLogin}
                className="flex items-center justify-center rounded-xl border border-emerald-200 bg-emerald-50/60 px-2.5 py-2 text-[11px] font-bold text-emerald-800 hover:bg-emerald-100 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300 transition"
              >
                Facilities Ops RBAC
              </button>
            </div>
          </div>

          <p className="mt-6 text-center text-xs text-slate-500 dark:text-slate-400">
            New to the platform?{' '}
            <Link to="/signup" className="font-bold text-indigo-600 hover:underline dark:text-indigo-400">
              Create an account
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
};
