// BENEFIT's own payment page, where a Bahraini debit card is paid with its PIN.
// Adapted from the ePays portal's checkout suite (`frontend/e2e-checkout/pages/BenefitPage.ts`).
import { expect, test, type Locator, type Page } from '@playwright/test';

// BENEFIT's test cards: any name, future expiry and PIN. The number decides the answer.
export const APPROVED_DEBIT = '4600410112345678';
export const EXPIRED_DEBIT = '4550120112345678'; // Response code 54.

// BENEFIT can take over 90 seconds to send the customer back.
const RETURN_TIMEOUT = 150_000;
/** The time a test that pays with BENEFIT once needs. */
export const BENEFIT_TEST_TIMEOUT = RETURN_TIMEOUT + 120_000;

/** Choose BENEFIT on the ePays page and go on to BENEFIT's page. Only its test host takes these cards. */
export async function openBenefit(page: Page): Promise<void> {
  await page.locator('#BENEFIT-btn').click();
  await continueToBenefit(page);
}
/** Go on to BENEFIT's page from an ePays page opened for BENEFIT alone. */
export async function continueToBenefit(page: Page): Promise<void> {
  await expect(page.locator('#payButton')).toBeEnabled({ timeout: 45_000 });
  await page.locator('#payButton').click();
  await page.waitForURL(/benefit-gateway/, { timeout: 60_000 });
  expect(new URL(page.url()).hostname, "BENEFIT's test host").toMatch(/^test\./);
}

/**
 * Pay on BENEFIT's page with a test card, until the browser is back on the shop, past Odoo's status
 * page. Returns the shop URL. Skips the test when BENEFIT never answers.
 */
export async function payByDebitCard(page: Page, shopURL: string, number: string): Promise<string> {
  const card = page.locator('#debitCardNumber');
  // Typed key by key: the page recognises the card on keyup, and only then shows the PIN.
  await card.pressSequentially(number, { delay: 30 });
  await card.press('Tab');
  await page.locator('#debitMonthSelect').selectOption('12');
  await page.locator('#debitYearSelect').selectOption('2030');
  // Letters only: the page refuses a name with a digit, and sends nothing.
  await page.locator('#debitCardholderName').pressSequentially('Test Debit', { delay: 30 });

  const pin = page.locator('#cardPin');
  const inline = await pin.waitFor({ state: 'visible', timeout: 5_000 }).then(() => true, () => false);
  if (!inline) {
    // Then it is asked on the next page, with its own button.
    await page.locator('#proceed').click({ noWaitAfter: true });
    await pin.waitFor({ state: 'visible', timeout: 60_000 });
  }
  await enterPin(page, pin);
  let refusal = '';
  page.on('dialog', dialog => { refusal = dialog.message(); dialog.dismiss().catch(() => {}); });
  const sent = page.waitForRequest(request => request.method() === 'POST' && /benefit-gateway/.test(request.url()),
    { timeout: 30_000 }).then(() => true, () => false);
  await page.locator(inline ? '#proceed' : 'input[name="cardPinbtnRef1"]:visible').first()
    .click({ noWaitAfter: true });
  // A form the page refused looks the same as a BENEFIT that never answers, which skips the test.
  expect(await sent, `BENEFIT's page sent the card (it said: ${refusal || 'nothing'})`).toBe(true);
  return backOnShop(page, shopURL);
}

/** Cancel on BENEFIT's page, until the browser is back on the shop. */
export async function cancelOnBenefit(page: Page, shopURL: string): Promise<string> {
  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: 'Cancel' }).click({ noWaitAfter: true });
  return backOnShop(page, shopURL);
}

/** Type the PIN. The page encrypts it from key events, or from its on-screen keypad if it shows one. */
async function enterPin(page: Page, pin: Locator): Promise<void> {
  await pin.click();
  const keypad = page.locator('input[name^="cardPINbtn"]:visible');
  const shown = await keypad.first().waitFor({ state: 'visible', timeout: 3_000 }).then(() => true, () => false);
  if (!shown) return pin.pressSequentially('1234', { delay: 60 });
  for (const digit of '1234') await page.locator(`input[name^="cardPINbtn"][value="${digit}"]:visible`).first().click();
}

async function backOnShop(page: Page, shopURL: string): Promise<string> {
  try {
    await page.waitForURL(url => url.href.startsWith(shopURL) && !url.pathname.startsWith('/payment/status'),
      { timeout: RETURN_TIMEOUT });
  } catch (error) {
    test.skip(/benefit-gateway/.test(page.url()), 'BENEFIT took the card and never answered: rerun later');
    throw error;
  }
  test.skip(/bank is disconnected/i.test(await page.locator('body').innerText()),
    "the bank behind BENEFIT's test host is down: rerun later");
  return page.url();
}
