import { execFileSync } from 'node:child_process';

import { expect, test as base, type AppPage } from '@grafana/plugin-e2e';

import { ATTACK, EXPECTED, LONG_ANSWER, seedConversation, seedQuietRun, type Seeded } from './seed';

const pluginId = 'issamyahiaoui-beacon-app';

const test = base.extend<{ open: (path: string) => Promise<AppPage> }, { seeded: Seeded }>({
  seeded: [async ({}, use) => use(await seedConversation()), { scope: 'worker' }],
  open: async ({ gotoAppPage }, use) => use((path) => gotoAppPage({ path, pluginId })),
});

test('lists a conversation with its totals and opens it', async ({ open, page, seeded }) => {
  // The collector and Tempo need some seconds to make a new trace searchable.
  await expect(async () => {
    await open('/conversations?agent=policy_agent&errors=true&from=now-15m&to=now');
    await expect(page.getByRole('cell', { name: 'support_agent, policy_agent' }).first()).toBeVisible();
  }).toPass({ timeout: 60_000 });

  // Other workers send the same conversation, so find this one by its link.
  const row = page.getByRole('row').filter({ has: page.locator(`a[href*="${seeded.conversation}"]`) });
  await expect(async () => {
    await page.getByRole('button', { name: 'Refresh' }).click();
    await expect(row).toBeVisible({ timeout: 3000 });
    await expect(row.getByRole('cell')).toHaveText(
      [
        /^\d{4}-/,
        'support_agent, policy_agent',
        EXPECTED.runs,
        EXPECTED.duration,
        EXPECTED.tokens,
        EXPECTED.cost,
        EXPECTED.errors,
        'None',
      ],
      { timeout: 1000 }
    );
  }).toPass({ timeout: 60_000 });

  await row.getByRole('link').click();
  await expect(page.getByRole('heading', { name: 'Conversation', level: 1 })).toBeVisible();
  await expect(page.getByText(seeded.conversation)).toBeVisible();
});

test('reads a conversation in order, with text shown as text', async ({ open, page, seeded }) => {
  await expect(async () => {
    await open(`/conversation?id=${seeded.conversation}&from=now-15m&to=now`);
    await expect(page.getByText('Yes, within 30 days.')).toBeVisible({ timeout: 4000 });
    await expect(page.getByRole('region', { name: /^Run/ })).toHaveCount(2);
  }).toPass({ timeout: 60_000 });

  const [first, second] = [page.getByRole('region', { name: 'Run 1' }), page.getByRole('region', { name: 'Run 2' })];
  await expect(first.getByText('Where is order A-1042?')).toHaveCount(1);
  await expect(first.getByText('"status": "delivered"')).toHaveCount(1);
  await expect(first.getByText('Order A-1042 was delivered.')).toBeVisible();

  await expect(second.getByText(ATTACK)).toBeVisible();
  expect(await page.evaluate(() => '__beaconXss' in window)).toBe(false);

  await expect(second.getByText('Not recorded: image/png, 48213 bytes')).toBeVisible();
  // The sub-agent's steps are inside the step of the agent that called it.
  const policy = second.getByRole('listitem').filter({ hasText: 'policy_agent' }).last();
  await expect(policy.getByText('Yes, within 30 days.')).toBeVisible();

  await expect(second.getByText(/Goodbye\.$/)).toBeHidden();
  await second.getByRole('button', { name: `Show all ${LONG_ANSWER.length.toLocaleString('en-US')}` }).click();
  await expect(second.getByText(/Goodbye\.$/)).toBeVisible();

  const scores = second.getByRole('region', { name: 'Scores' });
  await expect(scores).toContainText('answers_question: 0 (fail)');
  await expect(scores).toContainText('The refund failed and the answer does not say so. Judged by test-judge.');
  await expect(second.getByText('support/refund')).toBeVisible();

  await expect(second.getByRole('link', { name: 'Trace of run 2' })).toHaveAttribute('href', /^\/explore\?/);
  await second.getByRole('link', { name: 'Dashboard of run 2' }).click();
  await expect(page).toHaveURL(new RegExp(`/d/beacon-run.*var-trace_id=${seeded.secondTrace}`));
});

test('goes from a failed tool call to the step that failed', async ({ open, page, seeded }) => {
  const failure = page.locator(`a[href*="${seeded.failedSpan}"]`);
  await expect(async () => {
    await open('/tools?from=now-15m&to=now');
    await expect(page.getByRole('region', { name: 'Tools' }).getByText('refund_order')).toBeVisible({ timeout: 4000 });
    await expect(failure).toBeVisible({ timeout: 1000 });
  }).toPass({ timeout: 60_000 });
  await expect(page.getByRole('row').filter({ has: failure })).toContainText(
    'Failed: TimeoutError (payment service did not answer)'
  );

  await failure.click();
  const step = page.locator('[aria-current="true"]');
  await expect(step).toContainText('refund_order');
  await expect(step).toContainText('Failed: TimeoutError');
  await expect(step).toBeInViewport();
});

