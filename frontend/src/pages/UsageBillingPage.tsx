import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  AlertTriangle,
  Building2,
  CheckCircle2,
  CreditCard,
  FileSpreadsheet,
  Receipt,
  Scale,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { InfoTooltip } from '../components/InfoTooltip';
import { useAppSettings } from '../context/AppSettingsContext';
import { useAuth } from '../context/AuthContext';
import { useLiveOps } from '../context/LiveOpsContext';
import {
  BillingException,
  CustomerContract,
  CustomerRecord,
  DraftInvoice,
  GPUUsageRecord,
  InvoiceValidationResult,
  PrepaymentTransaction,
  SLACreditRecord,
  UsageBillingOverview,
} from '../types/api';
import { apiFetch } from '../utils/apiClient';

export const UsageBillingPage: React.FC = () => {
  const { viewMode } = useAppSettings();
  const { user } = useAuth();
  const { lastUpdatedAt } = useLiveOps();

  const [overview, setOverview] = useState<UsageBillingOverview | null>(null);
  const [invoices, setInvoices] = useState<DraftInvoice[]>([]);
  const [exceptions, setExceptions] = useState<BillingException[]>([]);
  const [customers, setCustomers] = useState<CustomerRecord[]>([]);
  const [contracts, setContracts] = useState<CustomerContract[]>([]);
  const [usageRows, setUsageRows] = useState<GPUUsageRecord[]>([]);
  const [prepayments, setPrepayments] = useState<{
    reconciliation: { total_ending_balance: string; anomalies_count: number; transactions_checked: number };
    transactions: PrepaymentTransaction[];
  } | null>(null);
  const [slaCredits, setSlaCredits] = useState<SLACreditRecord[]>([]);
  const [reports, setReports] = useState<{
    exceptions_by_code: Record<string, number>;
    revenue_leakage_by_code: Record<string, string>;
    overbilling_by_code: Record<string, string>;
  } | null>(null);

  const [selectedInvoiceId, setSelectedInvoiceId] = useState<string>('');
  const [validationDetail, setValidationDetail] = useState<InvoiceValidationResult | null>(null);
  const [activeTab, setActiveTab] = useState<
    'validation' | 'exceptions' | 'customers_usage' | 'prepay_sla' | 'analytics_audit'
  >('validation');

  // Filters
  const [customerFilter, setCustomerFilter] = useState('');
  const [contractFilter, setContractFilter] = useState('');
  const [clusterFilter, setClusterFilter] = useState('');
  const [gpuModelFilter, setGpuModelFilter] = useState('');
  const [periodFilter, setPeriodFilter] = useState('');
  const [exceptionCategoryFilter, setExceptionCategoryFilter] = useState('');
  const [invoiceStatusFilter, setInvoiceStatusFilter] = useState('');

  const [decisionNote, setDecisionNote] = useState('Verified usage logs against contract rate card & SLA records.');
  const [busyId, setBusyId] = useState<string | null>(null);
  const [feedbackMsg, setFeedbackMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const canApproveFinance = user?.role === 'finance' || user?.role === 'admin';

  const loadBillingData = useCallback(async () => {
    try {
      setLoadError(null);
      const ov = await apiFetch<UsageBillingOverview>('/api/usage-billing/overview');
      setOverview(ov);

      const invParams = new URLSearchParams({ limit: '60' });
      if (customerFilter) invParams.set('customer_id', customerFilter);
      if (contractFilter) invParams.set('contract_id', contractFilter);
      if (invoiceStatusFilter) invParams.set('invoice_status', invoiceStatusFilter);

      const exParams = new URLSearchParams({ limit: '80' });
      if (customerFilter) exParams.set('customer_id', customerFilter);
      if (contractFilter) exParams.set('contract_id', contractFilter);
      if (periodFilter) exParams.set('billing_period', periodFilter);
      if (exceptionCategoryFilter) exParams.set('exception_code', exceptionCategoryFilter);

      const uParams = new URLSearchParams({ limit: '60' });
      if (customerFilter) uParams.set('customer_id', customerFilter);
      if (contractFilter) uParams.set('contract_id', contractFilter);
      if (clusterFilter) uParams.set('cluster_id', clusterFilter);
      if (gpuModelFilter) uParams.set('gpu_model', gpuModelFilter);
      if (periodFilter) uParams.set('billing_period', periodFilter);

      const ctrParams = new URLSearchParams({ limit: '60' });
      if (customerFilter) ctrParams.set('customer_id', customerFilter);
      if (clusterFilter) ctrParams.set('cluster_id', clusterFilter);
      if (gpuModelFilter) ctrParams.set('gpu_model', gpuModelFilter);

      const [invList, exList, custList, ctrList, uList, ppData, slaList, repData] = await Promise.all([
        apiFetch<DraftInvoice[]>(`/api/usage-billing/invoices?${invParams.toString()}`),
        apiFetch<BillingException[]>(`/api/usage-billing/exceptions?${exParams.toString()}`),
        apiFetch<CustomerRecord[]>('/api/usage-billing/customers?limit=60'),
        apiFetch<CustomerContract[]>(`/api/usage-billing/contracts?${ctrParams.toString()}`),
        apiFetch<GPUUsageRecord[]>(`/api/usage-billing/usage?${uParams.toString()}`),
        apiFetch<{
          reconciliation: { total_ending_balance: string; anomalies_count: number; transactions_checked: number };
          transactions: PrepaymentTransaction[];
        }>(`/api/usage-billing/prepayments?limit=60${contractFilter ? `&contract_id=${contractFilter}` : ''}`),
        apiFetch<SLACreditRecord[]>(`/api/usage-billing/sla-credits?limit=60${customerFilter ? `&customer_id=${customerFilter}` : ''}`),
        apiFetch<{
          exceptions_by_code: Record<string, number>;
          revenue_leakage_by_code: Record<string, string>;
          overbilling_by_code: Record<string, string>;
        }>('/api/usage-billing/reports'),
      ]);

      setInvoices(invList);
      setExceptions(exList);
      setCustomers(custList);
      setContracts(ctrList);
      setUsageRows(uList);
      setPrepayments(ppData);
      setSlaCredits(slaList);
      setReports(repData);

      if (!selectedInvoiceId) {
        const firstExcInv = exList[0]?.invoice_id || invList[0]?.invoice_id || '';
        if (firstExcInv) setSelectedInvoiceId(firstExcInv);
      }
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : 'Unable to load Usage Billing API.');
    }
  }, [
    selectedInvoiceId,
    customerFilter,
    contractFilter,
    clusterFilter,
    gpuModelFilter,
    periodFilter,
    exceptionCategoryFilter,
    invoiceStatusFilter,
  ]);

  useEffect(() => {
    loadBillingData();
  }, [loadBillingData, lastUpdatedAt]);

  useEffect(() => {
    if (!selectedInvoiceId) return;
    apiFetch<InvoiceValidationResult>(`/api/usage-billing/invoices/${selectedInvoiceId}`)
      .then(setValidationDetail)
      .catch(() => {});
  }, [selectedInvoiceId, lastUpdatedAt]);

  const handleValidateInvoice = async (invoiceId: string) => {
    setBusyId(invoiceId);
    setErrorMsg(null);
    setFeedbackMsg(null);
    try {
      const res = await apiFetch<InvoiceValidationResult>(
        `/api/usage-billing/invoices/${invoiceId}/validate`,
        { method: 'POST' }
      );
      setValidationDetail(res);
      setFeedbackMsg(`Validated ${invoiceId}: status=${res.validation_status}, diff=${res.discrepancy_amount} ${res.invoice.currency}.`);
      await loadBillingData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Validation failed');
    } finally {
      setBusyId(null);
    }
  };

  const handleFinanceDecision = async (exc: BillingException, action: 'approve' | 'reject') => {
    setBusyId(exc.exception_id);
    setErrorMsg(null);
    setFeedbackMsg(null);
    try {
      await apiFetch(`/api/usage-billing/exceptions/${exc.exception_id}/${action}`, {
        method: 'POST',
        body: JSON.stringify({ comments: decisionNote }),
      });
      setFeedbackMsg(
        `Finance decision recorded (${action.toUpperCase()}) for ${exc.exception_id} on ${exc.invoice_id} (original invoice preserved immutably).`
      );
      await loadBillingData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Approval action failed');
    } finally {
      setBusyId(null);
    }
  };

  const exceptionChartData = useMemo(() => {
    if (!reports) return [];
    return Object.entries(reports.exceptions_by_code)
      .map(([code, count]) => ({
        code: viewMode === 'simple' ? code.replace(/_/g, ' ') : code,
        count,
        overbilling: Number(reports.overbilling_by_code[code] || 0),
        leakage: Number(reports.revenue_leakage_by_code[code] || 0),
      }))
      .sort((a, b) => b.count - a.count)
      .slice(0, 8);
  }, [reports, viewMode]);

  if (!overview) {
    if (loadError) {
      return (
        <div className="card-surface p-6 text-sm">
          <div className="font-bold text-rose-600 dark:text-rose-400">Failed to load Usage Billing Validation Agent</div>
          <p className="mt-1 text-slate-600 dark:text-slate-300">{loadError}</p>
          <button
            type="button"
            onClick={() => loadBillingData()}
            className="mt-3 rounded-xl bg-violet-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-violet-700"
          >
            Retry Connection
          </button>
        </div>
      );
    }
    return (
      <div className="flex h-64 items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-4 border-violet-600 border-t-transparent" />
      </div>
    );
  }

  const kpis = overview.kpis;

  return (
    <div className="space-y-6">
      {/* Hero Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-2 rounded-full bg-violet-100 px-3 py-1 text-xs font-bold text-violet-800 dark:bg-violet-950/70 dark:text-violet-300">
            <Receipt className="h-3.5 w-3.5" />
            <span>AGENT 5 OF 5 • TICK #{overview.tick_id} • STRICT DECIMAL GOVERNANCE</span>
          </div>
          <h1 className="mt-2 text-2xl font-black text-slate-900 dark:text-white">
            Usage Billing Validation Agent
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-600 dark:text-slate-300">
            {viewMode === 'simple'
              ? 'Checks every GPU bill against actual usage, contracts, prepaid wallets, and outage credits — catches overcharging and forgotten money so Finance can approve fixes safely.'
              : 'Deterministic fixed-point Decimal reconciliation across usage metering, rate cards, reserved/overage rules, Agent 4 incident SLA credits & prepayment ledgers. Human Finance approval enforced.'}
          </p>
        </div>

        <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-2.5 text-xs dark:border-emerald-900 dark:bg-emerald-950/40">
          <div className="flex items-center font-bold text-emerald-800 dark:text-emerald-300">
            <span>GROUND-TRUTH RECONCILIATION ACCURACY</span>
            <InfoTooltip metricKey="billing_accuracy" align="right" />
          </div>
          <div className="mt-0.5 text-xl font-black text-emerald-700 dark:text-emerald-400">
            {kpis.billing_reconciliation_accuracy_pct}%
          </div>
        </div>
      </div>

      {!canApproveFinance && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs font-semibold text-amber-800 dark:border-amber-900 dark:bg-amber-950/50 dark:text-amber-200">
          Read-Only Finance Mode: Signed in as <strong>{user?.role}</strong>. Only users with role{' '}
          <strong>finance</strong> or <strong>admin</strong> can approve or reject billing adjustments.
        </div>
      )}

      {feedbackMsg && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-bold text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{feedbackMsg}</span>
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-bold text-rose-800 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-300">
          {errorMsg}
        </div>
      )}

      {/* 9 Mandatory KPIs */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5 xl:grid-cols-9">
        <div className="card-surface p-3">
          <div className="text-[11px] font-bold text-slate-500">Customers</div>
          <div className="mt-1 text-lg font-black">{kpis.total_customers}</div>
        </div>
        <div className="card-surface p-3">
          <div className="text-[11px] font-bold text-slate-500">Active Contracts</div>
          <div className="mt-1 text-lg font-black">{kpis.active_contracts}</div>
        </div>
        <div className="card-surface p-3">
          <div className="text-[11px] font-bold text-slate-500">Invoices Checked</div>
          <div className="mt-1 text-lg font-black text-indigo-600 dark:text-indigo-400">
            {kpis.invoices_validated.toLocaleString()}
          </div>
        </div>
        <div className="card-surface p-3">
          <div className="text-[11px] font-bold text-slate-500">With Exceptions</div>
          <div className="mt-1 text-lg font-black text-amber-600 dark:text-amber-400">
            {kpis.invoices_with_exceptions}
          </div>
        </div>
        <div className="card-surface p-3">
          <div className="flex items-center text-[11px] font-bold text-slate-500">
            <span>{viewMode === 'simple' ? 'Unbilled Leakage' : 'Revenue Leakage'}</span>
            <InfoTooltip metricKey="revenue_leakage" />
          </div>
          <div className="mt-1 text-lg font-black text-rose-600 dark:text-rose-400">
            ${Number(kpis.potential_revenue_leakage).toLocaleString()}
          </div>
        </div>
        <div className="card-surface p-3">
          <div className="flex items-center text-[11px] font-bold text-slate-500">
            <span>{viewMode === 'simple' ? 'Overcharges' : 'Overbilling'}</span>
            <InfoTooltip metricKey="overbilling" />
          </div>
          <div className="mt-1 text-lg font-black text-amber-600 dark:text-amber-400">
            ${Number(kpis.potential_customer_overbilling).toLocaleString()}
          </div>
        </div>
        <div className="card-surface p-3">
          <div className="text-[11px] font-bold text-slate-500">Prepaid Balances</div>
          <div className="mt-1 text-lg font-black text-emerald-600 dark:text-emerald-400">
            ${Number(kpis.total_prepayment_balances).toLocaleString()}
          </div>
        </div>
        <div className="card-surface p-3">
          <div className="text-[11px] font-bold text-slate-500">Missing SLA Credits</div>
          <div className="mt-1 text-lg font-black">${Number(kpis.missing_sla_credits_amount).toLocaleString()}</div>
        </div>
        <div className="card-surface p-3">
          <div className="text-[11px] font-bold text-slate-500">Accuracy</div>
          <div className="mt-1 text-lg font-black text-emerald-600 dark:text-emerald-400">
            {kpis.billing_reconciliation_accuracy_pct}%
          </div>
        </div>
      </div>

      {/* Filters Bar (7 mandatory dimensions) */}
      <div className="card-surface grid grid-cols-2 gap-2.5 p-3.5 sm:grid-cols-4 lg:grid-cols-7">
        <input
          value={customerFilter}
          onChange={(e) => setCustomerFilter(e.target.value)}
          placeholder="Customer (CUST-0001)"
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        />
        <input
          value={contractFilter}
          onChange={(e) => setContractFilter(e.target.value)}
          placeholder="Contract (CTR-0001)"
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        />
        <input
          value={clusterFilter}
          onChange={(e) => setClusterFilter(e.target.value)}
          placeholder="Cluster (cw-cls-01)"
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        />
        <select
          value={gpuModelFilter}
          onChange={(e) => setGpuModelFilter(e.target.value)}
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="">All GPU Models</option>
          <option value="H100_SXM5_80GB">H100_SXM5_80GB</option>
          <option value="H200_SXM_141GB">H200_SXM_141GB</option>
          <option value="GB200_NVL72">GB200_NVL72</option>
        </select>
        <select
          value={periodFilter}
          onChange={(e) => setPeriodFilter(e.target.value)}
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="">All Billing Periods</option>
          <option value="2026-10-P2">2026-10-P2</option>
          <option value="2026-10-P1">2026-10-P1</option>
          <option value="2026-09">2026-09</option>
          <option value="2026-08">2026-08</option>
        </select>
        <select
          value={exceptionCategoryFilter}
          onChange={(e) => setExceptionCategoryFilter(e.target.value)}
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="">All Exception Categories</option>
          <option value="DUPLICATE_CHARGE">DUPLICATE_CHARGE</option>
          <option value="INCORRECT_GPU_RATE">INCORRECT_GPU_RATE</option>
          <option value="MISSING_USAGE">MISSING_USAGE</option>
          <option value="SLA_CREDIT_MISSING">SLA_CREDIT_MISSING</option>
          <option value="PREPAYMENT_MISMATCH">PREPAYMENT_MISMATCH</option>
          <option value="EXPIRED_CONTRACT">EXPIRED_CONTRACT</option>
          <option value="CURRENCY_MISMATCH">CURRENCY_MISMATCH</option>
          <option value="TAX_MISMATCH">TAX_MISMATCH</option>
        </select>
        <select
          value={invoiceStatusFilter}
          onChange={(e) => setInvoiceStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="">All Invoice Statuses</option>
          <option value="DRAFT_PENDING_VALIDATION">DRAFT_PENDING_VALIDATION</option>
        </select>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2 dark:border-slate-800">
        {[
          { id: 'validation', label: 'Invoice Comparison Workspace', icon: FileSpreadsheet },
          { id: 'exceptions', label: 'Financial Exceptions & Finance Approval', icon: Scale },
          { id: 'customers_usage', label: 'Customers, Contracts & GPU Usage', icon: Building2 },
          { id: 'prepay_sla', label: 'Prepayment & SLA Credit Ledger', icon: CreditCard },
          { id: 'analytics_audit', label: 'Leakage Analytics & Approval Audit', icon: ShieldCheck },
        ].map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setActiveTab(id as typeof activeTab)}
            className={`inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-bold transition ${
              activeTab === id
                ? 'bg-violet-600 text-white shadow-sm'
                : 'bg-white text-slate-600 hover:bg-slate-100 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800'
            }`}
          >
            <Icon className="h-3.5 w-3.5" />
            <span>{label}</span>
          </button>
        ))}
      </div>

      {/* Tab 1: Invoice Validation & Line-Item Comparison Workspace */}
      {activeTab === 'validation' && (
        <div className="grid gap-6 lg:grid-cols-12">
          <div className="card-surface p-5 lg:col-span-4">
            <h2 className="mb-3 text-sm font-extrabold">Draft Invoices ({invoices.length})</h2>
            <div className="space-y-2 max-h-[520px] overflow-y-auto pr-1">
              {invoices.map((inv) => (
                <button
                  key={inv.invoice_id}
                  type="button"
                  onClick={() => setSelectedInvoiceId(inv.invoice_id)}
                  className={`w-full rounded-xl border p-3 text-left transition ${
                    selectedInvoiceId === inv.invoice_id
                      ? 'border-violet-500 bg-violet-50/70 dark:border-violet-600 dark:bg-violet-950/30'
                      : 'border-slate-200 hover:border-slate-300 dark:border-slate-800'
                  }`}
                >
                  <div className="flex items-center justify-between text-xs font-bold">
                    <span className="font-mono">{inv.invoice_id}</span>
                    <span>
                      {inv.invoice_total} {inv.currency}
                    </span>
                  </div>
                  <div className="mt-1 text-[11px] text-slate-500">
                    {inv.customer_id} • {inv.contract_id} • {inv.billing_period_start}..{inv.billing_period_end}
                  </div>
                </button>
              ))}
            </div>
          </div>

          <div className="card-surface p-5 lg:col-span-8">
            {validationDetail ? (
              <div className="space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-base font-black">{validationDetail.invoice.invoice_id}</span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${
                          validationDetail.validation_status === 'VALIDATED'
                            ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                            : validationDetail.validation_status === 'REVIEW_REQUIRED'
                            ? 'bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-300'
                            : 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300'
                        }`}
                      >
                        {validationDetail.validation_status}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-slate-500">
                      {validationDetail.customer.customer_name} ({validationDetail.contract.billing_model}) •{' '}
                      {validationDetail.contract.gpu_model} on {validationDetail.contract.cluster_id}
                    </p>
                  </div>
                  <button
                    type="button"
                    data-testid="validate-invoice-btn"
                    disabled={busyId === validationDetail.invoice.invoice_id}
                    onClick={() => handleValidateInvoice(validationDetail.invoice.invoice_id)}
                    className="rounded-xl bg-violet-600 px-3 py-2 text-xs font-bold text-white hover:bg-violet-700 disabled:opacity-50"
                  >
                    Re-Run Decimal Validation
                  </button>
                </div>

                {/* Draft vs Expected Summary */}
                <div className="grid grid-cols-3 gap-3">
                  <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/70">
                    <div className="text-[11px] font-bold text-slate-500">Draft Invoice Total</div>
                    <div className="mt-1 text-lg font-black">
                      {validationDetail.draft_amount} {validationDetail.invoice.currency}
                    </div>
                  </div>
                  <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/70">
                    <div className="text-[11px] font-bold text-slate-500">Expected Validated Total</div>
                    <div className="mt-1 text-lg font-black text-emerald-600 dark:text-emerald-400">
                      {validationDetail.expected_amount} {validationDetail.customer.billing_currency}
                    </div>
                  </div>
                  <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/70">
                    <div className="text-[11px] font-bold text-slate-500">Discrepancy</div>
                    <div
                      className={`mt-1 text-lg font-black ${
                        Number(validationDetail.discrepancy_amount) === 0
                          ? 'text-emerald-600 dark:text-emerald-400'
                          : 'text-rose-600 dark:text-rose-400'
                      }`}
                    >
                      {validationDetail.discrepancy_amount} ({validationDetail.discrepancy_percentage}%)
                    </div>
                  </div>
                </div>

                {/* Exception Explanation (Simple vs Architect) */}
                {validationDetail.exceptions.length > 0 && (
                  <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3.5 text-xs dark:border-amber-900 dark:bg-amber-950/30">
                    <div className="font-bold text-amber-800 dark:text-amber-300">
                      {validationDetail.exceptions[0].exception_code} • {validationDetail.exceptions[0].financial_impact_class}
                    </div>
                    <p className="mt-1 text-slate-800 dark:text-slate-200">
                      {viewMode === 'simple'
                        ? validationDetail.exceptions[0].simple_explanation
                        : validationDetail.exceptions[0].technical_reason}
                    </p>
                    <p className="mt-1 font-semibold text-indigo-700 dark:text-indigo-300">
                      Recommended Action: {validationDetail.recommended_correction}
                    </p>
                  </div>
                )}

                {/* Side-by-Side Line-Item Comparison Table */}
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-200 text-[11px] uppercase text-slate-500 dark:border-slate-800">
                      <tr>
                        <th className="py-2 pr-3">Charge Line</th>
                        <th className="py-2 pr-3">Draft</th>
                        <th className="py-2 pr-3">Expected</th>
                        <th className="py-2 pr-3">Difference</th>
                        <th className="py-2">Calculation Provenance</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                      {validationDetail.line_comparisons.map((lc) => (
                        <tr key={lc.charge_type}>
                          <td className="py-2 pr-3 font-bold">{lc.charge_type}</td>
                          <td className="py-2 pr-3 font-mono">{lc.draft_amount}</td>
                          <td className="py-2 pr-3 font-mono text-emerald-600 dark:text-emerald-400">
                            {lc.expected_amount}
                          </td>
                          <td
                            className={`py-2 pr-3 font-mono font-bold ${
                              Number(lc.difference) === 0
                                ? 'text-slate-400'
                                : 'text-rose-600 dark:text-rose-400'
                            }`}
                          >
                            {lc.difference}
                          </td>
                          <td className="py-2 text-slate-500">{lc.note}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {viewMode === 'architect' && (
                  <pre className="overflow-x-auto rounded-xl bg-slate-900 p-3 font-mono text-[11px] text-cyan-300">
                    {JSON.stringify(
                      {
                        audit_reference: validationDetail.audit_reference,
                        calculation_breakdown: validationDetail.calculation_breakdown,
                      },
                      null,
                      2
                    )}
                  </pre>
                )}
              </div>
            ) : (
              <div className="text-xs text-slate-500">Select an invoice to inspect side-by-side comparison.</div>
            )}
          </div>
        </div>
      )}

      {/* Tab 2: Financial Exceptions & Finance Approval Workflow */}
      {activeTab === 'exceptions' && (
        <div className="card-surface space-y-4 p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-sm font-extrabold">
              Billing Exceptions Pending Finance Governance ({exceptions.length})
            </h2>
            <input
              value={decisionNote}
              onChange={(e) => setDecisionNote(e.target.value)}
              placeholder="Finance review comment..."
              className="w-full max-w-md rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
            />
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-[11px] uppercase text-slate-500 dark:border-slate-800">
                <tr>
                  <th className="py-2 pr-3">Exception / Invoice</th>
                  <th className="py-2 pr-3">Code & Impact</th>
                  <th className="py-2 pr-3">Draft vs Expected</th>
                  <th className="py-2 pr-3">Explanation</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2">Finance Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {exceptions.map((ex) => (
                  <tr key={ex.exception_id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                    <td className="py-2.5 pr-3 font-mono">
                      <div className="font-bold">{ex.exception_id}</div>
                      <button
                        type="button"
                        onClick={() => {
                          setSelectedInvoiceId(ex.invoice_id);
                          setActiveTab('validation');
                        }}
                        className="text-[11px] text-violet-600 underline dark:text-violet-400"
                      >
                        {ex.invoice_id} ({ex.billing_period})
                      </button>
                    </td>
                    <td className="py-2.5 pr-3">
                      <div className="font-bold">{ex.exception_code}</div>
                      <div className="text-[11px] text-slate-500">{ex.financial_impact_class}</div>
                    </td>
                    <td className="py-2.5 pr-3 font-mono">
                      <div>
                        Draft {ex.draft_amount} vs Exp {ex.expected_amount}
                      </div>
                      <div className="font-bold text-rose-600 dark:text-rose-400">
                        Diff: {ex.discrepancy_amount} {ex.currency}
                      </div>
                    </td>
                    <td className="py-2.5 pr-3 max-w-xs">
                      {viewMode === 'simple' ? ex.simple_explanation : ex.technical_reason}
                    </td>
                    <td className="py-2.5 pr-3">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          ex.approval_status === 'APPROVED'
                            ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                            : ex.approval_status === 'REJECTED'
                            ? 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300'
                            : 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300'
                        }`}
                      >
                        {ex.approval_status}
                      </span>
                    </td>
                    <td className="py-2.5">
                      {canApproveFinance ? (
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            data-testid={`approve-exc-${ex.exception_id}`}
                            disabled={busyId === ex.exception_id || ex.approval_status === 'APPROVED'}
                            onClick={() => handleFinanceDecision(ex, 'approve')}
                            className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2 py-1 text-[11px] font-bold text-white hover:bg-emerald-700 disabled:opacity-40"
                          >
                            <CheckCircle2 className="h-3 w-3" />
                            Approve
                          </button>
                          <button
                            type="button"
                            data-testid={`reject-exc-${ex.exception_id}`}
                            disabled={busyId === ex.exception_id || ex.approval_status === 'REJECTED'}
                            onClick={() => handleFinanceDecision(ex, 'reject')}
                            className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-2 py-1 text-[11px] font-bold text-white hover:bg-rose-700 disabled:opacity-40"
                          >
                            <XCircle className="h-3 w-3" />
                            Reject
                          </button>
                        </div>
                      ) : (
                        <span className="text-[11px] text-slate-400">Finance Role Required</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab 3: Customers, Contracts & GPU Usage Metering */}
      {activeTab === 'customers_usage' && (
        <div className="space-y-6">
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="card-surface p-5">
              <h3 className="mb-3 text-sm font-extrabold">Customers ({customers.length})</h3>
              <div className="space-y-2 max-h-64 overflow-y-auto text-xs">
                {customers.map((c) => (
                  <div key={c.customer_id} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/70">
                    <div>
                      <span className="font-mono font-bold">{c.customer_id}</span> • {c.customer_name}
                    </div>
                    <span className="text-slate-500">
                      {c.customer_segment} • {c.billing_currency}
                    </span>
                  </div>
                ))}
              </div>
            </div>

            <div className="card-surface p-5">
              <h3 className="mb-3 text-sm font-extrabold">Active Contracts ({contracts.length})</h3>
              <div className="space-y-2 max-h-64 overflow-y-auto text-xs">
                {contracts.map((ct) => (
                  <div key={ct.contract_id} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/70">
                    <div>
                      <span className="font-mono font-bold">{ct.contract_id}</span> • {ct.billing_model} ({ct.gpu_model})
                    </div>
                    <span className="font-mono text-[11px]">
                      ${ct.contracted_hourly_rate}/hr • {ct.contract_status}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="card-surface overflow-x-auto p-5">
            <h3 className="mb-3 text-sm font-extrabold">GPU Usage Metering Reconciliation ({usageRows.length})</h3>
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-[11px] uppercase text-slate-500 dark:border-slate-800">
                <tr>
                  <th className="py-2 pr-3">Usage ID</th>
                  <th className="py-2 pr-3">Contract / Job</th>
                  <th className="py-2 pr-3">GPU Location</th>
                  <th className="py-2 pr-3">Alloc / Actual / Billable hrs</th>
                  <th className="py-2">Metering Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {usageRows.map((u) => (
                  <tr key={u.usage_record_id}>
                    <td className="py-2 pr-3 font-mono font-bold">{u.usage_record_id}</td>
                    <td className="py-2 pr-3">
                      {u.contract_id} • {u.active_job_id}
                    </td>
                    <td className="py-2 pr-3 font-mono text-[11px]">
                      {u.cluster_id} / {u.gpu_id}
                    </td>
                    <td className="py-2 pr-3 font-mono">
                      {u.allocated_gpu_hours} / {u.actual_gpu_hours} /{' '}
                      <span className="font-bold">{u.billable_gpu_hours}</span>
                    </td>
                    <td className="py-2">
                      <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-bold dark:bg-slate-800">
                        {u.usage_status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab 4: Prepayment & SLA Credit Reconciliation */}
      {activeTab === 'prepay_sla' && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="card-surface p-5">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-extrabold">Prepayment Ledger Reconciliation</h3>
              <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-bold text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                {prepayments?.reconciliation.anomalies_count ?? 0} math anomalies across{' '}
                {prepayments?.reconciliation.transactions_checked ?? 0} txns
              </span>
            </div>
            <div className="space-y-2 max-h-96 overflow-y-auto text-xs">
              {prepayments?.transactions.map((p) => (
                <div key={p.transaction_id} className="rounded-xl border border-slate-200 p-2.5 dark:border-slate-800">
                  <div className="flex items-center justify-between font-mono font-bold">
                    <span>
                      {p.transaction_id} • {p.transaction_type}
                    </span>
                    <span>
                      {p.transaction_amount} {p.currency}
                    </span>
                  </div>
                  <div className="mt-1 text-[11px] text-slate-500">
                    Open {p.opening_balance} → Close {p.closing_balance} • {p.contract_id}
                    {p.applied_invoice_id ? ` • Invoice ${p.applied_invoice_id}` : ''}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="card-surface p-5">
            <h3 className="mb-3 text-sm font-extrabold">
              Incident-Linked SLA Credit Verification ({slaCredits.length})
            </h3>
            <div className="space-y-2 max-h-96 overflow-y-auto text-xs">
              {slaCredits.map((s) => (
                <div key={s.sla_credit_id} className="rounded-xl border border-slate-200 p-2.5 dark:border-slate-800">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-bold">
                      {s.sla_credit_id} → {s.incident_id}
                    </span>
                    <span
                      className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                        s.credit_status === 'REJECTED_ALERT_ONLY'
                          ? 'bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200'
                          : 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
                      }`}
                    >
                      {s.credit_status}
                    </span>
                  </div>
                  <div className="mt-1 text-[11px] text-slate-500">
                    Downtime {s.service_downtime_minutes}m (SLA {s.sla_threshold}) • Eligible ${s.eligible_credit_amount} •
                    Approved ${s.approved_credit_amount} • {s.linked_invoice_id}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Tab 5: Leakage/Overbilling Analytics & Approval Audit */}
      {activeTab === 'analytics_audit' && (
        <div className="grid gap-6 lg:grid-cols-12">
          <div className="card-surface p-5 lg:col-span-6">
            <h3 className="mb-3 flex items-center gap-2 text-sm font-extrabold">
              <AlertTriangle className="h-4 w-4 text-amber-500" />
              Discrepancy Breakdown (Overbilling vs Revenue Leakage)
            </h3>
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={exceptionChartData}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                  <XAxis dataKey="code" tick={{ fontSize: 9 }} interval={0} angle={-18} textAnchor="end" height={55} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Bar dataKey="overbilling" name="Overbilling ($)" fill="#d97706" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="leakage" name="Revenue Leakage ($)" fill="#e11d48" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="card-surface p-5 lg:col-span-6">
            <h3 className="mb-3 text-sm font-extrabold">
              Finance Approval Audit & Reconciliation Runs ({overview.approval_audit.length})
            </h3>
            <div className="space-y-2 max-h-64 overflow-y-auto text-xs">
              {overview.approval_audit.length === 0 ? (
                <div className="text-slate-500">
                  No Finance approvals recorded yet. Sign in as Finance Controller or Admin and approve/reject an exception.
                </div>
              ) : (
                overview.approval_audit.map((aud) => (
                  <div key={aud.id} className="rounded-xl border border-slate-200 p-2.5 dark:border-slate-800">
                    <div className="flex items-center justify-between font-bold">
                      <span>
                        {aud.exception_id} ({aud.invoice_id})
                      </span>
                      <span className={aud.decision === 'APPROVED' ? 'text-emerald-600' : 'text-rose-600'}>
                        {aud.decision}
                      </span>
                    </div>
                    <div className="text-[11px] text-slate-500">
                      By {aud.user_email} ({aud.user_role}) • &ldquo;{aud.comments}&rdquo;
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
