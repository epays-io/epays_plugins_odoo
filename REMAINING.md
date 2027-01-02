# ePays for Odoo — what is left

Status on 2026-11-06. The addon (`payment_epays` 18.0.1.0.8, not yet on the store) is
feature-complete and tested: 282 tests with sales and accounting, 233 with the module alone,
lint clean, upgraded from 18.0.1.0.7. 18.0.1.0.8 fixes what the audit against `PLUGIN_CHECKLIST.md`
found: a held charge is never applied, also after its release, failed reads count towards the
public limit, and more. It also takes the WooCommerce plugin's last review fixes, see *Review fixes
from WooCommerce* below. 18.0.1.0.7 aligns it with the WooCommerce plugin (see *Parity* in
`CLAUDE.md`) and encrypts the master keys, tested end-to-end against the local API with
`PAYMENT_IN_FLIGHT` (commit `c27da288`): shop checkout and decline in Arabic, card payment, decline
and retry, Back to Store, a void during 3-D Secure, a cancelled order voided by the cron, also at
3-D Secure. A charge landing on a voided payment cannot be forced on that server: mock tests only.
18.0.1.0.6 acknowledges finished payments on ePays
(`POST /api/v2/Payments/{id}/acknowledgement`): completed, declined and cancelled, but not money
ePays took that Odoo refused. It also follows ePays when a payment Odoo voided is charged anyway
(3-D Secure answered after the void), tested on the local API with two tabs. 18.0.1.0.5 was tested
end-to-end against the local API (new v2 names) and the sandbox (old names): shop approval,
decline and cancel in English and Arabic, the individual Card method, Sync from ePays, a USD
invoice paid from its portal link (charged in BHD), a payment request answered too late and its
orphan voided. What remains is shipping it, the ePays-side release steps below, and real payment
methods.

## Security review (18.0.1.0.14)

A security review of 18.0.1.0.13 on 2027-01-01 found nine gaps, none of which let an order be paid
without a verified payment or showed a master key. 18.0.1.0.14 fixes them (see `CHANGELOG.md` and
*Known gaps* in `CHECKLIST_ODOO.md`). Left:

The decisions taken on 2027-01-01 on what two reviews left open are in 18.0.1.0.14 too: the
Merchant Domain is required, the shop has one budget of calls to ePays (S32), and the update copies
no production pair. Left:

- [x] **WooCommerce** followed in 1.0.4, merged on 2027-01-02: S31, S32, the S21 rule without a
      fallback for Sandbox mode, and the warning and scheduled encryption of a master key stored in
      clear (S22). By its own tests; not checked from this repository.
- [x] **BENEFIT end to end**: the three debit card tests passed on the sandbox on 2027-01-02, with
      the rest of the suite (12 without cards, 4 with cards; the tests that change ePays's answers
      do not run there). The local test merchant has no active BENEFIT gateway.
- [x] **18.0.1.0.15 on the sandbox**, on the tag (`fcbf55d`) on 2027-01-02, no failure: 13 tests
      without cards, among them the S8 void with the scheduler's calls used up, the three BENEFIT
      debit card tests and the 4 card tests. 29 tests do not run there: the 28 that change ePays's
      answers, and the refusal of a link without its token, which needs a server that requires it.
      MPGS's test merchant refused three of the four test cards that evening, after the day's card
      runs: the card tests passed on `5123450000000008` alone (`EPAYS_E2E_CARDS`).
- [x] **Upgrade from 18.0.1.0.13**, checked again on the tag on 2027-01-02: a provider in Sandbox
      mode with the production pair only and no Merchant Domain, one with a master key in clear,
      one disabled and one without any payment. No error; the domain comes from the last accepted
      payment, nothing is copied, and the clear key is reported, then encrypted.
- [x] **The S8 void under the call budget** (18.0.1.0.15): the links of cancelled documents are
      voided first in each scheduled check, whatever is left of its share of calls. The check still
      finds them: within 15 minutes, or 20 for a payment under 5 minutes old.
- [x] **A key over plain HTTP** (18.0.1.0.15): `X-Forwarded-Proto: https` counts only with
      `proxy_mode`. It was accepted from any request.
- [ ] **A payment start refused by the call budget** is one of its order's 5 starts a minute in
      Odoo, not in WooCommerce, which asks the budget first. Odoo's order is deliberate: the start
      count costs nothing and keeps a script from having the shared count read on every click.

## Review fixes from WooCommerce (18.0.1.0.8)

The plugin's last review changed shared payment logic, so each fix was checked against the addon.
An independent review of the port then found seven more problems, fixed in the same version.

