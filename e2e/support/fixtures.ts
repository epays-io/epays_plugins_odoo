// The `shop` fixture: a shop that is up, the admin logged in, no open cart, no payment left to check,
// no answer held or changed.
import { test as base } from '@playwright/test';
import { Shop, shopOf } from './shop';

export const test = base.extend<{ shop: Shop }>({
  baseURL: async ({}, use, testInfo) => { await use(shopOf(testInfo).baseURL); },
  shop: async ({ page, baseURL }, use, testInfo) => {
    const shop = new Shop(page, baseURL!, testInfo);
    base.skip(!(await shop.isUp()), `no shop at ${baseURL}: run \`python e2e/scripts/shops.py up\` (README.md)`);
    shop.releaseAnswers();
    shop.resetAnswers();
    await shop.login();
    await shop.cancelOpenCarts();
    shop.retireEarlierPayments();
    await use(shop);
    shop.releaseAnswers();
    shop.resetAnswers();
  },
});

export { expect } from '@playwright/test';
