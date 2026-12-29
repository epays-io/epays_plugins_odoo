import { defineConfig, devices } from '@playwright/test';
import { readApi } from './support/shop';

/**
 * End-to-end tests of the addon in an Odoo 18 shop, against the local ePays API and MPGS's test
 * environment. Start the shops first: `python e2e/scripts/shops.py up`. See README.md.
 *
 * One test at a time on each shop (`shops.py up --shops 3` starts three): a test's scheduled check
 * reads the payments of the whole shop.
 */
export default defineConfig({
  testDir: './tests',
  fullyParallel: true,
  workers: readApi().shops,
  retries: 0,
  timeout: 300_000,
  expect: { timeout: 20_000 },
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    ...devices['Desktop Chrome'],
    // The system Chrome: Playwright's own Chromium build is not required.
    channel: 'chrome',
    // The local ePays API's development certificate.
    ignoreHTTPSErrors: true,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    // The shops' addresses are in `support/shop.ts`: 127.0.0.1, not localhost, as the local ePays API
    // sends HSTS for localhost, after which the browser would only open the shop over HTTPS.
    { name: 'current', grepInvert: /@v18\.0\.1\.0\.3/ },
    { name: 'v18.0.1.0.3', grep: /@v18\.0\.1\.0\.3/ },
  ],
});
