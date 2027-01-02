# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A single Odoo **18.0** addon, `payment_epays` (LGPL-3), adding the ePays payment provider: the
customer is redirected to the ePays hosted payment page, and Odoo always re-fetches the payment
status from the ePays API before confirming. Branch `18.0` is the release branch the Odoo Apps
Store scans. `README.md` covers install/update for merchants; `payment_epays/README.rst` is the
module documentation; `REMAINING.md` tracks open work (shipping, real-gateway tests, store listing).

## Commands

Tests run inside the official `odoo:18` image against Postgres (from the repo root):

```sh
docker network create epays-net
docker run -d --name epays-pg --network epays-net \
  -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD=odoo -e POSTGRES_DB=postgres postgres:16
docker run --rm --network epays-net -e HOST=epays-pg -e USER=odoo -e PASSWORD=odoo \
  -v "$PWD":/mnt/extra-addons odoo:18 \
  odoo -d test -i payment_epays,website_sale,account_payment \
  --test-enable --test-tags /payment_epays --stop-after-init
```

- Single class / method: `--test-tags /payment_epays:EpaysTest` or
  `--test-tags /payment_epays:EpaysTest.test_some_method`.
- CI (`.github/workflows/ci.yml`) runs two configurations: `-i payment_epays` alone and with
  `website_sale,account_payment`. Tests needing sale/accounting skip themselves in the first
  (`EpaysAccountingTest` is only defined when `account_payment` imports). CI also fails a run that
  executed 0 tests. Keep both configurations green.
- Lint: `pre-commit run --all-files` — pre-commit-hooks, pylint-odoo mandatory/store checks
  (`.pylintrc-mandatory`, `--valid-odoo-versions=18.0`), and ruff (`ruff.toml`: line length 100,
  py310, isort sections `odoo` and `odoo.addons` separate). Odoo `_()` uses `%` placeholders, not
  f-strings (UP031 ignored).
- Translations: after changing a user-facing string, re-export `payment_epays/i18n/payment_epays.pot`
  (`odoo -d test --i18n-export=/mnt/extra-addons/payment_epays/i18n/payment_epays.pot --modules=payment_epays --stop-after-init`)
  and merge into `i18n/ar.po` (e.g. `msgmerge`).