Browser pass on `350f3b3` against the local API, with nothing else on the test card: card payment,
decline and retry, Back to Store, a void during 3-D Secure, a cancelled order's link voided by the
cron, also at 3-D Secure, a slow 3-D Secure answer, a declined payment paid on its own link and the
Arabic shop all pass. Under load from other suites sharing the card, payments that should pass came
back `Failed - Risk: REJECTED` from the gateway, whose limit is not understood: run card scenarios
one suite at a time, spaced out.

The `arabic` scenario found a real defect, and its earlier passes proved nothing, as a language set
from another process had not reached the server's cache. `/payment/transaction` and the portal's
route are not website routes, so a logged-in contact's language beat the website's. The page now
follows the website's `frontend_lang` cookie: checked live for English by default, English chosen
and Arabic chosen, then with a card on `6c715d0`: `arabic`, `arabic_shop` and a paid order in each
language for a contact in the other one, 12 of 12 checks. A payment at the bank is covered by mock
tests only: ePays reports `inFlight` while the bank answers, not on 3-D Secure, so a browser cannot
hold it there.

| Fix | Here | Why |
|---|---|---|
| A read that fails or is limited goes back to the cron | Ported | The notification had it (`0354b17`); the status page now does too, and the test is the cron's next run, as a read on its last one has no later one |
| A failed read in the cron itself keeps the payment watched | Added in both | S30: `_epays_record_failed_read`, for at most `CRON_MAX_AGE` after the first failure; a good read resets it. |
| The cron voids links nobody reads | Already here | The cron picks transactions by state, not orders, so it reads a held or paid document's links, and a charge on one is refused and reported |
| The customer paid another order while one was at the bank | Not applicable | WooCommerce only: Odoo keeps one cart order |
| Still at the bank past the watch: watched again | Ported | `_epays_record_at_bank`, S9 |
| A completed payment that could not be applied is read again, and the merchant told once | Ported | `_epays_apply_or_hand_back`: here a failed apply raises, as nothing returns a failure, S10, S29 |
| A void of gateway-approved money is not acknowledged | Ported | `_epays_took_no_money` read the status, not the code, S16. An orphan is listed as pending, as in WooCommerce |
| A release answers one refusal; a later one holds again | Already here | `epays_review_needed` is per transaction |
| A released payment is still read before a new one | Already here | `_epays_check_replaced_payments` and `_epays_find_live_attempts` |
| No release on a cancelled or refunded order | Ported | `epays_review_releasable`: documents that expect nothing, paid ones included |
| A declined payment paid again waits for the bank, and is kept | Ported | The retry already kept it. It was shown as declined, which sent the customer to pay again. It is not acknowledged meanwhile, S26 |
| "No money was taken" needs `inFlight` and no approved code | Not applicable | S24: Odoo's session follows the replacement, so it has no such message |
| A completed payment on a refunded order is reported | Already here, one difference | Odoo has no refunded order: the accounting decides. A refunded invoice owes nothing and its charge is reported. An order paid outside any transaction whose invoice was reversed is due again, as a reversal can also correct an invoice |
| The order total is compared in fils | Ported | `_epays_compare_in_charge_currency`, S15 |
| Merchant emails in the site language | Ported | `_epays_for_merchant`: the company's language, for every note, S28 |

## 1. Tests still to do

- [x] **18.0.1.0.8 end to end** on the local ePays API: the 12 items of Part 4 in `CHECKLIST_ODOO.md`,
      on tag `18.0.1.0.8` (`a982653`), 102 checks, and installed on a fresh site from its package.
- [ ] **18.0.1.0.8 on real gateways**: the items below it.
- [x] **18.0.1.0.9 on the local ePays API** (2026-11-16, ePays `9dcfea9`, listing `udf3` since
      `5e2dc01`): an invoice without sales order paid through Odoo, its payment request answered too
      late by a test proxy (ePays created the payment, Odoo timed out after 30 s and recorded the
      request with `udf3`). The retry created a new payment; the scheduled check made one list call
      (`udf3`, `q`, date window), read no payment, voided and acknowledged the orphan, and left the
      retry pending. The list alone: `udf3` returns only the invoice's payment, `q` alone also
      `INV/…3`, as an older server would.
- [x] **Upgrade from 18.0.1.0.8** (2026-11-16, with sales and accounting, one filestore throughout):
      `-u payment_epays` runs without warning, adds `udf3` and replaces `udf2`'s NOT NULL with a
      check that `udf2` or `udf3` is set (a row with neither is refused). The
      provider settings, both master keys (encrypted by 18.0.1.0.8, still read) and an order's
      unanswered request survive; an invoice's request is then recorded with no `udf2`. 286 tests
      pass on the upgraded database.
