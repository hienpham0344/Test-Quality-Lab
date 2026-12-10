import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from '@playwright/test';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const defaultBrowsersPath = '/home/hien/.cache/ms-playwright';
const browsersPath = process.env.PLAYWRIGHT_BROWSERS_PATH || defaultBrowsersPath;
const artifactsDir = process.env.E2E_ARTIFACTS_DIR || path.join(__dirname, '.artifacts');

function resolveChromiumExecutable() {
  const explicit = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
  if (explicit && fs.existsSync(explicit)) {
    return explicit;
  }

  const cachedCandidates = [
    path.join(
      browsersPath,
      'chromium_headless_shell-1255',
      'chrome-headless-shell-linux64',
      'chrome-headless-shell',
    ),
    path.join(browsersPath, 'chromium-1255', 'chrome-linux64', 'chrome'),
  ];
  for (const candidate of cachedCandidates) {
    if (fs.existsSync(candidate)) {
      return candidate;
    }
  }

  const systemChrome = '/usr/bin/google-chrome';
  if (fs.existsSync(systemChrome)) {
    return systemChrome;
  }
  return undefined;
}

const executablePath = resolveChromiumExecutable();

export default defineConfig({
  testDir: './browser',
  testMatch: '**/*.spec.mjs',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 45_000,
  expect: {
    timeout: 10_000,
  },
  outputDir: path.join(artifactsDir, 'playwright-results'),
  reporter: [
    ['list'],
    ['html', { open: 'never', outputFolder: path.join(artifactsDir, 'playwright-report') }],
  ],
  use: {
    baseURL: process.env.E2E_FE_URL || 'http://127.0.0.1:5173',
    headless: true,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
    acceptDownloads: true,
    launchOptions: {
      args: ['--no-proxy-server'],
      ...(executablePath ? { executablePath } : {}),
    },
  },
});
