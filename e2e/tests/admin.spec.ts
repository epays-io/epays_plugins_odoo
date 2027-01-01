// What is sent to ePays, and what the merchant sees and does in the backend.
import * as http from 'node:http';
import { test, expect } from '../support/fixtures';
import { COMPLETED, type Shop } from '../support/shop';

const providerId = async (shop: Shop) =>
  (await shop.rpc<number[]>('payment.provider', 'search', [[['code', '=', 'epays'], ['state', '!=', 'disabled']]]))[0];
const warnings = async (shop: Shop, id: number) =>
  (await shop.rpc('payment.provider', 'read', [[id], ['epays_warnings']]))[0].epays_warnings || '';

test('S19 the merchant checks an order: its replaced payments are read too, at any age', async ({ shop }) => {
  const { orderId, first, second } = await shop.replacePayment();
  // The customer is gone. ePays's page can send a browser back with the replaced payment's id, and
  // the return route would then read it before the merchant does.
  await shop.page.goto('about:blank');
  const days = 30 * 24 * 60;
  shop.makeOlder(first, days);
  shop.setLinkMinutes(first, -days);
  shop.sql(`UPDATE payment_transaction SET epays_watch_until = NULL WHERE id = ${first.id}`);
  shop.epaysReports(first.provider_reference, COMPLETED);

  await shop.clickOnTransaction(second, 'Check ePays Status');
  const { order, txs } = await shop.orderState(orderId);
  expect([order.state, txs[0].state]).toEqual(['sale', 'done']);
});

test('S20 the payment request describes the order, and its lines add up to the charge', async ({ shop }) => {
  shop.recordRequests();
  await shop.cartOnPaymentStep();
  await shop.addToCart(2);
  await shop.openPaymentStep();
  expect((await shop.clickPay()).to).toBe('epays');
  const orders = await shop.rpc('sale.order', 'search_read', [[['state', '=', 'draft'], ['website_id', '!=', false]]],
    { fields: ['name'], order: 'id desc', limit: 1 });

  const { body } = shop.sentRequests().find(request => request.method === 'POST' && request.path === '/api/v2/Payments')!;
  expect(body).toMatchObject({
    currency: 'BHD', lang: 'en', testMode: true, description: `Order ${orders[0].name}`,
    customFields: { udf2: orders[0].name, udf3: '' },
  });
  expect(Object.keys(body.customFields), 'the others reconfigure the gateway').toEqual(['udf2', 'udf3']);
  expect(body.amount).toMatch(/^\d+\.\d{3}$/);
  const fils = (amount: string) => Math.round(Number(amount) * 1000);
  const lines: Array<{ unitPrice: string; quantity: number }> = body.order.lineItems;
  expect(lines.reduce((sum, line) => sum + fils(line.unitPrice) * line.quantity, fils(body.order.shippingAmount ?? '0')))
    .toBe(fils(body.amount));
});

