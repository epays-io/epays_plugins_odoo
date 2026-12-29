// The customer goes back from the ePays page and clicks Pay again: one payable link per order.
import { test, expect } from '../support/fixtures';
import { AT_BANK, COMPLETED, DECLINED } from '../support/shop';

const paymentPage = (url: string) => url.split('?')[0];

test('S1 back from the ePays page, then Pay again with nothing changed: the same page', async ({ shop, page }) => {
  const orderId = await shop.cartOnPaymentStep();
  expect((await shop.clickPay()).to).toBe('epays');
  const first = paymentPage(page.url());

  await page.goBack();
  await page.waitForURL(/\/shop\/payment/);
  expect((await shop.clickPay()).to).toBe('epays');

  expect(paymentPage(page.url()), 'the same ePays payment').toBe(first);
  const { txs } = await shop.orderState(orderId);
  // The new attempt took the payment over; no second payment was created.
  expect(txs.map(tx => [tx.state, tx.provider_reference])).toEqual([
    ['cancel', txs[0].provider_reference], ['draft', txs[0].provider_reference],
  ]);
});

test('S5 back from the ePays page, change the cart, then Pay again: the old link is voided', async ({ shop, page }) => {
  const orderId = await shop.cartOnPaymentStep();
  expect((await shop.clickPay()).to).toBe('epays');
  const first = paymentPage(page.url());
  const since = new Date().toISOString();

  await page.goBack();
  await page.waitForURL(/\/shop\/payment/);
  await shop.addToCart();
  await shop.openPaymentStep();
  expect((await shop.clickPay()).to).toBe('epays');

  expect(paymentPage(page.url()), 'a new ePays payment').not.toBe(first);
  const { txs } = await shop.orderState(orderId);
  expect(txs.map(tx => tx.state)).toEqual(['cancel', 'draft']);
  expect(txs[0].provider_reference).not.toBe(txs[1].provider_reference);
  expect(shop.logSince(since), 'the old link voided on ePays').toMatch(new RegExp(`DELETE request to \\S+/api/v2/Payments/${txs[0].provider_reference}\\b`));
});

const STILL_CONFIRMING = 'Your previous payment for this order is still being confirmed';
const errorOf = (outcome: { to: string; text?: string }) => outcome.to === 'error' ? outcome.text : `reached ${outcome.to}`;

test('S1 the payment is at the bank: its page is reused if nothing changed, else no new payment', async ({ shop, page }) => {
  const { orderId, tx } = await shop.startPayment();
  const first = paymentPage(page.url());
  shop.epaysReports(tx.provider_reference, AT_BANK);

  expect((await shop.payAgain()).to).toBe('epays');
  expect(paymentPage(page.url()), 'the same ePays payment').toBe(first);

  const since = new Date().toISOString();
  expect(errorOf(await shop.payAgainWithMore())).toContain(STILL_CONFIRMING);
  expect(shop.callsSince(since).filter(call => !call.startsWith('GET')), 'nothing voided or created').toEqual([]);
  expect((await shop.orderState(orderId)).txs.map(t => t.state)).toEqual(['cancel', 'draft']);
});

test('S2 a replaced payment is at the bank: no new payment, and nothing is voided first', async ({ shop }) => {
  const { orderId, first } = await shop.replacePayment();
  shop.epaysReports(first.provider_reference, AT_BANK);

  const since = new Date().toISOString();
  expect(errorOf(await shop.payAgainWithMore())).toContain(STILL_CONFIRMING);
  expect(shop.callsSince(since).filter(call => !call.startsWith('GET'))).toEqual([]);
  expect((await shop.orderState(orderId)).txs.map(t => t.state)).toEqual(['cancel', 'draft']);
});

test('S3 a replaced payment has completed: no new payment, and the scheduled check settles the order', async ({ shop }) => {
  const { orderId, first } = await shop.replacePayment();
  shop.epaysReports(first.provider_reference, COMPLETED);

  const since = new Date().toISOString();
  expect(errorOf(await shop.payAgain())).toContain('This order has already been paid');
  expect(shop.callsSince(since)).not.toContain('POST ');

  shop.makeOlder(first);
  await shop.runScheduledCheck();
  const { order, txs } = await shop.orderState(orderId);
  expect(order.state).toBe('sale');
  expect(txs.map(t => t.state)).toEqual(['done', 'cancel']);
});

