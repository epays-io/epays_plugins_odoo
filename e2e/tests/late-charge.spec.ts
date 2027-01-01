// Money ePays took when Odoo no longer expected it, or not that amount: recorded when it fits what is
// due now, refused and reported to the merchant otherwise. The real API cannot be made to charge a
// voided payment, so its details are changed by the forwarder (`docker/forward.py`).
import { test, expect } from '../support/fixtures';
import { AT_BANK, COMPLETED, DECLINED, type Shop, type Tx } from '../support/shop';

const CONTACT_US = 'We could not confirm your payment. Please contact us before trying again';

/** ePays's notification, then the scheduled check that finishes what it started. */
async function chargeLate(shop: Shop, tx: Tx, details: Record<string, unknown> = COMPLETED): Promise<void> {
  shop.epaysReports(tx.provider_reference, details);
  await shop.notify(tx.provider_reference);
  await shop.runScheduledCheck();
}

/** The merchant is told by a note on the order, the log and one email. */
async function expectMerchantTold(shop: Shop, orderId: number, tx: Tx, text: string, since: string): Promise<void> {
  expect((await shop.notes(orderId)).filter(note => note.includes(text)), 'one note').toHaveLength(1);
  const alerts = await shop.alerts(tx);
  expect(alerts, 'one email').toHaveLength(1);
  expect(alerts[0]).toContain(text);
  expect(shop.logSince(since), 'the log').toMatch(new RegExp(`WARNING .*${tx.reference}`));
}

test('S11 a voided payment charged late pays the order, and the other payment is voided', async ({ shop }) => {
  const { orderId, first, second } = await shop.replacePayment();
  const since = shop.now();
  await chargeLate(shop, first);

  const { order, txs } = await shop.orderState(orderId);
  expect(order.state).toBe('sale');
  expect(txs.map(tx => tx.state)).toEqual(['done', 'cancel']);
  expect(shop.callsSince(since)).toContain(`DELETE /${second.provider_reference}`);
});

test('S7 an order settled while another payment is at the bank: voided later by the scheduled check', async ({ shop }) => {
  const { orderId, first, second } = await shop.replacePayment();
  shop.epaysReports(second.provider_reference, AT_BANK);
  const since = shop.now();
  await chargeLate(shop, first);
  expect((await shop.orderState(orderId)).order.state).toBe('sale');
  expect(shop.callsSince(since), 'not voided at the bank').not.toContain(`DELETE /${second.provider_reference}`);

  shop.epaysAnswersTruly(second.provider_reference); // The bank took nothing: the link is still open.
  shop.makeOlder(second);
  await shop.runScheduledCheck();
  expect(shop.callsSince(since)).toContain(`DELETE /${second.provider_reference}`);
  expect((await shop.orderState(orderId)).txs.map(tx => tx.state)).toEqual(['done', 'cancel']);
});

test('S10 a notification long after the payment was replaced: a read that fails goes back to the scheduled check', async ({ shop }) => {
  const { orderId, first } = await shop.replacePayment();
  const days = 10 * 24 * 60;
  shop.makeOlder(first, days);
  shop.setLinkMinutes(first, -days);
  shop.sql(`UPDATE payment_transaction SET epays_watch_until = now() AT TIME ZONE 'UTC' - interval '9 days' WHERE id = ${first.id}`);

  shop.epaysAnswers(first.provider_reference, { readStatus: 503 });
  await shop.notify(first.provider_reference);
  const [failed] = (await shop.orderState(orderId)).txs;
  expect(new Date(`${failed.epays_watch_until}Z`).getTime(), 'read again by the scheduled check').toBeGreaterThan(Date.now());

  shop.epaysReports(first.provider_reference, COMPLETED);
  await shop.runScheduledCheck();
  const { order, txs } = await shop.orderState(orderId);
  expect(order.state).toBe('sale');
  expect(txs[0].state).toBe('done');
});

test('S12, S25 a late charge for a smaller cart is held, until the merchant allows a new payment', async ({ shop, page }) => {
  const { orderId, tx: first } = await shop.startPayment();
  expect((await shop.payAgainWithMore()).to).toBe('epays');
  const [, second] = (await shop.orderState(orderId)).txs;
  const since = shop.now();
  await chargeLate(shop, first);

  let { order, txs } = await shop.orderState(orderId);
  expect(order.state, 'nothing recorded').toBe('draft');
  expect(txs[0]).toMatchObject({ state: 'error', epays_charge_refused: true, epays_review_needed: true });
  expect(txs[1].state, 'the other attempt is stopped').toBe('cancel');
  expect(shop.callsSince(since)).toContain(`DELETE /${second.provider_reference}`);
  expect(shop.callsSince(since), 'left in the list ePays keeps for the merchant (S16)')
    .not.toContain(`POST /${first.provider_reference}/acknowledgement`);
  await expectMerchantTold(shop, orderId, first, 'which does not match these documents', since);
  const blocked = await shop.payAgain();
  expect(blocked).toMatchObject({ to: 'error', text: expect.stringContaining(CONTACT_US) });

  await shop.clickOnTransaction(first, 'Allow a New Payment');
  expect((await shop.payAgain()).to, 'released').toBe('epays');
  await chargeLate(shop, first);
  ({ order, txs } = await shop.orderState(orderId));
  expect([order.state, txs[0].state], 'the refused charge is never applied').toEqual(['draft', 'error']);
  expect(txs[0].epays_review_needed).toBe(false);

  // The release answered that refusal only.
  const third = txs[txs.length - 1];
  await chargeLate(shop, third, { ...COMPLETED, amount: '1.000' });
  ({ txs } = await shop.orderState(orderId));
  expect(txs[txs.length - 1]).toMatchObject({ epays_review_needed: true, epays_review_releasable: true });
  expect((await shop.payAgain()).to).toBe('error');

  await page.goto('/web/health');
  await shop.rpc('sale.order', 'action_cancel', [[orderId]]);
  ({ txs } = await shop.orderState(orderId));
  expect(txs[txs.length - 1].epays_review_releasable, 'nothing to release on a cancelled order').toBe(false);
});

