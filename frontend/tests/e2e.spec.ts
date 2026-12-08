import { expect, test } from '@playwright/test';

test.describe('CoreWeave Autonomous GPU DC AI Ops E2E', () => {
  test('Full journey: Route protection, Sign Up, Sign In, Live Autonomous Ticks, Modes, All Pages, Download', async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const apiFailures: string[] = [];

    page.on('console', (msg) => {
      if (msg.type() === 'error') {
        consoleErrors.push(msg.text());
      }
    });
    page.on('pageerror', (err) => {
      consoleErrors.push(String(err));
    });
    page.on('response', (res) => {
      if (res.url().includes('/api/') && res.status() >= 400) {
        apiFailures.push(`${res.status()} ${res.url()}`);
      }
    });

    // 1. Route Protection: unauthenticated /dashboard -> /signin
    await page.goto('/dashboard');
    await expect(page).toHaveURL(/\/signin/);

    // 2. Sign Up flow
    await page.getByRole('link', { name: 'Create an account' }).click();
    await expect(page).toHaveURL(/\/signup/);

    const uniqueEmail = `e2e_${Date.now()}@coreweave-test.io`;
    await page.getByPlaceholder('Jordan Patel').fill('E2E Operator');
    await page.getByPlaceholder('jordan@coreweave-ai.ops').fill(uniqueEmail);
    await page.getByPlaceholder('Create a strong password').fill('E2EOperator!2026');
    await page.getByRole('button', { name: 'Create Account' }).click();

    await expect(page).toHaveURL(/\/dashboard/);

    // Dismiss 3-step welcome tour if open
    const closeTourBtn = page.getByRole('button', { name: 'Close welcome tour' });
    if (await closeTourBtn.isVisible({ timeout: 3000 }).catch(() => false)) {
      await closeTourBtn.click();
    }
    await expect(page.getByText('Supercomputer Health Score')).toBeVisible();

    // Sign out, then Sign In via 1-Click Demo Account
    await page.getByRole('button', { name: 'Sign Out' }).click();
    await expect(page).toHaveURL(/\/signin/);

    await page.getByTestId('demo-login-btn').click();
    await expect(page).toHaveURL(/\/dashboard/);
    if (await closeTourBtn.isVisible({ timeout: 1500 }).catch(() => false)) {
      await closeTourBtn.click();
    }

    // 3. Verify LIVE • AUTONOMOUS pill & live autonomous tick advancement
    const statusPill = page.getByTestId('autonomous-status-pill');
    await expect(statusPill).toContainText('LIVE • AUTONOMOUS');
    await expect(statusPill).toContainText(/Tick #\d+/);
    const initialPillText = await statusPill.innerText();
    const initialTickMatch = initialPillText.match(/Tick #(\d+)/);
    expect(initialTickMatch).not.toBeNull();
    const initialTick = Number(initialTickMatch![1]);

    // Wait up to 10s for the autonomous background engine to push a newer tick via WS
    await expect
      .poll(
        async () => {
          const text = await statusPill.innerText();
          const m = text.match(/Tick #(\d+)/);
          return m ? Number(m[1]) : -1;
        },
        { timeout: 12000, intervals: [500] }
      )
      .toBeGreaterThan(initialTick);

    // 4. Verify Simple Mode vs Architect Mode Toggle
    const modeBtn = page.getByTestId('view-mode-toggle');
    await expect(modeBtn).toContainText('Simple Mode (Plain English)');
    await expect(page.getByText('What the AI Agents Just Did')).toBeVisible();

    await modeBtn.click();
    await expect(modeBtn).toContainText('Architect Mode (Raw Telemetry)');
    await expect(page.getByText('Autonomous Supervisor Decision Stream')).toBeVisible();

    await modeBtn.click();
    await expect(modeBtn).toContainText('Simple Mode (Plain English)');

    // 5. Navigate across all protected pages
    await page.getByRole('link', { name: 'Health Watchdog' }).click();
    await expect(page).toHaveURL(/\/agents\/node-failure/);
    await expect(page.getByText('Per-GPU Health Profiles')).toBeVisible();

    await page.getByRole('link', { name: 'Cooling & Power' }).click();
    await expect(page).toHaveURL(/\/agents\/power-thermal/);
    await expect(page.getByText('Read-Only Safety Mode')).toBeVisible();

    await page.getByRole('link', { name: 'Cluster Launchpad' }).click();
    await expect(page).toHaveURL(/\/agents\/test-orchestration/);
    await expect(page.getByRole('heading', { name: /Persistent Quarantine/i })).toBeVisible();

    await page.getByRole('link', { name: 'Alert Triage Agent' }).click();
    await expect(page).toHaveURL(/\/agents\/alert-triage/);
    await expect(page.getByRole('heading', { name: 'Alert Triage Agent' })).toBeVisible();
    await page.getByRole('button', { name: /Repair Tickets/i }).click();
    const firstAckBtn = page.locator('[data-testid^="ack-ticket-"]').first();
    if (await firstAckBtn.isVisible({ timeout: 2000 }).catch(() => false)) {
      await firstAckBtn.click();
      await expect(page.getByText(/acknowledged cleanly/i)).toBeVisible();
    }

    await page.getByRole('link', { name: 'Usage Billing Validation' }).click();
    await expect(page).toHaveURL(/\/agents\/usage-billing/);
    await expect(page.getByRole('heading', { name: 'Usage Billing Validation Agent' })).toBeVisible();
    await page.getByTestId('validate-invoice-btn').click();
    await expect(page.getByText(/Validated INV-/i)).toBeVisible();

    await page.getByRole('link', { name: 'Data Center Guide' }).click();
    await expect(page).toHaveURL(/\/glossary/);
    await expect(page.getByRole('heading', { name: /Interactive Data Center Guide/i })).toBeVisible();

    await page.getByRole('link', { name: 'Reports & Audit' }).click();
    await expect(page).toHaveURL(/\/reports/);
    await expect(
      page.getByRole('heading', { name: 'LightGBM+XGBoost Ensemble (72h Horizon)' })
    ).toBeVisible();

    // 6. Verify Report Download
    const downloadPromise = page.waitForEvent('download');
    await page.getByTestId('export-json-btn').click();
    const download = await downloadPromise;
    expect(download.suggestedFilename()).toBe('coreweave-ai-ops-report.json');

    // 7. Finance Controller Login & Billing Exception Approval E2E
    await page.getByRole('button', { name: 'Sign Out' }).click();
    await expect(page).toHaveURL(/\/signin/);
    await page.getByTestId('demo-finance-login-btn').click();
    await expect(page).toHaveURL(/\/agents\/usage-billing/);
    await page.getByRole('button', { name: /Financial Exceptions/i }).click();
    const firstApproveBtn = page.locator('[data-testid^="approve-exc-"]:not([disabled])').first();
    await expect(firstApproveBtn).toBeVisible({ timeout: 5000 });
    await firstApproveBtn.click();
    await expect(page.getByText(/Finance decision recorded/i)).toBeVisible();

    expect(apiFailures).toEqual([]);
    expect(consoleErrors).toEqual([]);
  });
});