test('S5 under 5 minutes left on the link: it is voided and a new payment created', async ({ shop, page }) => {
  const { tx } = await shop.startPayment();
  const first = paymentPage(page.url());
  shop.setLinkMinutes(tx, 4);

  const since = new Date().toISOString();
  expect((await shop.payAgain()).to).toBe('epays');
  expect(paymentPage(page.url())).not.toBe(first);
  const calls = shop.callsSince(since);
  const voided = calls.indexOf(`DELETE /${tx.provider_reference}`);
  expect(voided, 'the old link is voided').toBeGreaterThanOrEqual(0);
  expect(calls.indexOf('POST '), 'before the new payment is created').toBeGreaterThan(voided);
});

for (const [became, details, message] of [
  ['is still open', {}, 'could not be closed yet'],
  ['turned out paid', COMPLETED, 'This order has already been paid'],
] as const) {
  test(`S6 ePays refuses the void and the payment ${became}: read again, no second payment`, async ({ shop }) => {
    const { orderId, tx } = await shop.startPayment();
    shop.epaysAnswers(tx.provider_reference, { void: { status: 409, code: 'PAYMENT_NOT_VOIDABLE', details } });

    const since = new Date().toISOString();
    expect(errorOf(await shop.payAgainWithMore())).toContain(message);
    const read = `GET /${tx.provider_reference}`;
    const calls = shop.callsSince(since);
    expect(calls).not.toContain('POST ');
    expect(calls.filter(call => call.includes(tx.provider_reference))).toEqual([read, `DELETE /${tx.provider_reference}`, read]);
    expect((await shop.orderState(orderId)).txs).toHaveLength(1);
  });
}

test('S24 the void is refused while the customer may be paying: no connection error, then retried', async ({ shop }) => {
  const { orderId, tx } = await shop.startPayment();
  shop.epaysAnswers(tx.provider_reference, { void: { status: 409, code: 'PAYMENT_IN_FLIGHT', details: AT_BANK } });

  const since = new Date().toISOString();
  const refused = errorOf(await shop.payAgainWithMore());
  expect(refused).toContain(STILL_CONFIRMING);
  expect(refused).not.toContain('Could not establish the connection');
  expect(shop.callsSince(since)).not.toContain('POST ');

  shop.epaysAnswersTruly(tx.provider_reference);
  expect((await shop.payAgain()).to, 'once ePays allows the void').toBe('epays');
  expect((await shop.orderState(orderId)).txs.map(t => t.state)).toEqual(['cancel', 'draft']);
});

test('S26 a declined payment is paid again on its link: the customer waits, and it is not replaced', async ({ shop, page }) => {
  const { orderId, tx } = await shop.startPayment();
  // The decline and the new attempt on the same page, before the shop heard of either.
  shop.epaysReports(tx.provider_reference, { ...DECLINED, inFlight: true });
  await page.goto(shop.returnURL(tx.provider_reference));
  await page.waitForTimeout(8_000); // A few polls of the status page.
  expect(page.url(), 'the customer waits').toContain('/payment/status');
  expect((await shop.orderState(orderId)).txs[0].state, 'not declined').not.toBe('error');

  // The bank declines it, then the customer pays once more on the link: a retry in the shop waits.
  shop.epaysReports(tx.provider_reference, DECLINED);
  await page.waitForURL(/\/shop\/payment/, { timeout: 90_000 });
  await expect(page.locator('.o_epays_failure')).toContainText('Insufficient funds');
  shop.epaysReports(tx.provider_reference, { ...DECLINED, inFlight: true });
  const since = new Date().toISOString();
  expect(errorOf(await shop.payAgain())).toContain(STILL_CONFIRMING);
  expect(shop.callsSince(since).filter(call => !call.startsWith('GET'))).toEqual([]);

  // The customer's page used up the reads of this minute: the scheduled check finds the charge (S10).
  shop.epaysReports(tx.provider_reference, COMPLETED);
  shop.makeOlder(tx);
  await shop.runScheduledCheck();
  expect((await shop.orderState(orderId)).order.state, 'its money pays the order').toBe('sale');
});
