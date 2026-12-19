import { test, expect } from '@playwright/test';
import {
  createProject,
  loginViaUi,
  registerVerifyAndLogin,
  uniqueEmail,
} from '../helpers/e2e_client.mjs';

test.describe('Infrastructure Smoke @infra', () => {
  test('shows the LLM Test Quality Lab landing page @infra', async ({ page }) => {
    await page.goto('/');
    await expect(page).toHaveTitle(/LLM Test Quality Lab/);
    await expect(page.getByRole('link', { name: 'LLM Test Quality Lab' })).toBeVisible();
    await expect(
      page.getByRole('heading', { level: 1, name: 'Build trustworthy Python test evaluations.' }),
    ).toBeVisible();
    await expect(page.getByText('Planned · not implemented', { exact: false })).toHaveCount(0);
  });

  test('registers via Mailpit, seeds a project, and signs in through live /login to /workspace @infra', async ({
    page,
  }) => {
    const consoleErrors = [];
    const pageErrors = [];
    page.on('console', (msg) => {
      if (msg.type() === 'error') {
        consoleErrors.push(msg.text());
      }
    });
    page.on('pageerror', (err) => {
      pageErrors.push(err.message);
    });

    const user = await registerVerifyAndLogin({
      email: uniqueEmail('e2e-browser-smoke'),
      displayName: 'E2E Browser Smoke',
    });
    const projectName = `Smoke UI Project ${Date.now()}`;
    await createProject(user.accessToken, {
      name: projectName,
      description: 'Seeded for browser infra smoke test',
    });

    const storedToken = await loginViaUi(page, {
      email: user.email,
      password: user.password,
    });
    expect(storedToken).toBeTruthy();

    await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible();
    await expect(page.getByRole('link', { name: /New project/i })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Recent projects' })).toBeVisible();
    await expect(page.getByRole('link', { name: `Open project ${projectName}` })).toBeVisible();

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
