// Paying with BENEFIT, the Bahraini debit cards: the customer leaves the ePays page for BENEFIT's own.
import { test, expect } from '../support/fixtures';
import {
  APPROVED_DEBIT, BENEFIT_TEST_TIMEOUT, EXPIRED_DEBIT, cancelOnBenefit, continueToBenefit, openBenefit,
  payByDebitCard,
} from '../support/benefit';

test.beforeEach(async ({ shop }) => {
  // Without it the ePays page has no BENEFIT button, and a test would wait for one until its timeout.
  const [provider] = await shop.rpc<number[]>('payment.provider', 'search', [[['code', '=', 'epays'], ['state', '!=', 'disabled']]]);
  const listed = await shop.listedGateways(provider);
  test.skip(!listed.some(gateway => gateway.gatewayTemplate === 'BENEFIT' && /^active$/i.test(gateway.status ?? '')),
    `the ePays merchant has no active BENEFIT gateway, only: ${listed.map(gateway => `${gateway.gatewayTemplate ?? gateway.gatewayClass} (${gateway.status})`).join(', ')}`);
});

test('@debit an approved debit card pays the order', async ({ shop, page, baseURL }) => {
  // BENEFIT confirms an approval by calling the ePays server, and voids it if it gets no answer.
  test.skip(shop.api.api === 'local', 'BENEFIT cannot reach an ePays API on this computer to confirm an approval');
  test.setTimeout(BENEFIT_TEST_TIMEOUT);
  const orderId = await shop.cartOnPaymentStep();
  expect((await shop.clickPay()).to).toBe('epays');

  await openBenefit(page);
  expect(await payByDebitCard(page, baseURL!, APPROVED_DEBIT)).toMatch(/\/shop\/confirmation/);
  const { order, txs } = await shop.orderState(orderId);
  expect(order.state).toBe('sale');
  expect(txs.map(tx => tx.state)).toEqual(['done']);
});

test('@debit S4 a declined debit card, then a retry on the same order', async ({ shop, page, baseURL }) => {
  test.setTimeout(2 * BENEFIT_TEST_TIMEOUT);
  const orderId = await shop.cartOnPaymentStep();
  expect((await shop.clickPay()).to).toBe('epays');

  await openBenefit(page);
  expect(await payByDebitCard(page, baseURL!, EXPIRED_DEBIT)).toMatch(/\/shop\/payment/);
  await expect(page.locator('.alert:has-text("Payment not completed")')).toContainText(/expired/i);
  expect((await shop.orderState(orderId)).txs.map(tx => tx.state)).toEqual(['error']);

  expect((await shop.clickPay()).to, 'the retry reaches the ePays page').toBe('epays');
  // The retry voided the declined link first.
  expect((await shop.orderState(orderId)).txs.map(tx => tx.state)).toEqual(['cancel', 'draft']);
  if (shop.api.api === 'local') {
    test.info().annotations.push({ type: 'not checked', description: 'the retry is not paid: BENEFIT cannot confirm an approval to an ePays API on this computer' });
    return;
  }
  await openBenefit(page);
  expect(await payByDebitCard(page, baseURL!, APPROVED_DEBIT)).toMatch(/\/shop\/confirmation/);
  const { order, txs } = await shop.orderState(orderId);
  expect(order.state).toBe('sale');
  expect(txs.map(tx => tx.state)).toEqual(['cancel', 'done']);
});

test('@debit the separate Benefit option opens BENEFIT alone, and a payment cancelled there is not taken', async ({ shop, page, baseURL }) => {
  test.setTimeout(BENEFIT_TEST_TIMEOUT);
  const [provider] = await shop.rpc<number[]>('payment.provider', 'search', [[['code', '=', 'epays'], ['state', '!=', 'disabled']]]);
  const [method] = await shop.rpc<number[]>('payment.method', 'search', [[['code', '=', 'epays_benefit'], ['active', 'in', [true, false]]]]);
  await shop.rpc('payment.provider', 'action_epays_sync_gateways', [[provider]]);
  const gateways = await shop.rpc<Array<{ gateway_ref: string; payment_method_id: [number, string] | false }>>(
    'payment.epays.gateway', 'search_read', [[['provider_id', '=', provider], ['environment', '=', shop.api.mode]]],
    { fields: ['gateway_ref', 'payment_method_id'] });
  // Compared with ePays's own list: a gateway the sync dropped, as Samsung Pay was, has no row.
  const listed = (await shop.listedGateways(provider)).filter(gateway => !/^(zoho|odoo)$/i.test(gateway.gatewayClass));
  expect(gateways.filter(gateway => gateway.payment_method_id).map(gateway => gateway.gateway_ref).sort(),
    'every gateway ePays lists is linked to a payment method').toEqual(listed.map(gateway => String(gateway.subscriptionId)).sort());
  expect(gateways.map(gateway => gateway.payment_method_id && gateway.payment_method_id[0])).toContain(method);

  await shop.rpc('payment.method', 'write', [[method], { active: true }]);
  try {
    const orderId = await shop.cartOnPaymentStep();
    expect((await shop.clickPay(60_000, 'epays_benefit')).to).toBe('epays');
    await expect(page.locator('#HOSTED_SESSION-btn'), 'no other method to choose').toHaveCount(0);

    await continueToBenefit(page);
    expect(await cancelOnBenefit(page, baseURL!)).toMatch(/\/shop\/payment/);
    const { order, txs } = await shop.orderState(orderId);
    expect(order.state).toBe('draft');
    expect(txs).toHaveLength(1);
    expect(['error', 'cancel']).toContain(txs[0].state);
  } finally {
    await shop.rpc('payment.method', 'write', [[method], { active: false }]);
  }
});