test('counts runs and cost per agent version', async ({ open, page }) => {
  await expect(async () => {
    await open('/agents?from=now-15m&to=now');
    const row = page.getByRole('row').filter({ hasText: 'support_agent' });
    await expect(row.getByRole('cell', { name: '2.1.0' })).toBeVisible({ timeout: 4000 });
  }).toPass({ timeout: 60_000 });
});

test('finds a looping run, says why, and gives the command that makes it a test', async ({ open, page, seeded }) => {
  const row = page.getByRole('row').filter({ has: page.locator(`a[href*="${seeded.loopTrace}"]`) });
  await expect(async () => {
    await open('/conversations?agent=loop_agent&finding=repeated_tool_call&from=now-15m&to=now');
    await expect(row).toContainText('Repeated tool call', { timeout: 4000 });
  }).toPass({ timeout: 60_000 });

  await row.getByRole('link').click();
  await expect(page.getByText('check_status called 3 times with the same arguments')).toBeVisible();
  await expect(page.getByText(`beacon export-test ${seeded.loopTrace}`)).toBeVisible();
  await page.getByRole('link', { name: 'Go to the step' }).click();
  await expect(page.locator('[aria-current="true"]')).toContainText('check_status');
});

test('shows messages that went through the collector and beacon serve', async ({ open, page }) => {
  // Recorded runs of real SDKs, sent by the sample data service.
  await expect(async () => {
    await open('/conversations?source=pydantic-ai&from=now-1h&to=now');
    await page.getByRole('region', { name: 'Conversations' }).getByRole('link').first().click({ timeout: 4000 });
    await expect(page.getByText('System prompt').first()).toBeVisible({ timeout: 4000 });
  }).toPass({ timeout: 60_000 });
  await expect(page.getByText('Arguments').first()).toBeVisible();
  await expect(page.getByText('Result', { exact: true }).first()).toBeVisible();
});

test('opens a conversation that the agento11y SDK uploaded', async ({ open, page }) => {
  test.skip(!process.env.BEACON_AGENTO11Y_TOKEN, 'needs BEACON_AGENTO11Y_TOKEN, as the stack was started');
  const upload = execFileSync('../.venv/bin/python', ['../examples/agento11y-upload/upload.py'], { encoding: 'utf8' });
  const conversation = upload.trim();
  await expect(async () => {
    await open(`/conversation?id=${conversation}&from=now-15m&to=now`);
    await expect(page.getByText('It is sunny in Lisbon.')).toBeVisible({ timeout: 4000 });
  }).toPass({ timeout: 60_000 });
  await expect(page.getByRole('region', { name: /^Run/ })).toHaveCount(1);
  await expect(page.getByText('What is the weather in Lisbon?')).toHaveCount(1);
  await expect(page.getByText('Sunny in Lisbon', { exact: true })).toBeVisible();
});

test('explains how to record messages when there are none', async ({ open, page }) => {
  const trace = await seedQuietRun();
  await expect(async () => {
    await open(`/conversation?trace=${trace}`);
    await expect(page.getByText('Model call').first()).toBeVisible({ timeout: 4000 });
  }).toPass({ timeout: 60_000 });
  await expect(page.getByText('No messages were recorded')).toBeVisible();
  await expect(page.getByText('BEACON_CAPTURE_CONTENT=true')).toBeVisible();
});

test('saves the data sources', async ({ gotoAppConfigPage, page }) => {
  const config = await gotoAppConfigPage({ pluginId });
  // Grafana asks its plugin catalogue about every plugin before it shows this tab, which can take seconds.
  await expect(page.getByRole('button', { name: 'Save settings' })).toBeVisible({ timeout: 20_000 });
  for (const name of ['Tempo', 'Loki', 'Prometheus']) {
    const picker = page.getByRole('group', { name }).getByRole('combobox');
    await expect(picker).toHaveAttribute('placeholder', name);
  }
  const response = config.waitForSettingsResponse();
  await page.getByRole('button', { name: 'Save settings' }).click();
  await expect(response).toBeOK();
});

test('reads from the data source in the settings, and says so when that fails', async ({ open, page }) => {
  await page.route(`**/api/plugins/${pluginId}/settings`, async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), jsonData: { tempo: 'other-tempo' } } });
  });
  const request = page.waitForRequest('**/api/datasources/proxy/uid/other-tempo/**');
  await open('/conversations');
  await request;
  await expect(page.getByText('The data could not be loaded')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible();
});