test('S13, S16 a second charge on a paid order is refused, reported, and not acknowledged', async ({ shop, page }) => {
  const { orderId, first, second } = await shop.replacePayment();
  shop.epaysReports(second.provider_reference, COMPLETED);
  const since = shop.now();
  await page.goto(shop.returnURL(second.provider_reference));
  await page.waitForURL(/\/shop\/confirmation/, { timeout: 60_000 });
  await chargeLate(shop, first);

  const { order, txs } = await shop.orderState(orderId);
  expect(order.state).toBe('sale');
  expect(txs[0]).toMatchObject({ state: 'error', epays_charge_refused: true, epays_review_needed: false });
  expect(txs[1].state).toBe('done');
  const [paid] = await shop.rpc('sale.order', 'read', [[orderId], ['amount_paid', 'amount_total']]);
  expect(paid.amount_paid, 'paid once').toBeCloseTo(paid.amount_total, 2);
  await expectMerchantTold(shop, orderId, first, 'although these documents were already paid', since);
  await page.goto('/shop/confirmation');
  await expect(page.locator('body'), 'the customer is told').toContainText('This payment was not needed');

  const calls = shop.callsSince(since);
  expect(calls).toContain(`POST /${second.provider_reference}/acknowledgement`);
  expect(calls).not.toContain(`POST /${first.provider_reference}/acknowledgement`);
});

test('S14 a payment that does not match the order: not paid, everyone told, new payments blocked', async ({ shop, page }) => {
  const { orderId, tx } = await shop.startPayment();
  shop.epaysReports(tx.provider_reference, { ...COMPLETED, amount: '1.000' });
  const since = shop.now();
  await page.goto(shop.returnURL(tx.provider_reference));
  await page.waitForURL(/\/shop\/payment/, { timeout: 60_000 });
  await expect(page.locator('.o_epays_failure')).toContainText(CONTACT_US);

  const { order, txs } = await shop.orderState(orderId);
  expect(order.state).toBe('draft');
  expect(txs[0]).toMatchObject({ state: 'error', epays_review_needed: true });
  await expectMerchantTold(shop, orderId, tx, 'which does not match these documents', since);
  expect(await shop.payAgain()).toMatchObject({ to: 'error', text: expect.stringContaining(CONTACT_US) });
  await shop.clickOnTransaction(tx, 'Allow a New Payment');
  expect((await shop.payAgain()).to).toBe('epays');
});

test('S31 a payment made on a test server does not pay the order once the shop is in Production mode', async ({ shop, page }) => {
  const id = (await shop.rpc<number[]>('payment.provider', 'search', [[['code', '=', 'epays'], ['state', '!=', 'disabled']]]))[0];
  const [{ epays_mode }] = await shop.rpc('payment.provider', 'read', [[id], ['epays_mode']]);
  const { orderId, tx } = await shop.startPayment();
  shop.epaysReports(tx.provider_reference, COMPLETED);
  const since = shop.now();
  try {
    // The link was created before the switch: it is still read where it was created.
    await shop.rpc('payment.provider', 'write', [[id], { epays_mode: 'production' }]);
    await shop.notify(tx.provider_reference);
    const { order, txs } = await shop.orderState(orderId);
    expect(order.state, 'nothing recorded').toBe('draft');
    expect(txs[0]).toMatchObject({ state: 'error', epays_charge_refused: true, epays_review_needed: true });
    await expectMerchantTold(shop, orderId, tx, 'which does not match these documents', since);
  } finally {
    await page.goto('/web/health');
    await shop.rpc('payment.provider', 'write', [[id], { epays_mode }]);
  }
});