- [x] **18.0.1.0.10** (2026-11-23): a random `Idempotency-Key` per payment request, after a live
      shop on 18.0.1.0.3 had every click refused with 409 `IDEMPOTENCY_CONFLICT` for 24 hours once
      a request timed out. 289 tests with sales and accounting, 239 alone. `e2e/` on the local
      ePays API and the sandbox: the click after a timed-out request pays and confirms the order,
      18.0.1.0.3 reproduces the 409 on both. `-u payment_epays` from 18.0.1.0.9 runs without
      warning. MPGS's test merchant blocked the fresh-order approved-card test by its risk rules;
      approved payments passed in the decline-and-retry and timeout tests.
- [ ] A **real card payment** typed into the ePays page in a browser, up to the confirmed order and
      the posted payment. The sandbox's test card went through on `6c715d0`; a real card has not.
- [x] A **declined** payment, then a successful retry, on the sandbox on `6c715d0`.
- [ ] The **QA site** `qa-erp.qissah-bh.com`:
  - [x] Confirm it runs Odoo **18.0**.
  - [x] Install the addon, set it to Test with sandbox keys, run the checkout end to end.
  - [x] A portal invoice payment and a payment link.
  - [ ] An order in another currency (converted to BHD).

## 2. Publish on the Odoo Apps Store

- [x] Register the GitHub repository (`ssh://git@github.com/epays-io/epays_plugins_odoo#18.0`) and check that
      the scan publishes the listing without a manifest error.
- [x] Add **screenshots** to `payment_epays/static/description/` (provider form, checkout,
      payment step after a decline) and reference them in `index.html`.
- [x] Choose the first public version: `18.0.1.0.3`, as published on the store; the migrations
      `18.0.1.0.1` and `18.0.1.0.3` stay.
- [x] Download the zip from the store and install it on a fresh Odoo 18: identical to the
      repository, installed cleanly with `website_sale` and `account_payment` (2026-09-26).
- [x] **Scan error on 2026-09-28**: resolved; the store scanned 18.0.1.0.4 and, on 2026-10-20,
      18.0.1.0.5.
- [x] **18.0.1.0.5 from the store** (2026-10-20): the downloaded zip is identical to commit
      `e3b74fa`; installed on fresh Odoo 18 databases (131 tests alone, 136 with `website_sale` and
      `account_payment`, all green); run on the test shop against the local ePays API: Sync from
      ePays (6 gateways), a Card payment opening only the card form and confirming the order, and
      an Arabic decline in Arabic for a customer whose contact is in English.

## 3. Release order with the ePays core API (2026-10-20)

- [ ] **Publish 18.0.1.0.8 before the ePays API with `PAYMENT_IN_FLIGHT` reaches production.** It
      refuses the void of a payment the customer may be paying (HTTP 409) and adds `inFlight`,
      `inFlightUntil` and `lateCapture` to the payment details. 18.0.1.0.6 and older treat that
      payment as voidable: the customer reads a connection error, and an orphan stays payable.
- [ ] **Publish 18.0.1.0.5 before the ePays API of 2026-10-18 reaches production.** That API
      renamed v2 fields (`gatewayId`/`merchantGateway` → `subscriptionId`, gateway type
      `gatewayId` → `gatewayTypeId`, `paidAt` → `completedAt`, statuses in snake case). On it,
      18.0.1.0.3 and 18.0.1.0.4 lose every synced gateway on *Sync from ePays* (and with them the
      individual payment methods) and open the full ePays page for Card, Benefit, etc.
      18.0.1.0.5 reads and sends both names.
- [ ] **ePays deploy runs `flyway migrate`**: `V20261018_1000` (idempotency `response_location`;
      without it payment creation took up to 15.8 s and Odoo timed out), `V20261015_0800`
      (double-encoded Arabic decline reasons), `V20261015_0700` (Arabic error messages). The
      sandbox has none of them yet: its Arabic declines fall back to the generic error.
- [ ] **ePays decisions** (eCore repository): keep the old v2 names for a while for merchants on
      older addon versions; log or refuse unknown request fields (a rename broke features with no
      error); record the payer's language switch on the ePays page (`paymentLang` stays the one
      Odoo sent, so the messages follow the website's language, not the switch).
- [ ] **Sandbox payment list ignores `status` and `udf2`** and omits them from its items, so the
      orphan cleanup voids nothing there until it gets the current API.
- [ ] **Sandbox has no acknowledgement endpoint** (2026-11-03: `POST /api/v2/Payments/{id}/
      acknowledgement` answers a bare 404). 18.0.1.0.6 then only logs an info line and completes
      the payment as before; payments stay unacknowledged there until it gets the current API.
