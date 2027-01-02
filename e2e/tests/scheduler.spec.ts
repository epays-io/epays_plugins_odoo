// What the scheduled check does with payments nobody is looking at.
import { test, expect } from '../support/fixtures';
import { AT_BANK, COMPLETED } from '../support/shop';

const MINUTE = 60_000, HOUR = 60 * MINUTE, DAY = 24 * HOUR;
const time = (odooDate: string | false) => new Date(`${odooDate}Z`).getTime();

for (const atBank of [false, true]) {
  test(`S8 an order is cancelled with its link open${atBank ? ', even at the bank' : ''}: the link is voided`, async ({ shop }) => {
    const { orderId, tx } = await shop.startPayment();
    if (atBank) shop.epaysReports(tx.provider_reference, AT_BANK);
    await shop.rpc('sale.order', 'action_cancel', [[orderId]]);
    shop.makeOlder(tx);

    const since = shop.now();
    await shop.runScheduledCheck();
    expect(shop.callsSince(since)).toContain(`DELETE /${tx.provider_reference}`);
    expect((await shop.orderState(orderId)).txs[0]).toMatchObject({ state: 'cancel', epays_at_bank: atBank });
  });
}

test('S8, S32 the link of a cancelled order is voided first, although the scheduled check used up its calls', async ({ shop }) => {
  const open = await shop.startPayment();
  const waiting = open.tx;
  shop.makeOlder(waiting);
  await shop.cancelOpenCarts(); // For another order. Then reopen this one: nobody cancelled it.
  const { orderId, tx } = await shop.startPayment();
  await shop.rpc('sale.order', 'action_draft', [[open.orderId]]);
  await shop.rpc('sale.order', 'action_cancel', [[orderId]]);
  shop.makeOlder(tx);

  const since = shop.now();
  try {
    shop.setCallCount('scheduler', 90);
    await shop.runScheduledCheck();
    const calls = shop.callsSince(since);
    expect(calls).toContain(`DELETE /${tx.provider_reference}`);
    expect(calls, 'the other reads wait for the next minute').not.toContain(`GET /${waiting.provider_reference}`);
    expect((await shop.orderState(orderId)).txs[0].state).toBe('cancel');
  } finally {
    shop.clearCallCounts();
  }
});

test('S24 the void of a cancelled order is refused while its customer pays, then retried', async ({ shop }) => {
  const { orderId, tx } = await shop.startPayment();
  shop.epaysAnswers(tx.provider_reference, { details: AT_BANK, void: { status: 409, code: 'PAYMENT_IN_FLIGHT' } });
  await shop.rpc('sale.order', 'action_cancel', [[orderId]]);
  shop.makeOlder(tx);
  await shop.runScheduledCheck();
  expect((await shop.orderState(orderId)).txs[0].state, 'refused: not cancelled').not.toBe('cancel');

  shop.epaysAnswersTruly(tx.provider_reference);
  const since = shop.now();
  await shop.runScheduledCheck();
  expect(shop.callsSince(since)).toContain(`DELETE /${tx.provider_reference}`);
  expect((await shop.orderState(orderId)).txs[0].state).toBe('cancel');
});

test('S32 the scheduled check stops at its share of the shop\'s calls to ePays, and reads at the next run', async ({ shop }) => {
  const { tx } = await shop.startPayment();
  shop.makeOlder(tx);
  let since = shop.now();
  try {
    shop.setCallCount('scheduler', 90);
    await shop.runScheduledCheck();
    expect(shop.callsSince(since)).not.toContain(`GET /${tx.provider_reference}`);
  } finally {
    shop.clearCallCounts();
  }
  since = shop.now();
  await shop.runScheduledCheck();
  expect(shop.callsSince(since)).toContain(`GET /${tx.provider_reference}`);
});

test('S9 how long a replaced payment is watched, and for longer once it is found at the bank', async ({ shop }) => {
  const { orderId, first } = await shop.replacePayment(); // Its link had 3 minutes left.
  const near = (actual: number, expected: number) => expect(Math.abs(actual - expected)).toBeLessThan(2 * MINUTE);
  near(time(first.epays_watch_until), Date.now() + 2 * HOUR);

  // Replaced with a link of 3 hours: until 30 minutes after its expiry.
  await shop.cancelOpenCarts();
  const long = await shop.startPayment();
  shop.setLinkMinutes(long.tx, 180);
  expect((await shop.payAgainWithMore()).to).toBe('epays');
  const [replaced] = (await shop.orderState(long.orderId)).txs;
  near(time(replaced.epays_watch_until), time(replaced.epays_expires_at) + 30 * MINUTE);

  shop.epaysReports(first.provider_reference, AT_BANK);
  shop.makeOlder(first);
  await shop.runScheduledCheck();
  const [atBank] = (await shop.orderState(orderId)).txs;
  expect(atBank).toMatchObject({ state: 'cancel', epays_at_bank: true });
  near(time(atBank.epays_watch_until), Math.max(time(atBank.epays_expires_at), Date.now()) + 3 * DAY);
});

test('S30 a scheduled read that fails keeps the payment watched, and the others are still read', async ({ shop }) => {
  const { orderId, first } = await shop.replacePayment();
  await shop.cancelOpenCarts(); // For another order. Then reopen this one: nobody cancelled it.
  const other = await shop.startPayment();
  await shop.rpc('sale.order', 'action_draft', [[orderId]]);
  expect(other.orderId).not.toBe(orderId);
  // The failing payment is at the end of its watch.
  shop.sql(`UPDATE payment_transaction SET epays_watch_until = now() AT TIME ZONE 'UTC' + interval '1 minute' WHERE id = ${first.id}`);
  shop.epaysAnswers(first.provider_reference, { readStatus: 503 });
  shop.epaysReports(other.tx.provider_reference, COMPLETED);
  shop.makeOlder(first);
  shop.makeOlder(other.tx);

  await shop.runScheduledCheck();
  let [tx] = (await shop.orderState(orderId)).txs;
  expect(time(tx.epays_read_failed_at)).toBeGreaterThan(Date.now() - 2 * MINUTE);
  expect(time(tx.epays_watch_until), 'watched again').toBeGreaterThan(Date.now() + HOUR);
  expect((await shop.orderState(other.orderId)).order.state, 'the other payment is read').toBe('sale');

  // At most 3 days after the first failure.
  shop.sql(`UPDATE payment_transaction SET epays_watch_until = now() AT TIME ZONE 'UTC' + interval '1 minute',
    epays_read_failed_at = now() AT TIME ZONE 'UTC' - interval '71 hours 30 minutes' WHERE id = ${first.id}`);
  await shop.runScheduledCheck();
  [tx] = (await shop.orderState(orderId)).txs;
  expect(Math.abs(time(tx.epays_watch_until) - (Date.now() + 30 * MINUTE))).toBeLessThan(2 * MINUTE);

  shop.epaysAnswersTruly(first.provider_reference);
  await shop.runScheduledCheck();
  [tx] = (await shop.orderState(orderId)).txs;
  expect(tx.epays_read_failed_at, 'a good read resets it').toBe(false);
});
