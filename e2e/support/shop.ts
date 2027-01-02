// The Odoo shop as the tests drive it: the admin's cart, the payment step, and what Odoo recorded.
import { spawnSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { expect, test, type Page, type TestInfo } from '@playwright/test';

const STATE_DIR = path.resolve(__dirname, '..', '.state');
/** The demo product every test buys: one variant, no optional products. */
const PRODUCT_CODE = 'E-COM08';

export type PayOutcome = { to: 'epays' } | { to: 'error'; text: string };

export interface OrderState {
  order: { id: number; name: string; state: string };
  txs: Tx[];
}

export interface Tx {
  id: number; reference: string; state: string; state_message: string; provider_reference: string;
  epays_at_bank: boolean; epays_watch_until: string | false; epays_review_needed: boolean;
  epays_review_releasable: boolean; epays_charge_refused: boolean; epays_expires_at: string;
  epays_read_failed_at: string | false; epays_unapplied_reported: boolean;
}
const TX_FIELDS = ['reference', 'state', 'state_message', 'provider_reference', 'epays_at_bank',
  'epays_watch_until', 'epays_review_needed', 'epays_review_releasable', 'epays_charge_refused',
  'epays_expires_at', 'epays_read_failed_at', 'epays_unapplied_reported'];

/** What ePays answers about one payment, over the real API's answer: see `docker/forward.py`. */
export interface PaymentAnswers {
  details?: Record<string, unknown>;
  readStatus?: number;
  void?: { status: number; code: string; details?: Record<string, unknown> };
}

/** Payment details as ePays reports them (`GET /api/v2/Payments/{id}`). */
export const COMPLETED = { status: 'completed', result: 'CAPTURED', responseCode: '00', transactionId: 'E2E1', inFlight: false };
export const AT_BANK = { status: 'pending', inFlight: true };
export const DECLINED = {
  status: 'failed', result: 'Failed', responseCode: '51', transactionId: 'E2E2', inFlight: false,
  responseDescription: { en: 'Insufficient funds.', ar: 'الرصيد غير كافٍ.' },
};

/** The ePays API the shops were started with (`shops.py up --api`): `local` or `sandbox`. */
export interface Api { api: 'local' | 'sandbox'; shops: number; mode: string; host: string }

export function readApi(): Api {
  try {
    return JSON.parse(fs.readFileSync(path.join(STATE_DIR, 'api.json'), 'utf8'));
  } catch {
    return { api: 'local', shops: 1, mode: 'localhost', host: 'localhost:7124' };
  }
}

/** The shops of `scripts/shops.py`: each worker testing the current code has its own. */
const CURRENT_SHOPS = [['current', 8069], ['current2', 8071], ['current3', 8072]] as const;
export function shopOf(testInfo: TestInfo): { key: string; baseURL: string } {
  const [key, port] = testInfo.project.name === 'current' ? CURRENT_SHOPS[testInfo.parallelIndex] : ['v103', 8070];
  return { key, baseURL: `http://127.0.0.1:${port}` };
}

export class Shop {
  readonly key: string;
  readonly api: Api = readApi();

  constructor(readonly page: Page, readonly baseURL: string, testInfo: TestInfo) {
    this.key = shopOf(testInfo).key;
  }

  /** The URLs of the ePays payment pages. */
  get paymentPages(): RegExp {
    return new RegExp(`https://${this.api.host.replace(/\./g, '\\.')}/Pay/`, 'i');
  }

  get container(): string { return `epays-e2e-${this.key}`; }
  private get flag(): string { return path.join(STATE_DIR, `delay_${this.key}.flag`); }

  /** Hold ePays's answers to the requests sent from now on: Odoo times out, ePays ran them. */
  holdAnswers(): void { fs.writeFileSync(this.flag, 'hold'); }
  releaseAnswers(): void { fs.rmSync(this.flag, { force: true }); }

  private rules: { payments: Record<string, PaymentAnswers>; gatewayPages?: number } = { payments: {} };
  private get rulesFile(): string { return path.join(STATE_DIR, `answers_${this.key}.json`); }
  private writeRules(): void {
    test.skip(this.api.api === 'sandbox', 'the forwarder cannot change what the sandbox answers');
    fs.writeFileSync(this.rulesFile, JSON.stringify(this.rules));
  }

  /**
   * From now on, ePays answers this about a payment: what the real API cannot be made to hold, such
   * as a payment at the bank or one charged after its void. Everything else still comes from it.
   */
  epaysAnswers(paymentId: string, answers: PaymentAnswers): void {
    this.rules.payments[paymentId] = answers;
    this.writeRules();
  }
  epaysReports(paymentId: string, details: Record<string, unknown>): void { this.epaysAnswers(paymentId, { details }); }
  /** The real API's own answers about this payment again. */
  epaysAnswersTruly(paymentId: string): void {
    delete this.rules.payments[paymentId];
    this.writeRules();
  }
  /** List the merchant's gateways on this many pages: ePays's own, then a made-up one on each. */
  listGatewayPages(pages: number): void {
    this.rules.gatewayPages = pages;
    this.writeRules();
  }
  /** Forget every changed answer and recorded request. */
  resetAnswers(): void {
    this.rules = { payments: {} };
    fs.rmSync(this.rulesFile, { force: true });
    fs.rmSync(`${this.rulesFile}.requests`, { force: true });
  }
  /** Record the requests Odoo sends to ePays from now on: `sentRequests`. */
  recordRequests(): void { this.writeRules(); }
  sentRequests(): Array<{ method: string; path: string; body: any }> {
    const file = `${this.rulesFile}.requests`;
    if (!fs.existsSync(file)) return [];
    return fs.readFileSync(file, 'utf8').trim().split('\n').map(line => JSON.parse(line));
  }

  /**
   * The calls Odoo made to ePays since `since`, e.g. `DELETE /123`; `POST ` creates a payment. ePays's
   * notifications about payments of earlier tests can add reads of those.
   */
  callsSince(since: string): string[] {
    const calls = this.logSince(since).matchAll(/sending (\w+) request to https:\/\/[^/]+\/api\/v2\/Payments(\S*)/g);
    return [...calls].map(([, method, rest]) => `${method} ${rest}`);
  }

  /** Run SQL on the shop's database: for time passing, which no user can make happen. */
  sql(query: string): string {
    const result = spawnSync('docker', ['exec', 'epays-e2e-pg', 'psql', '-U', 'odoo', '-d', `e2e_${this.key}`,
      '-v', 'ON_ERROR_STOP=1', '-Atc', query], { encoding: 'utf8' });
    if (result.status !== 0) throw new Error(result.stderr);
    return result.stdout.trim();
  }
  /** Make a transaction look created `minutes` earlier: the scheduled check leaves new ones alone. */
  makeOlder(tx: { id: number }, minutes = 10): void {
    this.sql(`UPDATE payment_transaction SET create_date = create_date - interval '${minutes} minutes' WHERE id = ${tx.id}`);
  }
  /**
   * Make the shop's count of calls to ePays (S32) read `calls` for a kind of caller, in this minute
   * and the next ones: no test can make 150 calls in a minute. `clearCallCounts` must follow, or
   * the tests after this one are refused too.
   */
  setCallCount(caller: 'customer' | 'scheduler' | 'merchant', calls: number): void {
    this.sql(`INSERT INTO payment_epays_call_count (minute, caller, calls)
      SELECT floor(extract(epoch FROM now()) / 60)::int + ahead, '${caller}', ${calls} FROM generate_series(-1, 5) AS ahead
      ON CONFLICT (minute, caller) DO UPDATE SET calls = EXCLUDED.calls`);
  }
  clearCallCounts(): void {
    this.sql('DELETE FROM payment_epays_call_count');
  }

  /** Leave `minutes` on a payment's link. */
  setLinkMinutes(tx: { id: number }, minutes: number): void {
    this.sql(`UPDATE payment_transaction SET epays_expires_at = date_trunc('second', now() AT TIME ZONE 'UTC') + interval '${minutes} minutes' WHERE id = ${tx.id}`);
  }

  /**
   * The time of the shop's log, as the start of what `logSince` and `callsSince` read. Docker stamps
   * a log line with its own clock, which is not this computer's: in Docker Desktop the VM's clock
   * can be a second off and is corrected while a test runs, so a time taken here would leave out the
   * first lines, or not, from one read to the next.
   */
  now(): string {
    const clock = spawnSync('docker', ['exec', this.container, 'date', '-u', '+%Y-%m-%dT%H:%M:%S.%3NZ'], { encoding: 'utf8' });
    return clock.status === 0 ? clock.stdout.trim() : new Date().toISOString();
  }

  /** Odoo's log since `since` (from `now`), for what the customer does not see. */
  logSince(since: string): string {
    // Odoo logs to stderr.
    const result = spawnSync('docker', ['logs', '--since', since, this.container], { encoding: 'utf8' });
    return `${result.stdout}${result.stderr}`;
  }

  isUp(): Promise<boolean> {
    return this.page.request.get(`${this.baseURL}/web/health`).then(r => r.ok()).catch(() => false);
  }

  async login(): Promise<void> {
    await this.page.goto('/web/login');
    await this.page.fill('input[name=login]', 'admin');
    await this.page.fill('input[name=password]', 'admin');
    await this.page.click('form.oe_login_form button[type=submit]');
    await this.page.waitForURL(/\/odoo|\/web/);
  }

  /** Call the ORM as the admin, from an Odoo tab: the customer's tab may be on the ePays page. */
  async rpc<T = any>(model: string, method: string, args: unknown[], kwargs: object = {}): Promise<T> {
    const onOdoo = this.page.url().startsWith(this.baseURL);
    const tab = onOdoo ? this.page : await this.page.context().newPage();
    try {
      if (!onOdoo) await tab.goto('/web/health');
      return await tab.evaluate(async ({ model, method, args, kwargs }) => {
        const response = await fetch(`/web/dataset/call_kw/${model}/${method}`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ jsonrpc: '2.0', method: 'call', params: { model, method, args, kwargs } }),
        });
        const body = await response.json();
        if (body.error) throw new Error(JSON.stringify(body.error.data?.message ?? body.error));
        return body.result;
      }, { model, method, args, kwargs });
    } finally {
      if (!onOdoo) await tab.close();
    }
  }

  /** Cancel the admin's open carts, so that each test starts from an empty one. */
  async cancelOpenCarts(): Promise<void> {
    const ids = await this.rpc<number[]>('sale.order', 'search', [[['state', '=', 'draft'], ['website_id', '!=', false]]]);
    if (ids.length) await this.rpc('sale.order', 'action_cancel', [ids]);
  }

  async addToCart(quantity = 1): Promise<void> {
    const [productId] = await this.rpc<number[]>('product.product', 'search', [[['default_code', '=', PRODUCT_CODE]]], { limit: 1 });
    const add = () => this.page.evaluate(async ({ productId, quantity }) => {
      const response = await fetch('/shop/cart/update_json', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ jsonrpc: '2.0', method: 'call', params: { product_id: productId, add_qty: quantity } }),
      });
      return (await response.json()).result;
    }, { productId, quantity });
    let result = await add();
    // After its order was cancelled, Odoo drops the session's cart and adds nothing the first time.
    if (!result?.cart_quantity) result = await add();
    expect(result?.cart_quantity, 'the product is in the cart').toBeGreaterThan(0);
  }

  /** A new cart with one product, on the payment step. Returns the order id. */
  async cartOnPaymentStep(): Promise<number> {
    await this.page.goto('/shop');
    await this.addToCart();
    await this.openPaymentStep();
    const [order] = await this.rpc<Array<{ id: number }>>('sale.order', 'search_read',
      [[['website_id', '!=', false], ['state', '=', 'draft']]], { fields: ['id'], order: 'id desc', limit: 1 });
    return order.id;
  }

  async openPaymentStep(): Promise<void> {
    await this.page.goto('/shop/payment');
    if (!/\/shop\/payment/.test(this.page.url())) {
      // The address step: confirm the admin's own address.
      await this.page.locator('a[href*="/shop/confirm_order"], button:has-text("Confirm"), a:has-text("Confirm")').first().click();
      await this.page.waitForURL(/\/shop\/payment/);
    }
    await expect(this.option('epays')).toBeAttached();
  }

  /** An ePays option at checkout: `epays`, or a separate one such as `epays_benefit`. */
  private option(code: string) {
    return this.page.locator(`input[name="o_payment_radio"][data-provider-code="epays"][data-payment-method-code="${code}"]`);
  }

  /** Odoo's dialogs, except the one that holds the payment form on the page of an invoice. */
  private get dialogs() { return this.page.locator('.modal-dialog:visible:not(:has([name="o_payment_radio"]))'); }

  /** Click Pay with ePays: the browser reaches the ePays page, or Odoo shows an error. */
  async clickPay(timeout = 60_000, method = 'epays'): Promise<PayOutcome> {
    const option = this.option(method);
    if (!(await option.isChecked())) await option.check({ force: true });
    await this.page.locator('button[name="o_payment_submit_button"]').click();
    const dialog = this.dialogs.first();
    const reached = await Promise.race([
      this.page.waitForURL(this.paymentPages, { timeout }).then(() => 'epays' as const),
      dialog.waitFor({ state: 'visible', timeout }).then(() => 'error' as const),
    ]);
    if (reached === 'epays') return { to: 'epays' };
    return { to: 'error', text: await this.closeDialogs() };
  }

  /** Read and close Odoo's error dialogs: it can stack the payment form's and, for staff, the RPC error's. */
  private async closeDialogs(): Promise<string> {
    const texts: string[] = [];
    await this.page.waitForTimeout(1000); // The second dialog opens just after the first.
    for (let i = 0; i < 6; i++) {
      const open = this.dialogs.last();
      if (!(await open.count())) break;
      texts.push((await open.innerText()).replace(/\s+/g, ' ').trim());
      await open.locator('.btn-close, button:has-text("Close"), button:has-text("Ok")').first().click()
        .catch(() => this.page.keyboard.press('Escape'));
      await open.waitFor({ state: 'detached', timeout: 5_000 }).catch(() => {});
    }
    return texts.join(' || ');
  }

  async orderState(orderId: number): Promise<OrderState> {
    const [order] = await this.rpc('sale.order', 'read', [[orderId], ['name', 'state']]);
    const txs = await this.rpc('payment.transaction', 'search_read', [[['sale_order_ids', 'in', [orderId]]]],
      { fields: TX_FIELDS, order: 'id' });
    return { order, txs };
  }

  /** Take the unpaid payments of earlier tests out of the scheduled check, which reads them all. */
  retireEarlierPayments(): void {
    if (this.key === 'v103') return; // Its tests do not run the check, and it lacks these columns.
    this.sql(`UPDATE payment_transaction SET epays_watch_until = NULL, create_date = create_date - interval '30 days',
      epays_expires_at = epays_expires_at - interval '30 days' WHERE state IN ('draft', 'pending', 'error', 'cancel')
      AND provider_reference IS NOT NULL AND create_date > now() AT TIME ZONE 'UTC' - interval '20 days'`);
  }

  returnURL(paymentId: string): string { return `${this.baseURL}/payment/epays/return/${this.api.mode}?paymentId=${paymentId}`; }
  /** ePays's server notification: no browser, no session. */
  async notify(paymentId: string): Promise<Response> {
    return fetch(this.returnURL(paymentId), { redirect: 'manual' });
  }

  /** A cart whose payment page was opened once. */
  async startPayment(): Promise<{ orderId: number; tx: Tx }> {
    const orderId = await this.cartOnPaymentStep();
    expect((await this.clickPay()).to).toBe('epays');
    const { txs } = await this.orderState(orderId);
    return { orderId, tx: txs[0] };
  }

  /** Back in the shop, click Pay again. */
  async payAgain(): Promise<PayOutcome> {
    await this.openPaymentStep();
    return this.clickPay();
  }
  /** Back in the shop, add a product to the cart and click Pay again. */
  async payAgainWithMore(): Promise<PayOutcome> {
    await this.page.goto('/shop/cart');
    await this.addToCart();
    return this.payAgain();
  }

  /** An order whose first payment was voided for a second one of the same amount (S5). */
  async replacePayment(): Promise<{ orderId: number; first: Tx; second: Tx }> {
    const { orderId, tx } = await this.startPayment();
    this.setLinkMinutes(tx, 3);
    expect((await this.payAgain()).to).toBe('epays');
    const { txs: [first, second] } = await this.orderState(orderId);
    expect([first.state, second.state]).toEqual(['cancel', 'draft']);
    return { orderId, first, second };
  }

  /** The notes and messages on an order, as text. */
  async notes(orderId: number): Promise<string[]> {
    const messages = await this.rpc<Array<{ body: string }>>('mail.message', 'search_read',
      [[['model', '=', 'sale.order'], ['res_id', '=', orderId]]], { fields: ['body'] });
    return messages.map(message => message.body.replace(/<[^>]+>/g, ' '));
  }
  /** The emails to the company about a transaction. */
  async alerts(tx: Tx): Promise<string[]> {
    const mails = await this.rpc<Array<{ body_html: string }>>('mail.mail', 'search_read',
      [[['subject', '=', `ePays: review transaction ${tx.reference}`]]], { fields: ['body_html'] });
    return mails.map(mail => mail.body_html);
  }

  /** Open a transaction in the backend and click one of its buttons, confirming if asked. */
  async clickOnTransaction(tx: Tx, button: string): Promise<void> {
    const tab = await this.page.context().newPage();
    await tab.goto(`/odoo/action-payment.action_payment_transaction/${tx.id}`);
    const answered = tab.waitForResponse(/call_button/);
    await tab.getByRole('button', { name: button }).click();
    const confirm = tab.locator('.modal-footer .btn-primary');
    if (button === 'Allow a New Payment') await confirm.click();
    expect((await (await answered).json()).error).toBeUndefined();
    await tab.close();
  }

  /** The merchant's gateways as ePays lists them, before the addon's sync picks and links them. */
  async listedGateways(provider: number): Promise<Array<{ subscriptionId: string; gatewayClass: string; gatewayTemplate?: string; status?: string }>> {
    const [model] = await this.rpc<number[]>('ir.model', 'search', [[['model', '=', 'payment.provider']]]);
    const action = await this.rpc<number>('ir.actions.server', 'create', [{
      name: 'e2e: list the gateways', model_id: model, state: 'code', code: `
provider = env['payment.provider'].browse(${provider})
action = {'gateways': provider._epays_fetch_gateways(provider.epays_mode, provider._epays_get_merchant_domain())}`,
    }]);
    try {
      return (await this.rpc('ir.actions.server', 'run', [[action]])).gateways;
    } finally {
      await this.rpc('ir.actions.server', 'unlink', [[action]]);
    }
  }

  /** Run the addon's scheduled check now, as Odoo would every 15 minutes. */
  async runScheduledCheck(): Promise<void> {
    const [, cronId] = await this.rpc<[string, number]>('ir.model.data', 'check_object_reference',
      ['payment_epays', 'cron_epays_poll_pending']);
    await this.rpc('ir.cron', 'method_direct_trigger', [[cronId]]);
  }
}