- [x] **A sandbox payment with 18.0.1.0.8**, on a fresh shop on `6c715d0`: paid, declined and retried.

## 4. Onboard each merchant (ePays side)

For every shop that uses the addon:

- [ ] Active licence with at least one active gateway (card, Benefit, …).
- [ ] Issue the **API master key** (and a sandbox pair for testing).
- [ ] Register the shop's **domain** and the Odoo server's **public IP address** on the licence.
      The admin gets the IP from *Find this server's IP address* on the provider form.
- [ ] On Odoo.sh, re-check the IP after the project moves servers: the outbound address can change.

## 5. Decisions still open

- [ ] **Arabic translations**: written by the developer; have a native speaker review
      `payment_epays/i18n/ar.po`.
- [ ] **HSTS in development**: ePays sends `Strict-Transport-Security` on HTTPS in every
      environment (`SecurityHeadersMiddleware`), so browsers force `https://localhost:8069` after
      visiting the dev ePays. Limit it to production?
- [x] **ePays currency check**: ePays refuses any currency but BHD with 422
      `CURRENCY_NOT_SUPPORTED` (2026-10-21). The addon always sends BHD.
- [ ] **Exchange rates**: shops selling in other currencies need up-to-date rates (Accounting >
      Settings > *Automatic Currency Rates*); include it in merchant onboarding?
- [ ] **Refunds**: out of scope for both integrations, a separate later release, although ePays has
      a refund API (`POST /api/v2/payments/{id}/refunds`). A customer who paid an order twice is
      told, and refunded by the merchant on ePays. A refund made on ePays after a payment completed
      does not reach Odoo or WooCommerce.
- [ ] **A payment corrected on ePays after Odoo cancelled it**: past its watch the shop only sees it
      when ePays resends the notification (`POST /api/v2/Payments/{id}/notify-deliveries`), or the
      merchant clicks *Check ePays Status*. Who at ePays runs that reconciliation, and when?
- [ ] **An encryption key on Odoo.sh**: without `odoo.conf` access, the keys are encrypted with
      `database.secret`. Is an environment variable available there?
- [ ] **Orphan cleanup reads one page**: `_epays_list_pending_payments` takes the first 100 pending
      payments and does not follow `nextCursor`, for orders and invoices alike. The exact `udf2` and
      `udf3` filters keep that list short; a server before 2026-11-16 ignores `udf3`, and its `q`
      also matches other invoices, so a busy merchant can push an invoice's orphan past the page. It
      is then given up after `UNANSWERED_REQUEST_MAX_AGE` and expires unpaid, as nobody has its link.
      Follow `nextCursor` as the gateway sync does (up to 10 pages) if that matters.

## 6. WooCommerce parity after the 18.0.1.0.8 audit

To do once its end-to-end run is over (`epays-woocommerce`, not changed by the audit):

- [ ] **S24:** `Checkout.php` still answers a refused void that is not at the bank with
      `generic_error()`, "We could not reach the payment service". Odoo now asks the customer to try
      again, without a connection failure.
- [ ] **S1 and S20:** copy the reworded rows of `PLUGIN_CHECKLIST.md` and `CLAUDE.md` to its parity
      table: the link is reused if nothing changed, and only `lineItems` depends on the sum.
- [ ] **Order lines:** `OrderSummary::lines` still drops every quantity when one line does not
      divide. Odoo now does it for that line alone, as section 3.5 says.
- [ ] **Test names:** Odoo's main test of each scenario is now `test_s<N>_…`. Its tests mirrored
      these names.
- [ ] **Field names:** compare with Odoo's `read_payment`: section 3.1 asks for one place.

## 7. Confirm with ePays

Asked in the handover page; the release does not wait for the answers.

- [ ] The terms and privacy URLs in the listing, `https://epays.io/terms` and `https://epays.io/privacy`,
      are the ones in the WooCommerce readme: the site answers every path with the same page.

## 8. Clean up the development environment

- [ ] Docker containers `epays-e2e-odoo` and `epays-e2e-pg`, and the volume `epays-e2e-data`:
      `docker rm -f epays-e2e-odoo epays-e2e-pg && docker volume rm epays-e2e-data`.
- [ ] The test child merchant `86952418` on the development ePays.
- [ ] The secret files kept for testing outside the repositories (`parent_master_key.txt`,
      `child2.json` in the session scratchpad).
- [ ] The local ePays provider is Test + Localhost + Published, a combination the addon now refuses
      on the next save: unpublish it or switch it to Sandbox.
