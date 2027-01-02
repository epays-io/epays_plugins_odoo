// Checkout link tokens: every ePays page the addon sends the customer to carries the payment's
// `linkToken`, so it keeps opening once ePays requires one (`AppSettings:CheckoutLinkTokenRequiredFrom`).
// Without the token, anyone who knows the merchant's apiId could open its checkouts by trying payment
// ids. The addon's redirect form is a GET form, which drops its action's query string, so the token
// only survives as one of the form's fields.
//
// The refusal test runs only with E2E_LINK_TOKEN_REQUIRED=1, set when the ePays server under test has
// that setting on; elsewhere every link still opens without a token.
import { test, expect } from '../support/fixtures';
import { approvedCard, payByCard } from '../support/epays';

const LINK_TOKEN = 'linkToken';
// Base64Url: what ePays issues, and what survives a query string unencoded.
const TOKEN_FORMAT = /^[A-Za-z0-9_-]{16,}$/;
// Only the checkout has the Pay button; the invalid-link page does not.
const CHECKOUT = '#payButton';

const tokenOf = (url: string) => new URL(url).searchParams.get(LINK_TOKEN);

/** The same ePays page URL with its link token replaced, or removed when `token` is null. */
function withToken(url: string, token: string | null): string {
  const link = new URL(url);
  if (token === null) link.searchParams.delete(LINK_TOKEN);
  else link.searchParams.set(LINK_TOKEN, token);
  return link.toString();
}

test('the ePays page the addon opens carries its link token', async ({ shop, page }) => {
  await shop.cartOnPaymentStep();
  expect((await shop.clickPay()).to).toBe('epays');

  expect(tokenOf(page.url()), 'the token, through the redirect form').toMatch(TOKEN_FORMAT);
  await expect(page.locator(CHECKOUT), 'the checkout opened, not the invalid-link page').toBeAttached();
});

test('S1 back from the ePays page, then Pay again: the reused link keeps its token', async ({ shop, page }) => {
  await shop.cartOnPaymentStep();
  expect((await shop.clickPay()).to).toBe('epays');
  const first = page.url();

  await page.goBack();
  await page.waitForURL(/\/shop\/payment/);
  expect((await shop.clickPay()).to).toBe('epays');

  expect(page.url().split('?')[0], 'the same ePays payment').toBe(first.split('?')[0]);
  expect(tokenOf(page.url()), 'the stored link keeps its token').toBe(tokenOf(first));
  await expect(page.locator(CHECKOUT)).toBeAttached();
});

test('@card a card payment through 3-D Secure completes on the tokened link', async ({ shop, page, baseURL }) => {
  const orderId = await shop.cartOnPaymentStep();
  expect((await shop.clickPay()).to).toBe('epays');

  expect(await payByCard(page, baseURL!, approvedCard())).toMatch(/\/shop\/confirmation/);
  const { order, txs } = await shop.orderState(orderId);
  expect(order.state).toBe('sale');
  expect(txs.map(tx => tx.state)).toEqual(['done']);
});

test('the same link without its token, or with another, is refused', async ({ shop, page }) => {
  test.skip(process.env.E2E_LINK_TOKEN_REQUIRED !== '1',
    'Set E2E_LINK_TOKEN_REQUIRED=1 when the ePays server under test has CheckoutLinkTokenRequiredFrom set');
  await shop.cartOnPaymentStep();
  expect((await shop.clickPay()).to).toBe('epays');
  const url = page.url();
  const token = tokenOf(url);
  expect(token).toMatch(TOKEN_FORMAT);

  // The browser's own cookies: a refusal is then about the token, not another session's claim.
  const request = page.context().request;
  const refusals = {
    'no token': withToken(url, null),
    'another token': withToken(url, token!.replace(/^./, c => (c === 'A' ? 'B' : 'A'))),
  };
  for (const [label, link] of Object.entries(refusals)) {
    const response = await request.get(link, { maxRedirects: 0 });
    expect(response.status(), `${label}: answered as an unknown payment`).toBeGreaterThanOrEqual(400);
    expect(await response.text(), `${label}: no checkout`).not.toContain('id="payButton"');
  }
  const opened = await request.get(url, { maxRedirects: 0 });
  expect(opened.status(), 'the link with its own token still opens').toBe(200);
});
