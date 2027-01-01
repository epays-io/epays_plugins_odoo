// The public routes: the return from ePays, and the page where the customer waits.
import { test, expect } from '../support/fixtures';
import { AT_BANK, COMPLETED } from '../support/shop';

test('S17 the return route reads ePays at most 5 times a minute, and never for a malformed id', async ({ shop, baseURL }) => {
  const { tx } = await shop.startPayment();
  const since = shop.now();
  for (let i = 0; i < 8; i++) expect((await shop.notify(tx.provider_reference)).status).toBe(303);
  const reads = () => shop.callsSince(since).filter(call => call === `GET /${tx.provider_reference}`).length;
  expect(reads()).toBe(5);

  // The merchant's button is not limited.
  await shop.clickOnTransaction(tx, 'Check ePays Status');
  expect(reads()).toBe(6);

  const before = shop.now();
  const route = `/payment/epays/return/${shop.api.mode}`;
  for (const url of [
    `${route}?paymentId=1%2F..%2F2`, `${route}?paymentId=${'9'.repeat(65)}`,
    route, `/payment/epays/return/elsewhere?paymentId=${tx.provider_reference}`,
    `/payment/epays/return?paymentId=${tx.provider_reference}`,
  ]) expect((await fetch(baseURL + url, { redirect: 'manual' })).headers.get('location'), url).toContain('/payment/status');
  const calls = shop.callsSince(before);
  expect(calls.filter(call => call.includes(tx.provider_reference) || /\.\.|%2F|9{65}/.test(call))).toEqual([]);
});

test('S32 customers stop at their share of the shop\'s calls to ePays; the merchant still reads', async ({ shop }) => {
  const { tx } = await shop.startPayment();
  const ours = (calls: string[]) => calls.filter(call => call.startsWith('POST ') || call.includes(tx.provider_reference));
  const since = shop.now();
  try {
    shop.setCallCount('customer', 150);
    // A read on the return route goes back to the scheduled check.
    expect((await shop.notify(tx.provider_reference)).status).toBe(303);
    const outcome = await shop.payAgain();
    expect(outcome.to === 'error' ? outcome.text : 'sent to ePays')
      .toContain('Too many payments are being made right now. Please try again in a minute.');
    expect(ours(shop.callsSince(since)), 'refused before any call').toEqual([]);

    await shop.clickOnTransaction(tx, 'Check ePays Status');
    expect(ours(shop.callsSince(since))).toEqual([`GET /${tx.provider_reference}`]);
  } finally {
    shop.clearCallCounts();
  }
  // The next minute: the customer's return is read again.
  const after = shop.now();
  expect((await shop.notify(tx.provider_reference)).status).toBe(303);
  expect(shop.callsSince(after)).toContain(`GET /${tx.provider_reference}`);
});

test('S18 the waiting page reads ePays, and moves on once the payment completes', async ({ shop, page }) => {
  const { orderId, tx } = await shop.startPayment();
  const since = shop.now();
  await page.goto(shop.returnURL(tx.provider_reference));
  await expect(page).toHaveURL(/\/payment\/status/);
  // The return read it once; the page's polls read it again.
  await expect.poll(() => shop.callsSince(since).filter(call => call.startsWith('GET')).length).toBeGreaterThan(1);
  shop.epaysReports(tx.provider_reference, COMPLETED);

  await page.waitForURL(/\/shop\/confirmation/, { timeout: 120_000 });
  expect((await shop.orderState(orderId)).order.state).toBe('sale');
});

test('S18 a customer whose stopped payment is at the bank keeps waiting', async ({ shop, page }) => {
  const { orderId, tx } = await shop.startPayment();
  shop.epaysReports(tx.provider_reference, AT_BANK);
  await shop.rpc('sale.order', 'action_cancel', [[orderId]]);
  shop.makeOlder(tx);
  await shop.runScheduledCheck();
  expect((await shop.orderState(orderId)).txs[0]).toMatchObject({ state: 'cancel', epays_at_bank: true });

  await page.goto('/payment/status');
  await expect(page.locator('body')).toContainText('Your bank is still confirming this payment');
  await expect(page.locator('body')).not.toContainText('Your payment was cancelled');
  await page.waitForTimeout(10_000); // A few polls.
  expect(page.url()).toContain('/payment/status');
});