- End to end (`e2e/README.md`): a real shop in Chrome against the local ePays API and MPGS's test
  cards, local only, never in CI. `cd e2e && npm install && python scripts/shops.py up`, then
  `npm test` (`up --with-18.0.1.0.3` and `npm run test:18.0.1.0.3` reproduce that version's 409);
  `python scripts/shops.py down` removes the shops. `up --shops 3` runs three tests at once. Every
  scenario S1 to S32 has a test there too; states the real API cannot be made to hold are answers
  changed by `docker/forward.py`. `e2e/` is outside the addon and its zip.
- Release zip, from the tagged commit, without tests: `zip -r dist/payment_epays-<version>.zip payment_epays -x '*/__pycache__/*' '*.pyc' '*/tests/*'`.

## Architecture

Standard Odoo `payment` provider extension (`provider_code == 'epays'`); every override returns
early for other providers.

- **`models/payment_provider.py`** — credentials (production + sandbox API id / master key),
  `epays_mode` (`production` / `sandbox` / `localhost`, URLs in `const.API_URLS`), the single HTTP
  entry point `_epays_make_request` (all tests mock it or `requests.request`, see
  `tests/common.py`), admin actions (*Test connection*, *Find this server's IP address*, *Sync from
  ePays* which fills `payment.epays.gateway`), and 401 diagnosis by ePays reason codes.
- **`models/payment_transaction.py`** — the flow:
  1. `_get_specific_rendering_values` first counts the start (`_epays_count_start`:
     `const.START_LIMIT` a minute per documents, or per customer without any, and process, before
     any ePays call), asks the shop's call budget once (S32, see `payment.epays.call.count` below:
     a start that was let in is never cut off), then takes the
     documents' lock (`_epays_lock_documents`: an
     update, as a row lock would leave the second click on a stale snapshot; Odoo retries it). It
     POSTs `/api/v2/Payments` (with an idempotency key), stores
     `provider_reference` = ePays `paymentId` plus environment, domain, expiry, language, charged
     amount/currency/rate and rate source, and the `udf2`/`udf3` custom fields, then redirects. It first reads every live
     attempt on the same documents, reuses the newest if it can and voids the others, a declined
     one too (`_epays_find_live_attempts`: one live payment per order). No new payment is created once
     `const.OPEN_ATTEMPT_LIMIT` replaced ones can still be paid (`_epays_check_open_attempts`, after
     the reads and before any void; reusing the live link stays allowed): each retry reads them all.
     The redirect values are `epays_utils.Unlogged` strings, as Odoo's `payment` logs them at INFO
     and the link is a bearer link. `notifyUrl` and `merchantUrl` come from
     `_epays_get_base_url`: with `website_payment`, `get_base_url` is the request's Host header,
     followed only for the merchant domain, its sub-domains, that domain without `www.` or a
     configured address. The merchant domain is required (`_check_epays_merchant_domain`), and is
     the configured one only: a provider enabled before that is not offered
     (`_get_compatible_providers`) and warns. `_epays_make_request` sends nothing without both
     credentials and a domain, and counts each request it sends.
  2. ePays returns to `/payment/epays/return/<environment>?paymentId=…` (controller). The
     transaction is found **only by stored paymentId and environment**, never by data from the
     notification, and the status is always pulled with `GET /api/v2/Payments/{id}`.
  3. `_epays_apply_payment_details` maps status via `const.PAYMENT_STATUS_MAPPING`; `done` requires
     amount/currency/udf fields to match (`_epays_get_mismatches`), otherwise error. A payment of a
     test environment is a mismatch too once the provider's mode is Production (S31): it keeps the
     environment it was created in, and a test card can still complete it.
  4. `_cron_epays_poll_pending` (`data/ir_cron.xml`) polls pending transactions in an age window and
     voids expired links on ePays, and the links of cancelled documents: this addon depends on
     `payment` alone and cannot extend the cancellation of an order. Those links come first in
     each run, whatever is left of the scheduler's call budget (`_cron_epays_poll`, S8). It reads the oldest first and
     stops before Odoo's time limit for a job (`const.CRON_MAX_TIME`; a worker's wait of up to 69
     seconds counts towards that limit), as a stopped job starts over:
     the position is kept in `const.CRON_POSITION_PARAM`, and a follow-up run goes on from there. The
     orphan cleanup and the post-processing have their own time in each run.
  5. A payment request that times out (`const.PAYMENT_REQUEST_TIMEOUT`) is rolled back, but ePays
     may still create the payment. `payment.epays.unanswered.request` records it in its own cursor
     (it must survive the rollback), and the cron voids the documents' pending payments that no
     transaction holds: an order's by `GET /api/v2/Payments?status=pending&udf2=…`; an invoice's
     (no order) by exact `udf3` and the free-text search `q`, which needs `fromDate`/`toDate`. ePays
     filters and lists `udf3` since 2026-11-16, and the listed value is trusted as `udf2` is. An
     older server ignores the filter, its `q` matches other invoices too, and it lists no `udf3`:
     only payments created around the request are read there
     (`UNANSWERED_REQUEST_CREATION_MARGIN`) and voided if their own `udf3` is the invoice's. Another
     shop on the same API id can number its documents alike, so each payment is read and voided only
     if its `notifyUrl` is the one stored with the request (`_epays_is_own_payment`); in doubt it is
     left to expire. Each request has its own
     random idempotency key (`_epays_get_idempotency_key`): a rolled-back reference, and a
     restored or copied database, would repeat a derived one (409 `IDEMPOTENCY_CONFLICT`). Tests
     for it cannot use Odoo's `assertRaises`, which rolls the separate cursor's write back too.
  6. `_post_process` registers a commit hook, `_epays_close_on_epays`, because `account_payment`
     wraps this override: the accounting payment does not exist yet when it runs. The hook runs in
     its own cursor, as writes after a commit are lost on the committed one, and swallows failures,
     as the request is already committed. A test must call `_run_commit_hooks`: test cursors
     never run them. It acknowledges `done`, `error` and `cancel` payments
     (`POST /api/v2/Payments/{id}/acknowledgement`), except money ePays took that Odoo refused
     (`_epays_is_refused`: `error` with response code `00`, written even if the server sent none),
     left for the merchant in ePays's unacknowledged list. `error` and `cancel` are read from ePays first
     (`_epays_took_no_money`): Odoo's state can lag behind a charge. ePays clears the mark when a
     payment later completes, so a declined payment paid on the same link is notified again. It is
     informational: a failure, e.g. the bare 404 of a server before the endpoint, is only logged.
     Odoo's state and `is_post_processed` prevent double processing.
     With `account_payment` installed, Odoo's `PaymentCommon` stubs its `_post_process`, cutting the
     ePays override out too: `EpaysAccountingTest` tests it for real.
  7. **ePays is the source of truth, not Odoo's `cancel`.** A server without `inFlight` cannot
     refuse a charge once the customer is past its page: a payment voided during 3-D Secure is still
     charged and turns `completed`. A server with it withholds that charge, but one that lost the
     race to a void still completes (`lateCapture`).
     So `_set_canceled` sets `epays_watch_until` (`_epays_get_watch_limit`), which the
     cron reads to, and the return route reads it at any age, as ePays can correct a payment days
     later and resend its notification (`POST /api/v2/Payments/{id}/notify-deliveries`; correct the
     status first, Odoo reads it). Public reads are limited (`const.FETCH_LIMIT`, per process; a
     read counts when it starts, a failed one too, as failed calls are what locks a licence, and a
     read that cannot run hands the transaction back to the cron at any age, `_epays_watch_again`, as
     ePays counts its call as delivered whatever Odoo did). `_epays_owns_payment`: not
     when a newer transaction took the payment over. Only a `done` target moves it
     (`_set_done`/`_set_error` with `cancel` allowed). `_epays_complete` locks the documents'
     transactions, then asks the accounting what is due (`_epays_get_amount_due`: residuals and
     Odoo's paid transactions, not a sum of attempts; a cancelled document is owed nothing). Nothing
     due: refused with response code `00`, noted on the documents, emailed to the company
     (`_epays_alert_merchant`) and left for a refund on ePays. A charge above what is due, or a late
     replaced one that is not what a new payment would charge now, is held (`_epays_hold_payment`,
     `epays_review_needed`): the other attempts are stopped and no new payment is taken until the
     merchant clicks *Allow a New Payment* (an admin, or staff who can edit every document). A refused
     charge is final, released or not: `_epays_complete` stops on `epays_charge_refused`, as its
     `error` state no longer says it was late, and response code `00` alone does not tell: a payment
     ePays declined with it can still be paid on the same link. A second transaction holding the same ePays payment
     (`_epays_get_payment_holders`) is one charge, not a refusal. A done payment voids the other
     attempts no longer needed on its documents (`_epays_void_other_attempts`, declined ones too:
     ePays lets them retry on the same link). `poll_status` and `_get_last` follow the transaction
     that paid, so a customer who paid never waits on, or reads about, a replacement that was
     voided; a refused charge is the exception, shown even when it is the older transaction.
  8. **A payment with the gateway is not voided** (`epays_utils.is_at_bank`: `inFlight`, on a
     server that sends it, also on a declined payment, as ePays lets its customer pay again on the
     link; or pending with a `transactionId`, which stays empty in the BenefitPay wallet). The
     bank's answer can arrive after
     the void and take the money. `_epays_check_replaced_payments` reads the replaced attempts
     before anything is voided, as raising rolls the request back but not a void; the customer is
     asked to wait (`_epays_raise_still_confirming`), and the status page keeps waiting
     (`poll_status`, and the `state_header` template). Only the expiry void and cancelled documents
     void it. A server with `inFlight` refuses such a void with HTTP 409 `PAYMENT_IN_FLIGHT`: nothing
     reads the code, as a refused void always re-reads the payment. `_epays_void_other_attempts`
     runs once, so the cron voids what it left open (`_epays_is_left_open`), and a refused orphan
     keeps its `payment.epays.unanswered.request`. On a server without `inFlight`, a payment voided
     during 3-D Secure has no `transactionId` and cannot be told apart.
- **`models/payment_epays_call_count.py`** — the shop's call budget (S32). The limits above live in
  each Odoo process and are per payment or order; this table is the one count every worker reads:
  the requests sent to ePays in a clock minute, by kind of caller (`const.CALLERS`,
  `const.CALL_BUDGETS`). The caller comes from the context (`const.CALLER_CONTEXT_KEY`), set by the
  cron (`scheduler`) and the admin actions (`merchant`, `_epays_as_merchant`); anything unmarked is
  a `customer`, so no path is left without a limit. Customers and the scheduler each stop at their
  own share, so neither keeps the other from ePays; the merchant is counted and never refused.
  `_epays_has_budget` is asked once before a start, a public read (`_epays_may_read_payment`) or a
  payment of the cron, which then stores its position as when its time is over. A call is counted
  in its own cursor: the request can roll back, and must not hold the row while ePays answers. A
  count that cannot be read or written lets the call through.
- **Currency**: ePays only charges `BHD` (`const.CHARGE_CURRENCY`); other currencies are converted
  with Odoo rates at initiation and the conversion recorded on the transaction.
- **Payment methods** (`data/payment_method_data.xml`, `models/payment_method.py`): one generic
  "ePays" method (customer picks on the ePays page, with brand icons) plus individual methods
  (card, Benefit, BenefitPay, Apple Pay, …) that send the gateway's v2 `subscriptionId` to open it
  directly; these are only offered when a matching active synced gateway exists. Gateway
  template → method code is `const.GATEWAY_TEMPLATE_PAYMENT_METHOD_CODES`: a gateway type id is not
  the same on every server (Samsung Pay is 8 or 9), so it only counts without a template.
- **Controllers** (`controllers/main.py`): the return route, and a `PaymentPostProcessing`
  override that sends failed/cancelled shop payments back to `/shop/payment?epays_failed=1`, where
  `static/src/js/payment_form.js` fetches the reason from `/payment/epays/failure`. The JS also hides
  Apple Pay on browsers without `ApplePaySession`.
- **Multi-company**: gateways and unanswered requests follow their provider's company
  (`security/ir_rules.xml`); one ePays provider per company, created on install and for new companies
  (`res_company.py`, `_epays_ensure_provider_per_company`).
- `const.py` holds all tunables and protocol constants; `utils.py` holds `EpaysApiError` and pure
  helpers, among them the mismatch and API failure checks. Customer messages are in
  `_epays_compose_customer_message`, except the generic one of a failed call.

## Rules that are easy to break

- **ePays renames v2 fields.** On 2026-10-18 `gatewayId`/`merchantGateway` became `subscriptionId`,
  the gateway type `gatewayId` became `gatewayTypeId`, `paidAt` became `completedAt`, and statuses
  went snake case. Servers update at different times, so read new and old names with
  `epays_utils.get_first(data, new, old)` in `utils.py`, the only place that knows ePays's field names
  (`read_payment`, `read_gateway`), send both in requests (ePays ignores unknown fields), and
  compare statuses case-insensitively. ePays ignores unknown request fields silently: a rename
  breaks features without an error, so check eCore's DTOs when it changes.

- **Do not add stored fields to `payment.provider`.** A new column makes *Apps > Upgrade* fail on
  databases that lack it (Odoo recomputes provider colour, reading every column, before the upgrade
  adds it). Use a system parameter (like `const.SERVER_IP_PARAM`) or an addon model.
  `test_the_addon_adds_no_new_column_to_payment_provider` guards this.
  `migrations/18.0.1.0.3/pre-migrate.py` is how the one such column was moved to a parameter and
  dropped.
- **A master key is refused over plain HTTP** (`_epays_check_secret_transport`). The request's own
  scheme decides; `X-Forwarded-Proto` counts only with `proxy_mode`, as anyone can send the header.
- **Master keys never reach the browser**: reads return `const.SECRET_MASK`, writing the mask back
  keeps the stored value, and `_read_format` / `_search` / `_read_group` / `_export_rows` overrides refuse secret
  fields. Keep secrets out of logs (`_redact`).
- **Master keys are encrypted in their columns** (`const.SECRET_PREFIX`, `_epays_clean_credentials`):
  read them with `_epays_read_secret`, never as field values. The key is `epays_encryption_key` in
  `odoo.conf` or `EPAYS_ENCRYPTION_KEY`, else `database.secret`. An unreadable key is no key: it must
  not fall back on another one, and no key material at all is an error (`_epays_encrypt_secret`), never
  a key derived from an empty value. A key without the prefix was written by SQL: it is used, the
  form warns, and the cron encrypts it (`_epays_encrypt_clear_secrets`).
- **The production pair goes to the production server only** (`_epays_get_credentials`): Sandbox and
  Localhost use the sandbox pair alone, with no fallback, and nothing copies the production pair
  there: without its pair a mode is not offered, and the form says why. `migrations/18.0.1.0.14`
  only logs the providers concerned.
- **The merchant domain never comes from a request.** `_epays_get_merchant_domain` returns the
  configured one or nothing. `migrations/18.0.1.0.14` filled it in, for providers in use without
  one, with the domain of their last payment that ePays accepted.
- **Log nothing from a public request before it is validated** (`epays_utils.is_payment_id`), and
  validate a URL from ePays with `epays_utils.get_https_host`, which refuses what a browser reads
  differently from `urlsplit`.
- Test + Localhost + Published is refused by a constraint; Localhost mode is for a local ePays API.
- Bump `version` in `__manifest__.py` for any release installed databases must pick up, and put data
  changes for existing databases in `payment_epays/migrations/<version>/`; migrations only undo
  values the addon set itself and keep what an administrator chose (see `18.0.1.0.1`).
- `data/neutralize.sql` runs on neutralised (staging) databases: it clears master keys, moves
  providers off production and deletes the server-IP parameter. A new secret or server-specific
  value must be added there (`test_neutralize_clears_the_keys`).
- Match the existing style: files start with the `# Part of ePays Payment Provider…` header;
  docstrings in Odoo's `""" … """` style with `:param:` / `:return:`; comments explain *why*.

## Parity with the WooCommerce plugin

This addon and `epays-woocommerce` are one integration on two platforms. A change to shared payment logic
is made in both, with a test named after its scenario in both. Refunds are out of scope for both.

| # | Scenario | Expected in both |
|---|---|---|
| S1 | Retry while the current payment is at the bank and its link is live | Its link is reused if nothing changed and at least 5 minutes are left; otherwise not voided, no new payment, "still being confirmed" |
| S2 | Retry while a replaced payment is at the bank | Same, and nothing is voided first |
| S3 | Retry when a replaced payment has completed | No new payment; the order is settled |
| S4 | Retry after a decline | Declined link voided before the new payment |
| S5 | Retry with under 5 minutes left on the link | Old link voided, new payment created |
| S6 | Void refused on retry | Re-read; no second payment unless it turned out paid |
| S7 | Another payment settles the order | Other attempts voided, except any at the bank; the scheduler voids what stays open, until the watch ends |
| S8 | Order or document cancelled with an open link | Link voided on ePays, even at the bank |
| S9 | Replaced payment watched by the scheduler | Until `max(link expiry + 30 min, replaced + 2 h)`; `max(link expiry, replaced) + 3 days` at the bank, also when found there later or still there after the watch |
| S10 | Callback for a replaced payment | Read at any age; a read that is limited, fails or cannot be applied goes back to the scheduler |
| S11 | Late charge that matches what is due now | Order paid with it; other payment voided |
| S12 | Late charge that does not match what is due now | Nothing recorded, other attempts stopped, new payments blocked until released; merchant told by note, log and email; customer told |
| S13 | Second charge on a paid order | Nothing recorded; merchant told by note, log and email; customer told |
| S14 | Current payment mismatch | Not paid, customer told to contact the shop, merchant told by note, log and email, new payments blocked until released |
| S15 | Order total changed after the payment was created | Compared in fils at the stored rate. A charge above what is due is refused as in S12 |
| S16 | Acknowledgement | Completed, and declined, cancelled or voided with no money taken: acknowledged. Refused, refunded, or voided after the gateway approved the money: not |
| S17 | Public routes | At most 5 ePays reads a minute per payment attempt, and 5 payment starts a minute per order; no new payment while 10 replaced ones can still be paid; the scheduler and admin action are exempt; malformed ids rejected without a lookup |
| S18 | Waiting page | Each poll reads ePays within the limit; a customer whose replaced payment is at the bank keeps waiting |
| S19 | Admin status check | Reads the current and all replaced payments, at any age |
| S20 | Request content | Same fields; `lineItems` only when they add up to the fils; description "Order N" in the payment language |
| S21 | Master key handling | Encrypted with prefix `epays1:`; refused over plain HTTP; an unreadable key warns the admin and never falls back to another key; the production pair is sent to the production server only: Sandbox and Localhost use the Sandbox pair, and without it the gateway is not offered and the settings say why; an empty encryption key is no key |
| S22 | Admin warnings | Unreadable key, a key stored without encryption, an encryption key under 32 characters, Sandbox or Localhost mode without the Sandbox pair, sandbox shown to customers, no exchange rate, rates over 7 days old |
| S23 | Gateway sync | Follows `nextCursor`, up to 10 pages |
| S24 | Void refused while the customer may be paying | Not reported as a connection failure, no second payment, void retried once ePays allows it |
| S25 | Merchant releases a refused payment | Answers that refusal only: a later one holds again, and other payments are still read before a new one. Not offered when the document expects nothing |
| S26 | Declined payment paid again on its link | Not reported as declined while at the bank; the customer waits; it is not replaced |
| S27 | Completed payment on a refunded order | Reported, not confirmed |
| S28 | What the merchant is told | In the site's language, whoever triggered the read |
| S29 | Completed payment that cannot be applied | Read again; the merchant is told once, by note, log and email |
| S30 | Scheduled read that fails | Payment stays watched, for at most 3 days after the first failure; a good read resets that; other payments are still read |
| S31 | Completed payment of another environment than Production, in Production mode | Not paid; handled as S14 |
| S32 | Shop-wide call budget | Every request to ePays is counted per clock minute in one record all workers share, by kind of caller. Customers' requests stop at 150 calls: a payment start is refused before any call ("Too many payments are being made right now. Please try again in a minute."), a read on the return route or waiting page goes back to the scheduler as a limited one does (S10). The scheduler stops its run at 90 calls and goes on at the next one. The merchant's own actions are counted, never refused |

**The one intentional difference in logic:** a late charge on a cancelled order. WooCommerce restores
the order; Odoo refuses the charge and leaves a refund, as reopening a cancelled Odoo order can have
undone pickings and invoices.

**Platform differences, same intent:**

- S3: Odoo settles on the next cron run, as raising rolls the request back and a second cursor can
  deadlock. S8: Odoo voids on the next cron run, as it depends on `payment` alone: within 15
  minutes, or 20 for a payment under 5 minutes old (`CRON_MIN_AGE`).
- S15 below what is due: Odoo keeps a partial payment, unconfirmed; WooCommerce has none and holds the
  order. Only a late payment can be told apart from an intended partial one.
- S12, S14: WooCommerce holds an order with On hold or Failed and the *Allow a new ePays payment*
  action; Odoo has no such state, so `epays_review_needed` and *Allow a New Payment* do it.
- S17: the limit is per transaction and per Odoo process; WooCommerce shares one limit between
  an order's attempts and its workers, and is the stricter. A limited read goes back to the
  scheduler in both. Starts are counted per documents (`udf2`/`udf3`) and per Odoo process.
- S24: WooCommerce tells a customer back from a replaced payment that no money was taken, on the
  order-pay page. Odoo's session follows the replacement, so that customer never reads it there.
- S21: WooCommerce always has key material (the site's salts), so it ignores an empty encryption
  key and warns; Odoo has none without `epays_encryption_key` or `database.secret`, and then
  refuses to store a master key.
- S22, a master key stored without encryption: Odoo uses it until the scheduled check has
  encrypted it; WooCommerce does not use it until then (within 15 minutes, or at once when the
  settings are saved).
- S32: Odoo counts in a table written in its own short transaction, WooCommerce in one option row.
  Odoo voids a cancelled order's link in its scheduler (S8): first in each run, counted in the
  scheduler's 90 calls and never held back by them; WooCommerce's cancellation voids at once and
  is never refused. A start refused by the budget counts towards the order's 5 starts a minute in
  Odoo, not in WooCommerce.
- S21: WooCommerce asks WordPress whether the request is HTTPS (`is_ssl`); Odoo asks the request,
  and takes a proxy's `X-Forwarded-Proto` only with `proxy_mode`.
- S25: Odoo also hides the release on paid documents, as they expect no payment.
- Return route: WooCommerce's redirect carries the order key, so it needs a token of the attempt in
  notifyUrl; Odoo's status page shows the payment of the caller's own session only, and needs none.
- S27: Odoo has no refunded order, so the accounting decides. A refunded invoice owes nothing; an
  order paid outside any transaction whose invoice was reversed is due again, as a reversal can also
  correct an invoice.
- S28: Odoo uses the company's language, as it has no site locale.
- WooCommerce only: retiring the links of the customer's other orders (Odoo keeps one cart order),
  one at the bank included;
  credentials in `wp-config.php` (Odoo providers are per company); the Localhost redirect exception;
  Classic and Blocks; multi-currency adapters; the privacy eraser; the hold-stock guard; a
  cancelled order's thank-you text (Odoo's status page shows the payment as cancelled).
- Odoo only: the merchant domain as a required setting (several websites; WooCommerce uses the
  site's own address); multi-document `udf2`/`udf3`;
  orphan cleanup of invoices paid without order (by `udf3`, also through ePays's text search);
  multi-company; neutralize.