test('S21 the master key: encrypted, never sent to the browser, refused over plain HTTP, never replaced', async ({ shop, page, baseURL }) => {
  const id = await providerId(shop);
  const stored = shop.sql(`SELECT epays_master_key FROM payment_provider WHERE id = ${id}`);
  expect(stored.startsWith('epays1:'), 'encrypted').toBe(true);
  const [read] = await shop.rpc('payment.provider', 'read', [[id], ['epays_master_key', 'epays_mode']]);
  expect(read.epays_master_key).toBe('********');

  // Over HTTP on a public host name. Localhost mode is exempt, as its API is on this server.
  const session = (await page.context().cookies()).find(cookie => cookie.name === 'session_id')!.value;
  const save = () => new Promise<string>((resolve, reject) => {
    const request = http.request(`${baseURL}/web/dataset/call_kw/payment.provider/write`, {
      method: 'POST', headers: { Host: 'shop.example.com', Cookie: `session_id=${session}`, 'Content-Type': 'application/json' },
    }, response => {
      let text = '';
      response.on('data', chunk => { text += chunk; }).on('end', () => resolve(text));
    });
    request.on('error', reject).end(JSON.stringify({ jsonrpc: '2.0', method: 'call', params: {
      model: 'payment.provider', method: 'write', args: [[id], { epays_master_key: 'e2e-canary-key' }], kwargs: {},
    } }));
  });
  try {
    await shop.rpc('payment.provider', 'write', [[id], { epays_mode: 'sandbox' }]);
    const answer = await save();
    expect(answer).toContain('can only be saved over HTTPS');
    expect(answer).not.toContain('e2e-canary-key');
    expect(shop.sql(`SELECT epays_master_key FROM payment_provider WHERE id = ${id}`)).toBe(stored);
  } finally {
    await shop.rpc('payment.provider', 'write', [[id], { epays_mode: read.epays_mode }]);
  }

  // A key that cannot be read, in the pair this mode uses, with a readable one in the other pair.
  // The sandbox pair is put back as it was: this mode sends no other one.
  const sandboxKey = shop.sql(`SELECT epays_sandbox_master_key FROM payment_provider WHERE id = ${id}`);
  expect(sandboxKey.startsWith('epays1:'), 'the shop has a sandbox pair').toBe(true);
  try {
    shop.sql(`UPDATE payment_provider SET epays_sandbox_master_key = 'epays1:unreadable' WHERE id = ${id}`);
    expect(await warnings(shop, id)).toContain('can no longer be read');
    await page.goto('/shop');
    await shop.addToCart();
    await page.goto('/shop/payment');
    await expect(page.locator('input[name="o_payment_radio"][data-provider-code="epays"]')).toHaveCount(0);

    // Without a sandbox key, this mode has no key at all: the production one stays on production.
    shop.sql(`UPDATE payment_provider SET epays_sandbox_master_key = NULL WHERE id = ${id}`);
    const tested = await shop.rpc<{ params: { message: string } }>('payment.provider', 'action_epays_test_connection', [[id]]);
    expect(tested.params.message).toContain('the production ones are never sent to another server');
  } finally {
    shop.sql(`UPDATE payment_provider SET epays_sandbox_master_key = '${sandboxKey}' WHERE id = ${id}`);
  }
  expect(await warnings(shop, id)).not.toContain('can no longer be read');
});

test('S22 a master key written to the database in clear is reported, and the scheduled check encrypts it', async ({ shop }) => {
  const id = await providerId(shop);
  // The production pair: this shop's mode does not send it, so no payment depends on it meanwhile.
  const stored = shop.sql(`SELECT epays_master_key FROM payment_provider WHERE id = ${id}`);
  const read = () => shop.sql(`SELECT epays_master_key FROM payment_provider WHERE id = ${id}`);
  try {
    expect(await warnings(shop, id)).not.toContain('stored without encryption');
    shop.sql(`UPDATE payment_provider SET epays_master_key = 'e2e-clear-key' WHERE id = ${id}`);
    expect(await warnings(shop, id)).toContain('A master key is stored without encryption');

    const since = shop.now();
    await shop.runScheduledCheck();
    expect(read().startsWith('epays1:'), 'encrypted in place').toBe(true);
    expect(read()).not.toContain('e2e-clear-key');
    const log = shop.logSince(since);
    expect(log).toContain(`epays_master_key of provider ${id} was stored without encryption`);
    expect(log).not.toContain('e2e-clear-key');
    expect(await warnings(shop, id)).not.toContain('stored without encryption');
  } finally {
    shop.sql(`UPDATE payment_provider SET epays_master_key = ${stored ? `'${stored}'` : 'NULL'} WHERE id = ${id}`);
  }
});