test('S15 the order total went down after the payment was created: the charge above it is held', async ({ shop }) => {
  const orderId = await shop.cartOnPaymentStep();
  await shop.addToCart();
  await shop.openPaymentStep();
  expect((await shop.clickPay()).to).toBe('epays');
  const [tx] = (await shop.orderState(orderId)).txs;
  const lines = await shop.rpc<number[]>('sale.order.line', 'search', [[['order_id', '=', orderId]]]);
  await shop.rpc('sale.order.line', 'write', [lines, { product_uom_qty: 1 }]);

  await chargeLate(shop, tx);
  const { order, txs } = await shop.orderState(orderId);
  expect(order.state).toBe('draft');
  expect(txs[0]).toMatchObject({ state: 'error', epays_charge_refused: true, epays_review_needed: true });
});

test('S16 a declined payment is acknowledged; a refunded one, or one voided after its approval, is not', async ({ shop }) => {
  for (const [details, state, acknowledged] of [
    [DECLINED, 'error', true],
    [{ ...COMPLETED, status: 'refunded' }, 'error', false],
    [{ ...COMPLETED, status: 'voided' }, 'cancel', false],
  ] as const) {
    await shop.cancelOpenCarts();
    const { orderId, tx } = await shop.startPayment();
    const since = shop.now();
    await chargeLate(shop, tx, details);
    const { order, txs } = await shop.orderState(orderId);
    expect([order.state, txs[0].state], details.status).toEqual(['draft', state]);
    expect(shop.callsSince(since).includes(`POST /${tx.provider_reference}/acknowledgement`), details.status).toBe(acknowledged);
  }
});

test('S27 a payment that completes on a refunded invoice is reported, not recorded', async ({ shop, page }) => {
  const [admin] = await shop.rpc('res.users', 'search_read', [[['login', '=', 'admin']]], { fields: ['partner_id'] });
  const [invoiceId] = await shop.rpc<number[]>('account.move', 'create', [[{
    move_type: 'out_invoice', partner_id: admin.partner_id[0], invoice_date: new Date().toISOString().slice(0, 10),
    invoice_line_ids: [[0, 0, { name: 'E2E service', quantity: 1, price_unit: 20, tax_ids: [[6, 0, []]] }]],
  }]]);
  await shop.rpc('account.move', 'action_post', [[invoiceId]]);
  const context = { active_model: 'account.move', active_id: invoiceId, active_ids: [invoiceId] };
  const [wizardId] = await shop.rpc<number[]>('payment.link.wizard', 'create', [[{}]], { context });
  const [{ link }] = await shop.rpc('payment.link.wizard', 'read', [[wizardId], ['link']]);
  await page.goto(link);
  expect((await shop.clickPay()).to).toBe('epays');
  const [tx] = await shop.rpc<Tx[]>('payment.transaction', 'search_read', [[['invoice_ids', 'in', [invoiceId]]]],
    { fields: ['reference', 'provider_reference'] });

  const [journal] = await shop.rpc('account.move', 'read', [[invoiceId], ['journal_id']]);
  const [reversalId] = await shop.rpc<number[]>('account.move.reversal', 'create',
    [[{ move_ids: [[6, 0, [invoiceId]]], journal_id: journal.journal_id[0] }]], { context });
  const action = await shop.rpc('account.move.reversal', 'refund_moves', [[reversalId]]);
  await shop.rpc('account.move', 'action_post', [[action.res_id]]);
  const [refunded] = await shop.rpc('account.move', 'read', [[invoiceId], ['payment_state']]);
  expect(refunded.payment_state).toBe('reversed');

  await chargeLate(shop, tx);
  const [after] = await shop.rpc('payment.transaction', 'read', [[tx.id], ['state', 'epays_charge_refused', 'payment_id']]);
  expect(after).toMatchObject({ state: 'error', epays_charge_refused: true, payment_id: false });
  expect(await shop.alerts(tx)).toHaveLength(1);
});

test('S29 a completed payment another module refuses is read again, and reported once', async ({ shop }) => {
  const { orderId, tx } = await shop.startPayment();
  const [modelId] = await shop.rpc<number[]>('ir.model', 'search', [[['model', '=', 'payment.transaction']]]);
  const [ruleId] = await shop.rpc<number[]>('base.automation', 'create', [[{
    name: 'E2E S29', model_id: modelId, trigger: 'on_create_or_write',
    filter_domain: `[('id', '=', ${tx.id}), ('state', '=', 'done')]`,
    action_server_ids: [[0, 0, {
      name: 'E2E S29', model_id: modelId, state: 'code', usage: 'base_automation',
      code: "raise UserError('refused by another module')",
    }]],
  }]]);
  const since = shop.now();
  try {
    shop.makeOlder(tx);
    await chargeLate(shop, tx);
    await shop.runScheduledCheck();
    const { order, txs } = await shop.orderState(orderId);
    expect(order.state).toBe('draft');
    expect(txs[0].state).not.toBe('done');
    expect(txs[0].epays_unapplied_reported).toBe(true);
    await expectMerchantTold(shop, orderId, tx, 'Odoo could not record it', since);
  } finally {
    await shop.rpc('base.automation', 'unlink', [[ruleId]]);
  }
  await shop.runScheduledCheck();
  const { order, txs } = await shop.orderState(orderId);
  expect([order.state, txs[0].state], 'recorded once nothing refuses it').toEqual(['sale', 'done']);
});
