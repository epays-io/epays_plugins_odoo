# Changelog

Each version is for Odoo 18.0. Update notes are in [README.md](README.md#version-history).

## 18.0.1.0.13

- *Sync from ePays* finds Samsung Pay on every ePays server. Each server numbered this gateway type
  itself: 9 on one, 8 on another, such as the sandbox. The addon took 8 for an integration and skipped
  it, so the separate Samsung Pay option never appeared at checkout; the ePays page still offered it.
  Gateways are now told by the template ePays lists (`SAMSUNG_PAY`), and integrations by their class
  (Zoho, Odoo). The type number only counts for a gateway listed without them. Click *Sync from
  ePays* once after the update.

## 18.0.1.0.12

- The scheduled check reads every open payment, also in a shop with more than one run can read. Odoo
  stops a scheduled job after 120 seconds by default, its worker's wait for work included, which
  leaves about 50, and each run started over with the newest payment. When there were many, or ePays
  was slow, the oldest were never read, orphans of timed-out requests were not voided, and the check
  post-processed no finished payment. It now reads the oldest first, stops in time by itself, and a
  follow-up run goes on a minute later where it stopped. Its other two steps have their own time in
  every run.

## 18.0.1.0.11

- The scheduled check no longer voids the payments of another shop. After a payment request timed
  out, it voided every pending ePays payment with that order or invoice number that no transaction
  held. Another shop on the same API id, e.g. a copy of the site on the same keys, can have the same
  number: its customer's open payment was voided too. A payment is now voided only if it was created
  with the return address the request sent. On an ePays server before 2026-11-11, which does not
  report that address, such a payment is left to expire unpaid.
  Two databases with the same address and the same keys still cannot be told apart.

## 18.0.1.0.10

- Each payment request sends a new random `Idempotency-Key`. ePays keeps a key for 24 hours and
  refuses it, with 409 `IDEMPOTENCY_CONFLICT`, on a request with other fields. 18.0.1.0.3 built the
  key from the transaction reference, which comes back after a request that timed out: ePays then
  refused every click on that order for 24 hours, and the customer could not pay. 18.0.1.0.4 to
  18.0.1.0.9 added the transaction id, which a restored backup or a copied database still repeats.

## 18.0.1.0.9

- A payment ePays creates after Odoo stopped waiting for its answer is now voided for an invoice
  paid without sales order too, not only for an order. An ePays server of 2026-11-16 or later
  filters and lists payments by `udf3`, as by `udf2`. On an older one the invoice is found by
  ePays's free-text search, and each payment created around the request is read to confirm it is
  the invoice's before it is voided.

## 18.0.1.0.8

Fixes from the audit against `PLUGIN_CHECKLIST.md`.

Payment logic:

- A held or refused charge is never recorded afterwards, also after *Allow a New Payment*. Before, the
  next read could record a held charge below what was due. `epays_charge_refused` records the refusal,
  as response code `00` alone also fits a payment ePays declined, which can still be paid on its link.
- Requests paying the same documents wait for each other, so two first clicks cannot create two
  payable links.
- Failed ePays reads count towards the limit of 5 a minute on public routes.
- A payment ePays reports as cancelled or failed with response code `00` is not acknowledged.
- A replaced payment last seen at the bank holds up a retry even after its link expired.
- The at-bank state is recorded at every read.
- A retry in another language opens a new page on a server that does not report the language.
- An order line that does not divide by its quantity loses its quantity alone, not all lines.

Security and privacy:

- Exports refuse the master keys, also through a related record. Before, they returned the stored
  ciphertext.
- ePays is not offered at checkout without credentials the mode can use, such as an unreadable key.
- The payment link, full error responses and the notification data no longer reach the log above
  DEBUG level.
- A return URL must name a known environment, or it is refused without a lookup. Every public
  version has named it, so only payments from before 18.0.1.0.3 are affected.

Customers and staff:

- The ePays page follows the website's language on every route. Before, a logged-in contact's own
  language won on the payment and portal routes, so an Arabic contact on the English website got an
  Arabic page.
- A void ePays refuses is no longer reported to the customer as a connection failure.
- Staff who can edit every document on a transaction can use *Allow a New Payment*, not only
  administrators.
- The transaction shows the page language, the exchange rate source, and whether a charge was refused
  or needs a review.

Code:

- `utils.py` is the only place that reads ePays field names, so a rename changes one file.

## 18.0.1.0.7

- One payment logic with the WooCommerce plugin: reads every live attempt before voiding, holds a
  document whose charge does not fit it until the merchant allows a new payment, and watches replaced
  payments on the schedule both integrations share.
- Master keys encrypted in the database (`epays1:`), with an optional key of your own, and refused over
  plain HTTP.
- Warnings on the provider form: unreadable key, sandbox shown to customers, no exchange rate, rates
  over 7 days old.
- A late charge on a document's own payment is checked against what it charged, not against today's
  rate.

## 18.0.1.0.6

- Finished payments are acknowledged on ePays: completed, declined and cancelled, but not money ePays
  took that Odoo refused.
- ePays is the source of truth: a payment Odoo voided that ePays charged anyway completes the order
  or is refused, and a corrected payment is read at any age.

## 18.0.1.0.5

- Works with both the old and the renamed ePays v2 API.

## 18.0.1.0.4

- Messages in the language the customer paid in.

## 18.0.1.0.3

- First public version.
- This server's IP address is stored as a system parameter, which fixes *Upgrade* from the browser.

## 18.0.1.0.2

- *Find this server's IP address*, and an ePays provider in every company.

## 18.0.1.0.1

- Payments in other currencies converted to BHD, and master keys never sent to the browser.

## 18.0.1.0.0

- First version.