test('S22 the provider warns about test payments shown to customers and about its exchange rate', async ({ shop, page }) => {
  const id = await providerId(shop);
  const [{ company_id: [companyId] }] = await shop.rpc('payment.provider', 'read', [[id], ['company_id']]);
  const [{ epays_mode, is_published }] = await shop.rpc('payment.provider', 'read', [[id], ['epays_mode', 'is_published']]);
  const [bhd] = await shop.rpc<number[]>('res.currency', 'search', [[['name', '=', 'BHD']]]);
  const domain = [['currency_id', '=', bhd], ['company_id', 'in', [false, companyId]]];
  const rates = await shop.rpc('res.currency.rate', 'search_read', [domain], { fields: ['name', 'rate', 'company_id'] });
  const setRates = async (values: object[]) => {
    await shop.rpc('res.currency.rate', 'unlink', [await shop.rpc('res.currency.rate', 'search', [domain])]);
    if (values.length) await shop.rpc('res.currency.rate', 'create', [values]);
  };
  const rate = (name: string) => ({ currency_id: bhd, company_id: companyId, rate: 0.376, name });
  const day = (daysAgo: number) => new Date(Date.now() - daysAgo * 86_400_000).toISOString().slice(0, 10);
  try {
    await setRates([rate(day(1))]);
    expect(await warnings(shop, id)).toBe('');
    await setRates([rate(day(9))]);
    expect(await warnings(shop, id)).toContain('more than a week old');
    await setRates([]);
    expect(await warnings(shop, id)).toContain('no exchange rate from USD is known');

    await setRates([rate(day(1))]);
    await shop.rpc('payment.provider', 'write', [[id], { epays_mode: 'sandbox', is_published: true }]);
    await page.goto(`/odoo/action-payment.action_payment_provider/${id}`);
    await expect(page.locator('.o_form_view')).toContainText('Sandbox mode is shown to customers');
  } finally {
    await page.goto('/web/health');
    await shop.rpc('payment.provider', 'write', [[id], { is_published }]);
    await shop.rpc('payment.provider', 'write', [[id], { epays_mode }]);
    await setRates(rates.map((r: any) => ({ currency_id: bhd, company_id: r.company_id && r.company_id[0], rate: r.rate, name: r.name })));
  }
});

test('S23 Sync from ePays follows the pages of gateways, up to 10', async ({ shop }) => {
  const id = await providerId(shop);
  const sync = async () => {
    await shop.rpc('payment.provider', 'action_epays_sync_gateways', [[id]]);
    const rows = await shop.rpc('payment.epays.gateway', 'search_read', [[['provider_id', '=', id]]],
      { fields: ['gateway_ref'], order: 'gateway_ref' });
    return rows.map((row: any) => row.gateway_ref);
  };
  const real = await sync();
  expect(real.length, 'the test merchant has a gateway').toBeGreaterThan(0);
  const added = (pages: number) => Array.from({ length: pages - 1 }, (_, i) => `e2e-${i + 2}`);
  try {
    shop.listGatewayPages(3);
    expect((await sync()).sort()).toEqual([...real, ...added(3)].sort());
    shop.listGatewayPages(12);
    expect((await sync()).sort(), 'at most 10 pages').toEqual([...real, ...added(10)].sort());
  } finally {
    shop.resetAnswers();
    expect(await sync(), 'gateways ePays no longer lists are dropped').toEqual(real);
  }
});

test('S28 an Arabic customer reads Arabic; the merchant is told in the language of the company', async ({ shop, page, baseURL }) => {
  const [arabic] = await shop.rpc('res.lang', 'search_read', [[['code', '=', 'ar_001']]],
    { fields: ['active'], context: { active_test: false } });
  if (!arabic.active) {
    const websites = await shop.rpc<number[]>('website', 'search', [[]]);
    const [wizard] = await shop.rpc<number[]>('base.language.install', 'create',
      [[{ lang_ids: [[6, 0, [arabic.id]]], website_ids: [[6, 0, websites]] }]]);
    await shop.rpc('base.language.install', 'lang_install', [[wizard]]);
  }
  const orderId = await shop.cartOnPaymentStep();
  await page.context().addCookies([{ name: 'frontend_lang', value: 'ar_001', url: baseURL! }]);
  await page.goto('/ar/shop/payment');
  expect((await shop.clickPay()).to).toBe('epays');
  await expect(page.locator('html'), 'the ePays page').toHaveAttribute('lang', /^ar/);
  const [tx] = (await shop.orderState(orderId)).txs;

  // The customer's own return finds the charge.
  shop.epaysReports(tx.provider_reference, { ...COMPLETED, amount: '1.000' });
  await page.goto(shop.returnURL(tx.provider_reference));
  await page.waitForURL(/\/shop\/payment/, { timeout: 60_000 });
  await expect(page.locator('.o_epays_failure')).toContainText(/[\u0600-\u06FF]{3,}/);

  const [charged] = (await shop.orderState(orderId)).txs;
  expect(charged.state_message).toMatch(/[\u0600-\u06FF]{3,}/);
  const told = (await shop.notes(orderId)).filter(note => note.includes('which does not match these documents'));
  expect(told).toHaveLength(1);
  expect((await shop.alerts(tx))[0]).toContain('which does not match these documents');
});
