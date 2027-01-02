# ePays integration checklist

What every ePays integration must meet before it goes live, whether it is a plugin for a shop platform
or a custom integration for one site. "Plugin" below means either, unless the table in *What applies to
you* says otherwise.

This checklist says **what must be true**. [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) says **how**,
with the API calls, parameters and curl commands. Read the guide first.

## How to use it

1. Copy this file into your repository at the start of the work.
2. Use *What applies to you* below to mark what you can skip.
3. Answer [Part 1](#part-1-decide-before-coding) before writing any code.
4. Copy the values in [Part 2](#part-2-fixed-values) as they are. Do not tune them.
5. Tick an item only when it is done and tested. Mark an item that cannot apply as `N/A`, with the
   reason.
6. You are finished when every box is ticked or `N/A`, and [Part 5](#part-5-acceptance-contract) has a
   test name in every row. An empty row means unfinished.

`S1` to `S30` are the acceptance scenarios in Part 5. An item marked `(S4)` is tested by scenario S4.

## What applies to you

| Section | Plugin | Custom integration for one site |
|---|---|---|
| Part 1 | All | All, answered for your site. Skip the marketplace item |
| Part 2 | All | All |
| 3.1 Project structure | All | Recommended |
| 3.2 Admin configuration | All | Settings can live in server configuration. Test the connection with curl. Skip the IP button |
| 3.3 Master keys | All | All, but a secret manager or protected environment variable can replace the `epays1:` format |
| 3.4 to 3.11 Payment logic | All | All. These protect the money |
| 3.12 to 3.15 Checkout, language, currency, gateways | All | What your site offers. A BHD-only site skips conversion, and a site that offers only the generic method skips gateway sync |
| 3.16 Merchant tools | All | All, but they can be an internal tool or script |
| 3.17 Data lifecycle | All | Skip upgrades and uninstall. Staging and privacy apply |
| Part 4 | All | All, except the marketplace check |
| Part 5 | All | All. Mark S21 and S22 `N/A` only where the rows above allow it |
| Part 6 | All | Skip the marketplace listing and the published package check |

## Reference code

This checklist comes from the two existing integrations. Read their code when an item is unclear, but
follow this checklist where they differ from it.

| Integration | Repository | Version | State on 2026-12-31 |
|---|---|---|---|
| Odoo 18 addon | `epays-io/epays_plugins_odoo` | 18.0.1.0.13 | On `18.0`, the branch the Odoo Apps Store scans |
| WooCommerce plugin | `epays-io/epays_plugins_woocommerce` | 1.0.3 | On `master`, not on WordPress.org |

| Topic | Odoo (`payment_epays/`) | WooCommerce (`src/`) |
|---|---|---|
| Fixed values | `const.py` | `Constants.php` |
| HTTP client | `models/payment_provider.py` | `Api/Client.php` |
| Creating a payment | `models/payment_transaction.py` | `Payment/Checkout.php`, `Api/PaymentRequest.php` |
| Order lines | `utils.py` | `Payment/OrderSummary.php` |
| Callback | `controllers/main.py` | `Http/ReturnController.php` |
| Applying a result | `models/payment_transaction.py` | `Payment/ResultApplier.php` |
| Late charges | `models/payment_transaction.py` | `Payment/LateCharges.php` |
| Scheduled job | `data/ir_cron.xml`, `models/payment_transaction.py` | `Scheduler/Jobs.php` |
| Encrypting keys | `utils.py` | `Settings/SecretStore.php` |
| Test scenarios | `tests/` | `tests/` at the repository root |

### Known gaps in the existing integrations

On 2027-01-01. The first nine rows come from a security review of the Odoo addon (18.0.1.0.13) that day. Odoo 18.0.1.0.14 fixes them. Three are shared with WooCommerce: 1.0.4 fixes two, and still falls back on the production pair in Sandbox mode, which the decision of 2027-01-01 ends for both: never a fallback. The rows after them were fixed earlier. All are kept as lessons. The first five rows come from a second review the same day. Their decisions were taken that day: one budget of ePays calls per shop (S32), a required Merchant Domain in Odoo, and a token of the attempt on WooCommerce's return route. Odoo 18.0.1.0.14 has its two and the row on the environment, as the two rows after it; WooCommerce's are in work. Each has an item in the section named:

| Integration | Gap | Effect | Fixed in |
|---|---|---|---|
| Odoo 18.0.1.0.14. WooCommerce 1.0.4 shares one limit between an order's attempts and its workers, and was not checked for this | The limits on the public routes are per payment and per order, and in Odoo per process: nothing caps what all public requests together make the shop ask ePays (section 3.6) | A visitor with many unfinished payments of their own can have each read 5 times a minute: 60 of them, or 15 on four workers, reach the 300 reads a minute of ePays's default, and other customers then read a connection error. No money is at risk. From reading the code, not run | Odoo 18.0.1.0.14: one budget per shop, with a share for customers and one for the scheduler (S32). WooCommerce: in work |
| Odoo 18.0.1.0.14 | Without a Merchant Domain, the domain and the return address sent follow the request's host (section 3.5) | Only ePays's licence check refuses another host name. Taking the configured address instead would break a shop whose `web.base.url` is stale, so it is a decision | Odoo 18.0.1.0.14: the Merchant Domain is required, and is the configured one only. The update fills it in with the domain of the provider's last accepted payment |
| WooCommerce up to 1.0.4. Odoo is not affected: its return route keeps no session, and the status page shows the payment of the caller's own session only | A payment id is nine random digits (ePays draws it from 9e8 values), and the return route sends whoever presents a stored one to the order's pages (section 3.6). The docs called the id a secret because it is not sequential | A script that guesses ids reaches an order's page about once in 9e8 / (payment ids the shop holds) requests. Found by a second review on 2027-01-01, from the code | Open |
| Odoo up to 18.0.1.0.13, WooCommerce up to 1.0.4 | A payment completes its order in the environment it was created in, whatever the mode is now (section 3.7) | After a switch from Sandbox to Production, a sandbox link created before still confirms its order with a test payment until it expires. Only for orders started while the sandbox was offered to customers, which the settings page warns about (S22) | Odoo 18.0.1.0.14 (S31). WooCommerce: in work |
| Odoo up to 18.0.1.0.13 | A request left for ePays with an empty master key when a pair was half filled or a key could no longer be read (section 3.2): from the checkout called directly, the return route and the scheduler | ePays refused each one. It does not count a missing key towards its lockout today | 18.0.1.0.14 |
| Odoo up to 18.0.1.0.13 | The return route found a payment by a column without an index (section 3.6) | Every call, also for an id nobody holds, read the whole table of transactions | 18.0.1.0.14 |
| Odoo up to 18.0.1.0.13 | Odoo's own payment module writes the values of a redirect form to the log at INFO on every Pay click: the ePays page URL and its token (section 3.5). The addon masks the URL in its own log lines only | Whoever can read the server log can open a customer's payment page while its link is live. Reproduced on Odoo 18.0 on 2027-01-01 | 18.0.1.0.14 |
| Odoo up to 18.0.1.0.13. WooCommerce 1.0.3 has the same steps, and was not run | Starting a payment is not limited (section 3.6), and each retry reads every replaced payment whose link is still open (section 3.8). ePays counts calls by the shop server's address: 300 reads a minute in its default settings | A script with one cart that changes something on each click, e.g. the language, makes click N read N−1 payments. It can use up the calls ePays allows the whole shop, so that other customers read a connection error, keep a worker busy for the length of the reads, and leave each attempt to the scheduler for 2 hours. No money is at risk. Reproduced on Odoo 18.0: 12 clicks made 0 to 11 reads | Odoo 18.0.1.0.14, WooCommerce 1.0.4 |
| Odoo up to 18.0.1.0.13, WooCommerce up to 1.0.3 | The payment page URL is checked with the language's URL parser, which a browser does not follow (section 3.5): `https://evil.example\@api.epays.io/` has the host `api.epays.io` for Python's `urlsplit` and PHP's `parse_url`, and `evil.example` for a browser | If ePays, or whoever answers for it, ever returns such a URL, the customer is sent to another site. It takes a wrong answer over verified HTTPS: a second line of defence that does not hold, not a way in. Reproduced on Odoo 18.0 and PHP 8.2 | Odoo 18.0.1.0.14, WooCommerce 1.0.4 |
| Odoo up to 18.0.1.0.13 | With Odoo's website installed, `notifyUrl`, `merchantUrl` and, when no Merchant Domain is set, the merchant domain come from the request's `Host` header (section 3.5). Odoo answers any host name its proxy lets through | A payment started through another host name returns its customer, and ePays's notification, to that host: the shop then hears of the result from the scheduler only. Only who starts the payment can do it, e.g. through a look-alike domain pointed at the shop. Without a Merchant Domain ePays refuses the request (`X002`), which it does not count towards its lockout | 18.0.1.0.14 |
| Odoo up to 18.0.1.0.13 | The return route logs the `paymentId` it received before checking its format (section 3.6) | A line break in it writes a false line in the server log, of up to 64 characters. Reproduced on Odoo 18.0 | 18.0.1.0.14 |
| Odoo up to 18.0.1.0.13. The rule is section 3.2's, so WooCommerce too, not checked | Outside Production, without a complete sandbox pair, the production API ID and master key are sent to the sandbox server, or in Localhost mode to whatever answers on `localhost:7124` with a certificate the server trusts | By design so far, and the end-to-end shops rely on it. The production key reaches a server less protected than production | Odoo 18.0.1.0.14: Sandbox and Localhost require the sandbox pair, and the update copies the production pair where it was used. WooCommerce 1.0.4: Localhost only; Sandbox mode still falls back on the production pair, to be decided |
| Odoo up to 18.0.1.0.13 | The encryption key is one SHA-256 of the configured value (section 3.3), and the docs do not ask for a random one. Without `database.secret` it is derived from a fixed text | A short `epays_encryption_key` can be guessed from a stolen database, which is what it is there to protect. Odoo creates `database.secret` itself, so the fixed key needs a damaged database | 18.0.1.0.14: no key material is refused, and the docs ask for 32 random characters. The key is still hashed once |
| Odoo up to 18.0.1.0.13 | `payment.epays.unanswered.request` has no company rule, unlike the gateways (section 3.17) | An administrator limited to one company can read another company's order references, domain and return address over RPC. There is no screen for it | 18.0.1.0.14 |
| Odoo up to 18.0.1.0.13 | CI runs with the repository's default token, and its actions and images are pinned by tag (Part 4) | A changed action would run with more rights than a test needs, on the branch the store publishes | 18.0.1.0.14: read-only token, actions by commit, gitleaks by digest. The `odoo` and `postgres` images follow their tag (Part 4) |
| Odoo 18.0.1.0.3 | The `Idempotency-Key` was built from the transaction reference, which returns after a rollback | After a payment request timed out, ePays refused every click on that order with 409 `IDEMPOTENCY_CONFLICT` for 24 hours. Seen on a live shop. Shops on 18.0.1.0.3 must upgrade | 18.0.1.0.4 (transaction id in the key), and 18.0.1.0.10 (random key) |
| WooCommerce up to 1.0.1 | The key was built from `home_url`, the order id and the attempt counter (section 3.5) | A site restored from a backup, or a copy keeping the live URL and keys, can repeat a key the original sent in the last 24 hours, and gets 409 on that click. Seen on a rebuilt test shop that reused its address and order numbers, not on a live shop | 1.0.2: a random key |
| Odoo up to 18.0.1.0.10, WooCommerce 1.0.0 | The orphan cleanup took every pending payment with the order's reference (`udf2`) that no attempt of this shop held (section 3.5) | Two shops on one API id with the same order number: each voided the other's pending payments. Seen in the end-to-end run of 2026-11-23, where one test shop voided the other's orphan. A payment a customer was about to make would have been voided too, unless they were already at the bank. A neutralised Odoo copy is safe: its keys are cleared | Odoo 18.0.1.0.11 and WooCommerce 1.0.1: the payment's `notifyUrl` must be the one the request sent. Two limits remain: on an ePays server before 2026-11-11, which does not report it, an orphan is left to expire; and two shops with the same address and keys cannot be told apart |
| Odoo up to 18.0.1.0.11, WooCommerce 1.0.0 | The scheduler could leave the same payments out of every run (section 3.10). WooCommerce read only the newest 100 orders. Odoo read newest first until Odoo stopped the job, by default after 120 seconds, its worker's wait included, and then started over | In a shop with many open payments, or with a slow ePays, an older payment could wait to be confirmed, or to have its link voided. On Odoo the orphan cleanup and post-processing were left out too. Reproduced on an Odoo test server: with 80 open payments and an ePays that takes 1 second, the oldest 23 were never read in three runs. Not seen on a live shop | WooCommerce 1.0.1 and Odoo 18.0.1.0.12: oldest first, and a follow-up run goes on where the last one stopped |
| WooCommerce up to 1.0.1 | A scheduler run stopped at 100 orders of each list, but not at a time (section 3.10) | With a slow ePays the server could cut a run off: the later lists and the orphan cleanup were left out of that run, or of every run while ePays stayed slow. Reproduced on a WordPress test site whose runs are killed after 60 seconds: with 80 open payments and an ePays that takes 1 second, two runs read 59 and voided no orphan. Not seen on a live shop | 1.0.2: a run stops after about 20 seconds, shared between its lists |
| Odoo up to 18.0.1.0.12, WooCommerce up to 1.0.2 | The sync knew Samsung Pay by gateway type 9 and took 8 for an integration (section 3.15). ePays numbered that type on each server itself: it is 8 on the sandbox | The sync drops Samsung Pay on such a server, so its separate option never appears at checkout. The ePays page still offers it. Seen in the sandbox's gateway list on 2026-12-31, not on a live shop | Odoo 18.0.1.0.13 and WooCommerce 1.0.3: by `gatewayTemplate` |
| WooCommerce 1.0.0 | An order converted by CURCY was offered ePays and then refused, as CURCY 2.2.25 records no rate on the order (section 3.14) | Customers paying in another currency through CURCY could not pay | 1.0.1: its current rate is used when the payment is created |
| WooCommerce 1.0.0 | A request arriving while the plugin was deactivated could schedule its background job again (section 3.17) | A job left behind for a plugin that is off | 1.0.1 |
| WooCommerce 1.0.0 | The settings page's button messages were not in Arabic: the translation file had a name WordPress does not look for (section 3.13) | English messages on an Arabic admin | 1.0.1 |
| WooCommerce 1.0.0 | The readme stated an older WordPress as tested, so the marketplace's check failed once a new one was out (Part 4) | WordPress.org hides such a plugin from its search | 1.0.1 |

## Terms

| Term | Meaning |
|---|---|
| **Document** | What is being paid: an order, or an invoice. The guide says "order" |
| **Attempt** | One ePays payment created for a document. A document can have several |
| **Link** | The ePays page URL of an attempt. It has an expiry |
| **Void** | Closing a payment on ePays, so that it can no longer be paid |
| **Replaced attempt** | An earlier attempt the document stopped using. It is not over: see section 3.9 |
| **Watching** | Reading a replaced attempt on a schedule, as it can still be charged: see section 3.9 |
| **At the bank** | The customer's money may be moving: see section 3.7 |
| **Mismatch** | The amount, currency or references ePays reports differ from what was stored |
| **Held** | The document takes no payment until the merchant releases it: see section 3.9 |
| **Refused charge** | Money ePays took that the shop did not record |
| **Orphan** | A payment ePays created after the shop's request timed out, which no attempt holds |
| **Scheduler** | A task your system runs every 15 minutes: see section 3.10 |
| **Acknowledge** | Tell ePays the shop has dealt with a payment: see section 3.11 |
| **Fils** | One thousandth of a Bahraini dinar (BHD) |

---

## Part 1: Decide before coding

Answer each question for your platform or site, and record it in your developer guide. These answers
are where integrations may differ. The payment logic is not.

| Decision | Why it matters | Odoo | WooCommerce | Your answer |
|---|---|---|---|---|
| Where does each payment record live? | Replaced ones must be kept | One record per attempt | Order data, with a list of replaced payments | |
| Which state means held? | No new payment until released | None, so a review flag and a release button | On hold or Failed, and a release action | |
| Is reopening a cancelled order safe? | Decides a late charge on one | No: **refuse the charge** | Yes: **restore the order** | |
| Do you have partial payments? | Decides a charge below what is due | Yes: stays partial | No: held | |
| Can you hook an order's cancellation? | Otherwise the scheduler voids its link | No: scheduler | Yes: at once | |
| Does a changed cart keep its order? | If not, retire the other orders' links too | Keeps it | New order | |
| Does an error roll the request back? | A timeout record must survive it | Yes: own transaction | No | |
| What stops two requests paying one order? | Needed for every payment step | Database row locks | A named lock | |
| Where is the read limit counted? | Shared is stricter | Per process | Shared cache | |
| Where are keys kept, and with what cipher? | Keys must be encrypted at rest | Database, Fernet | Database or config file, libsodium | |
| Where does the exchange rate come from? | ePays charges only in BHD | Platform rates | Currency plugins or manual rates | |
| How do you know the customer's language? | Sets the ePays page language | Website language | The page's `lang`, posted by a script | |
| Is one install one licence? | Sets where credentials live | No: per company | Yes | |
| What protects a staging copy? | It must not take real money | Clears the keys | Shows a warning | |

- [ ] Every decision above is answered, in the *Your answer* column.
- [ ] Plugin only: the platform's marketplace rules are read: licence, review process, listing assets,
      external service disclosure, banned practices.
- [ ] The minimum platform and language versions are chosen.

---

## Part 2: Fixed values

Keep these in one constants file, with a comment explaining why for each tunable. The guide explains
how each one is used.

### API

| Item | Value |
|---|---|
| Production | `https://api.epays.io` |
| Sandbox | `https://testapi.epays.io` |
| Localhost, development only | `https://localhost:7124` |
| Envelope | `{status, data, error}`; `status` of `ERROR` is a failure even on HTTP 200 |
| Auth headers | `X-Api-Id`, `X-Api-Master-Key`, `X-Merchant-Domain` |
| Other headers | `Accept: application/json`, `User-Agent`, `Content-Type` with a body, `Idempotency-Key` on create |

| Call | Used for |
|---|---|
| `POST /api/v2/Payments` | Create a payment. Answers `paymentId` and `redirect` |
| `GET /api/v2/Payments/{id}` | Read a payment |
| `GET /api/v2/Payments?limit=1` | Test connection |
| `GET /api/v2/Payments?status=pending&udf2=…&limit=100` | Find orphans |
| `DELETE /api/v2/Payments/{id}` | Void. Answers 409 `PAYMENT_IN_FLIGHT` while the customer may be paying |
| `POST /api/v2/Payments/{id}/acknowledgement` | Mark as processed. Older servers answer 404 |
| `GET /api/v2/gateways?limit=100&cursor=…` | Sync gateways, following `nextCursor` |

### Limits and timing

| Item | Value |
|---|---|
| Request timeout | 10 s |
| Create-payment timeout | 30 s. The platform's process limit must outlive it (WooCommerce sets 90 s) |
| Acknowledgement timeout | 5 s |
| Default link validity | 60 min |
| `expiryDate` | `YYYY-MM-DDTHH:MM:SS` in Bahrain time (UTC+3, no daylight saving), no offset |
| Timestamps without an offset | Bahrain time |
| Reuse a link only with at least | 5 min left |
| Scheduler interval | 15 min |
| Scheduler picks attempts aged | 5 min to 3 days |
| Void grace after link expiry | 30 min |
| Late-charge window | 2 h |
| Unanswered request | Cleaned up from 2 min, given up after 1 day |
| Public reads | 5 per 60 s |
| Payment starts | 5 per 60 s per order |
| Replaced payments that can still be paid, before a new one is refused | 10 |
| Payment id format | `^[A-Za-z0-9_-]{1,64}$` |
| `Idempotency-Key` | `^[A-Za-z0-9_-]{1,64}$`, kept by ePays for 24 h per API id |
| `description`, line texts, `udf2`, `udf3` | 255 characters |
| Reference list | Joined with `, `, cut at a whole reference, ending in `…` |
| Exchange rate is stale after | 7 days |
| Gateway sync | Up to 10 pages of 100 |
| Charge currency | `BHD`, 3 decimals |
| Approved response code | `00` |
| Secret mask | `********` |
| Encrypted secret prefix | `epays1:` |

### Status mapping

Compare after trimming and ignoring case. Read `status`, then `result` when it is empty. **Anything
else leaves the document untouched.**

| Outcome | ePays values |
|---|---|
| Pending | `pending`, `3ds authentication initiated` |
| Done | `completed`, `captured`, `approved` |
| Refunded | `refunded`: never completes a document |
| Error | `failed`, `declined`, `error` |
| Cancel | `cancelled`, `canceled`, `expired`, `voided` |

### Payment methods

| `gatewayTemplate` | Type id | Method code | Billing countries |
|---|---|---|---|
| `BENEFIT` | 1 | `epays_benefit` | BH |
| `HOSTED_SESSION` | 2 | `epays_card` | Any |
| `GOOGLE_PAY` | 3 | `epays_google_pay` | Any |
| `APPLE_PAY` | 4 | `epays_apple_pay` | Any |
| `TABBY` | 5 | `epays_tabby` | BH, SA, AE, KW |
| `BENEFIT_PAY` | 6 | `epays_benefit_pay` | BH |
| `SAMSUNG_PAY` | 8 or 9 | `epays_samsung_pay` | Any |
| None, class `Zoho` or `Odoo` | 7, 8 | Platform integrations: never offered at checkout | |

Know a gateway by its `gatewayTemplate`: ePays numbers a type added later on each server itself. The id
only counts for a gateway listed without a template.

The generic method is `epays`, where the customer chooses on the ePays page. A gateway can take
payments only with status `active`.

### 401 reasons

Read from `error.details.reason`, and turn each into a clear message for the admin.

`X000_MISSING_LICENSE`, `X002_INVALID_LICENSE_DOMAIN`, `X004_INVALID_LICENSE_IP`, `TOO_MANY_ATTEMPTS`

---

## Part 3: Requirements

### 3.1 Project structure

- [ ] One constants file holds every protocol value and tunable.
- [ ] One class or method is the **only** HTTP entry point, so tests can mock it.
- [ ] One place reads ePays field names.
- [ ] One place holds every customer message.
- [ ] The HTTP layer, status mapping, mismatch check, amounts and order lines are pure code with unit
      tests.
- [ ] Platform hooks only delegate.
- [ ] Code comments explain why, not what.

### 3.2 Admin configuration

**Connection settings, all on one screen**

- [ ] API ID.
- [ ] API Master Key.
- [ ] Sandbox API ID and Sandbox API Master Key, required in Sandbox and Localhost mode. Each pair goes
      to its own server: outside Production only the sandbox pair is sent, and nothing when it is
      incomplete. The production pair is never sent to another server, and nothing copies it into the
      sandbox fields, an update included: without its pair the gateway is not offered in those modes,
      and the settings say why (S21, S22).
- [ ] Mode: Production, Sandbox, Localhost. The mode is stored on every attempt as its environment, as
      sandbox and production number payments independently.
- [ ] *Test connection* button. It tests the saved settings of the selected mode with
      `GET /api/v2/Payments?limit=1`, says when credentials are missing without calling ePays, names
      the mode, URL and domain, and shows the 401 reason in plain words.

**Other settings and actions**

- [ ] Production and Sandbox URLs are constants. Only Localhost may be configurable.
- [ ] Settings: link validity, payment page language (customer, English, Arabic), send customer
      details.
- [ ] *Find this server's IP address* button, for the licence. It asks ePays first, as a refusal
      reports the address ePays saw, then a public IP service.
- [ ] *Sync from ePays* button.
- [ ] Test modes cannot reach customers by accident: Localhost is never shown to them, and Sandbox
      is shown only by an explicit choice, with a warning (S22).
- [ ] The merchant domain sent is the shop's own, from configuration: never the host a request
      names. Where it is a setting, it is required: the gateway cannot be enabled without it, and
      nothing is offered or sent to ePays without it.
- [ ] Only administrators can change credentials, the mode or sandbox visibility, through every route
      the platform has (form, REST, RPC).
- [ ] The admin buttons check the same permission: they use the key and reveal the server's IP.

### 3.3 Master keys (S21)

- [ ] Encrypted at rest with prefix `epays1:`, with an encryption key derived for this one purpose.
- [ ] The encryption key is hard to guess from a stolen database: the docs ask for a long random value,
      or the key is derived with a slow function. No key material at all is an error, never a fixed key.
- [ ] An external encryption key can be configured. The default is documented, including what it does
      not protect: a key in the same database does not survive a full dump.
- [ ] A stored key that is not in the encrypted format is reported to the administrator, or
      encrypted when it is first read: it is not used silently.
- [ ] Reading a key in any way returns `********`. Saving the mask keeps the stored key.
- [ ] Inputs are never filled with the key, and it cannot be searched, grouped or exported.
- [ ] A key sent over plain HTTP is refused, except in Localhost mode. A proxy's word that the
      request was HTTPS counts only from a proxy the server was told about: a header alone does
      not, as whoever sends the request can write it.
- [ ] A key that cannot be decrypted warns the admin and is treated as no key. It **never** falls back
      on another key, such as production for sandbox.
- [ ] Keys never reach a browser, a log, an error message or a test fixture. Connection error text is
      redacted, as a client library can repeat a header value in it.
- [ ] Credentials travel in headers only. Headers are never logged.
- [ ] Payloads and responses hold customer data, so they are logged at debug level only.

### 3.4 API client

- [ ] Outbound calls go only to the fixed URL of the mode, over verified HTTPS.
- [ ] Redirects are refused, so the key is never resent elsewhere.
- [ ] Non-JSON, HTTP errors and an `ERROR` envelope all raise one error type, with a generic message
      that is safe to show a customer. The details stay on the error for the admin.
- [ ] That error records whether the request timed out, and the HTTP status, `error.code` and
      `error.details`.
- [ ] Payment ids are URL-encoded in paths.
- [ ] The `User-Agent` carries the platform version, plugin version and site, in ASCII. It is how
      ePays traces a payment to a shop.

**ePays renames fields, and servers update at different times.** On 2026-10-18 `gatewayId` and
`merchantGateway` became `subscriptionId`, the gateway type `gatewayId` became `gatewayTypeId`,
`paidAt` became `completedAt`, and statuses went snake case.

- [ ] Fields are read as new name, then old name.
- [ ] `subscriptionId` and `gatewayId` are both sent.
- [ ] Statuses are compared ignoring case.
- [ ] Test fixtures exist in both the old and the new shape.
- [ ] Request fields were compared with the current ePays API: it ignores unknown fields silently, so
      a rename breaks a feature with no error.

### 3.5 Creating a payment (S20)

**Fields**

- [ ] `amount` as a string with 3 decimals, and `currency`.
- [ ] `description`: "Order N" in the payment language ("Invoice N" for an invoice alone), cut to 255.
- [ ] `notifyUrl`: the return route, carrying the environment.
- [ ] `notifyUrl` and `merchantUrl` come from the shop's configured address, or from a request whose host
      was compared with it, never from a `Host` header as it arrived. Where the platform builds them from
      the request, as Odoo's website does, the server refuses other host names, and the docs say how.
- [ ] `merchantUrl`, `merchantDomain`, `lang` (`en` or `ar`).
- [ ] `testMode`: true for anything but production.
- [ ] `expiryDate` in the format in Part 2.
- [ ] `customFields`: `udf2` is the order reference, `udf3` the invoice references or empty.
- [ ] **`udf6` to `udf10` are never sent.** ePays reads them as gateway overrides: a source string
      there made MPGS and Benefit reject payments. The `User-Agent` does that job.
- [ ] `subscriptionId` and `gatewayId` when a single method was chosen.
- [ ] `customer` when the setting allows, without empty values: `fullName`, `email`, `mobile`, `phone`,
      `country`, `city`, `state`, `zipCode`, `addressLine1`, `addressLine2`.

**Order details**

- [ ] `lineItems` is sent only when the lines plus shipping equal the charged amount **to the fils**. Tabby
      recomputes what it charges from them, adding `unitPrice × quantity` plus `shippingAmount`, not tax
      or discount.
- [ ] `order` also carries `taxAmount`, `shippingAmount` and `discountAmount`.
- [ ] Amounts are added in fils, as integers, not floats.
- [ ] A line whose total does not divide by its quantity is sent once with its line total.
- [ ] A negative line leaves the lines out.
- [ ] Each line has `name`, `quantity` (an integer), `unitPrice` and, when known, `sku`.

**The request itself**

- [ ] Each attempt has its own `Idempotency-Key`, and one attempt sends one key. ePays keeps a key
      for 24 hours per API id and compares the request's fields, `expiryDate` among them, so a key
      sent again with a new request gets 409 `IDEMPOTENCY_CONFLICT`.
- [ ] The key is random, or comes from a counter saved before the request that nothing rolls back.
      It is never built only from the order id, order reference, transaction reference or site:
      a rollback brings a reference back, and a restored backup or a copied site brings back ids,
      references and counters. Odoo 18.0.1.0.3 built it from the transaction reference: after a
      payment request timed out, ePays refused every click on that order for 24 hours
      (2026-11-22).
- [ ] A failed request is never resent with a changed field under the same key. An integration
      that does not resend at all makes a new attempt, with a new key, on the next click.
- [ ] `paymentId` and `redirect` are checked. `redirect` must be HTTPS on the host of the mode's API.
- [ ] That check reads the URL as a browser does. A URL with a backslash, a user part (`@`), a space or a
      control character is refused: `https://evil.example\@api.epays.io/` has the API's host for Python's
      `urlsplit` and PHP's `parse_url`, and `evil.example` for a browser. The test: that URL is refused.
- [ ] Stored on the attempt: payment id, environment, domain, expiry, charged amount, currency, rate,
      `udf2`, `udf3`, language, chosen gateway, and the document total if the platform cannot
      otherwise tell it changed.
- [ ] The payment URL is a bearer link: it stays out of logs, REST responses and order screens. That
      includes the platform's own log lines: Odoo's payment module logs the values of a redirect form at
      INFO. The test: create a payment with the log at INFO, and search the whole log for the link's
      token.
- [ ] **Timeout:** ePays may still create the payment. The request is recorded so that it survives any
      rollback, and the scheduler voids that reference's pending payments that no attempt holds, once
      no click can still be waiting for it. A void that is refused keeps the record (S24).
- [ ] An orphan is voided only if it is this shop's: its `notifyUrl` is the return address this shop
      sends. A reference is not enough: two shops on one API id number their orders alike, e.g. a
      production site and a copy of it on the same keys, and each would void the other's payments,
      including one a customer is about to pay. The test: a pending payment with the same reference
      and another shop's `notifyUrl` is not voided.
      ePays does not list `notifyUrl`: read the payment, and compare with the address stored when the
      request was sent. Without one on either side, leave the payment open: an orphan expires unpaid.

### 3.6 Return, notification and reading status

**Never trust the request.** The return URL and notification only say which payment to read.

- [ ] One route for the browser return and the ePays notification, accepting GET and POST.
- [ ] A malformed payment id is rejected with no lookup. The environment comes from a fixed list.
- [ ] The document is found **only** by stored payment id plus environment.
- [ ] The status always comes from `GET /api/v2/Payments/{id}`.
- [ ] The redirect target comes from the document, never from the request.
- [ ] Neither depends on a session or cookie. A cross-site return can arrive without one, and a server
      notification never has one. The document is still confirmed; only what the customer sees on the
      status page may use the session.
- [ ] Payment initiation stores on the attempt everything the later steps need, nothing in the session.
- [ ] Public routes read ePays at most 5 times a minute per attempt, so a script cannot get the
      merchant's licence locked out (S17).
- [ ] The scheduler and the admin status check are exempt from that limit.
- [ ] Starting a payment is a public route too: anyone with a cart can make the shop call ePays, which
      counts calls by the shop server's address, for all its customers together. What one document can
      make the shop do is capped: new attempts in a time window, and the replaced attempts a retry reads.
      The test: retries that each change something, e.g. the language, stop at the cap, and none makes
      more ePays calls than the one before it.
- [ ] Nothing from a public request is logged before it is checked, unless escaped: a line break in a
      `paymentId` writes a false line in the log.
- [ ] A payment id is not a secret: ePays draws nine random digits. On the payment id alone, the
      return route reads ePays and applies the result, and hands its caller nothing that opens the
      order: no order key, access token or logged-in page. The customer's own session says who may
      see it, or a random token of the attempt put in `notifyUrl` and compared in constant time. The
      test: a return with a stored payment id, from a browser that did not start the payment,
      updates the order and lands on a page that shows nothing of it.
- [ ] The shop has one budget of ePays calls (S32): a limit per payment or per order does not stop
      a visitor who has many of them, or a shop with many workers. Every request to ePays is counted
      per clock minute in one record all workers share, by kind of caller. Customers' requests stop
      at 150 calls: a payment start is refused before any call, and a read goes back to the
      scheduler. The scheduler stops its run at 90 calls and goes on at the next one, so that neither
      keeps the other from ePays. The merchant's own actions are counted, never refused.
- [ ] The budget is asked once, before a flow starts: the calls of a flow that was let in are counted
      and not cut off, so that no start ends with the old payment voided and no new one created.
- [ ] A count that cannot be read or written lets the call through, with a warning in the log.
- [ ] The lookup by payment id uses an index: the route is public, and a miss must not read the
      whole table.
- [ ] A read that is limited or fails hands the attempt back to the scheduler: the notification may be
      the only one (S10).
- [ ] Public routes expose nothing without the document's own access key or session.
- [ ] Applying a result twice changes nothing.

### 3.7 Applying the result

| Outcome | Result |
|---|---|
| Done, no mismatch, needed | Document paid |
| Done, with a mismatch | Not paid, held (S14) |
| Error | Failed, reason shown, customer can retry |
| Cancel | Not paid, customer can retry |
| Refunded, or not recognised | Never paid |

- [ ] `done` needs amount, currency and `udf2`/`udf3` to match what was stored. References are compared
      after trimming, and skipped only when ePays returns no custom fields.
- [ ] Amounts are compared at the precision of the charged currency.
- [ ] A payment keeps the environment it was created in, so a sandbox link created before a switch
      to Production can still be completed with a test card. In Production mode, a completed payment
      of another environment does not pay: it is handled as a mismatch (S31).
- [ ] Gateway details are stored for the merchant: transaction id, gateway reference, response code and
      description, gateway response.
- [ ] Anything from ePays shown on a page is escaped.

**At the bank.** `is_at_bank` is:

```text
state is pending and transactionId is not empty
or state is pending or error, and inFlight is true
```

A declined payment can be `inFlight`, as ePays lets its customer pay again on the same link.
`transactionId` stays empty in the BenefitPay wallet. On a server without `inFlight`, a payment voided
during 3-D Secure cannot be told apart.

- [ ] The at-bank state is recorded at every read, including on a cancelled attempt.
- [ ] A payment at the bank is not voided on a retry or when another payment settles the document. Only
      the expiry void and a cancelled document void it.
- [ ] A void refused for any reason re-reads the payment. No code depends on the 409 code itself.
- [ ] A refused void is not reported as a connection failure (S24).

### 3.8 One payable link, and retries (S1 to S6)

A declined link stays payable on ePays, so it counts as open.

Before anything is voided or created, under the document's lock:

- [ ] Every attempt on the document that could still be live is read, the replaced ones included.
- [ ] Reads come **before** any void: an error can roll the request back, but not a void on ePays.
- [ ] One at the bank stops the retry: "still being confirmed", no void, no new payment. The one
      exception is the newest attempt when it can be reused, as below: nothing is voided, and its
      link is reused.
- [ ] One that completed stops the retry: no new payment, the document is settled.
- [ ] A held document stops the retry, showing its message.
- [ ] Only the newest attempt can be reused, only with at least 5 minutes left, and only if its amount,
      currency, language and gateway are what a new payment would send.
- [ ] Every other live attempt is voided first, a declined one too.
- [ ] A refused void re-reads: settled if paid, waiting if at the bank, otherwise no new payment.

After a payment settles the document:

- [ ] Other attempts are voided, declined ones too, except any at the bank (S7).
- [ ] The scheduler voids what stays open, until the watch ends.

### 3.9 Late charges: ePays is the source of truth

A cancelled attempt can still be charged: a void cannot always stop a customer past the ePays page,
and ePays can correct a payment days later. A server with `inFlight` withholds a charge voided during
3-D Secure, but one that lost the race to a void still completes (`lateCapture`).

**Watching (S9, S10)**

- [ ] Every replaced attempt is kept for good.
- [ ] The scheduler reads it until `max(link expiry + 30 min, replaced + 2 h)`.
- [ ] At the bank, until `max(link expiry, replaced) + 3 days`, also when found there later.
- [ ] The return route reads it at any age, so a resent notification still works.
- [ ] A replaced attempt moves only on a `done` result. Nothing else changes the document.
- [ ] A payment another attempt took over is not applied twice: two attempts holding one ePays payment
      are one charge, not a refusal.
- [ ] A payment the document already recorded cannot act on it again. An old return URL must not undo a
      merchant's cancellation.

**Deciding, under the document's lock.** Ask the platform what is due now, not a sum of attempts.

| Situation | Result |
|---|---|
| The attempt the document still uses, document unchanged, charged what was stored | Document paid, whatever the rate is today |
| A replaced attempt that matches what a new payment would charge now (S11) | Document paid, other payment voided |
| Does not match (S12) | Nothing recorded, other attempts stopped, held, everyone told |
| Above what is due, even on time (S15) | As S12 |
| Below what is due (S15) | Held, or partial and unconfirmed where the platform has partial payments |
| Nothing due: already paid (S13) | Nothing recorded, everyone told, left for a refund on ePays |
| Cancelled document | The Part 1 decision: restore or refuse, documented as the intentional difference |

For a replaced attempt, a moved exchange rate counts as a different amount, and no rate counts as a
mismatch.

**ePays corrects a payment later.** The customer says the money was taken, and ePays finds it true.

- [ ] ePays corrects the status first, then calls `POST /api/v2/Payments/{id}/notify-deliveries`. This
      works on a payment already acknowledged, and answers 409 `PAYMENT_NOT_FINAL` on a pending one.
- [ ] That notification pays the document at any age, whether its attempt is pending, declined or
      cancelled, with a test for each.
- [ ] ePays follows the redirect and counts the final page as delivered, even if the shop's read failed.
      So a read that fails or is limited goes back to the scheduler at any age, for every attempt that
      is not paid, not only replaced ones.
- [ ] The merchant can settle it with the admin status check, without ePays.
- [ ] `notifyUrl` is a public address: ePays refuses to resend to anything else (`INVALID_NOTIFY_URL`).

**Everyone told (S12 to S14)**

- [ ] Merchant: a note on the document, a warning in the log, and an email to the shop. A missing shop
      email is logged. The email is not sent if the transaction rolls back.
- [ ] Customer: a message on the order page, naming the reference and asking them to contact the shop.
      It stays there, as the plugin cannot see the refund.

**Held (S12, S14)**

- [ ] A held document stops its other attempts and takes no new payment.
- [ ] A release action (*Allow a new payment*) is on the document or the attempt, for staff who manage
      orders.
- [ ] The merchant is told to refund the charge on ePays if it is not needed, before releasing.
- [ ] After the release, that attempt no longer blocks new payments, and is not applied again.

### 3.10 Scheduler (S7 to S9)

The safety net: ePays gives up on a notification after three failed deliveries.

- [ ] Runs every 15 minutes, with no public trigger needed. The docs say what to do on a quiet site.
- [ ] Settles pending attempts aged 5 minutes to 3 days: this completes the customers who closed their
      browser.
- [ ] Reads a declined attempt until its link expires, as it can be paid again.
- [ ] Voids links expired by more than 30 minutes.
- [ ] Voids the open links of cancelled documents, even at the bank (S8), before its other reads and
      whatever is left of its call budget (S32), and finishes a cancellation
      that was interrupted. It checks the document is still cancelled, as a merchant may have restored
      it.
- [ ] Reads replaced attempts until their watch ends.
- [ ] Cleans up orphans of timed-out requests.
- [ ] One failing attempt does not stop the run.
- [ ] Every attempt gets its turn, however many there are and however slow ePays is. A run that stops at
      a limit, of time or number, stores where it stopped, and a follow-up run goes on from there. It
      reads the oldest first. The test: with more attempts than one run can read, all are read.
- [ ] The run stops by itself before the platform's own time limit for a job, and its other steps, such as
      the orphan cleanup, get their turn in every run. Check what the platform counts: Odoo's limit
      includes the time its worker waited for work. Test it on a real server, with a slow ePays.

### 3.11 Acknowledgement (S16)

ePays's unacknowledged list is the merchant's to-do list.

- [ ] Acknowledged: completed payments, and declined, cancelled or voided ones with no money taken.
- [ ] Not acknowledged: refused charges and refunded payments. A refused charge is recorded with
      response code `00`, even if the server sent none, so that it can be told apart.
- [ ] The shop's state can lag behind a charge, so `error` and `cancel` count as no money taken only
      from what ePays reports, and never with response code `00`.
- [ ] Acknowledging is informational: a failure, such as an older server's bare 404, is only logged and
      never fails the payment.
- [ ] It runs after the document's change is committed, on the short timeout.

### 3.12 Customer experience

- [ ] Checkout offers the generic method by default, with the brand icons.
- [ ] A single method is offered only with a matching active synced gateway, in its billing countries.
- [ ] Apple Pay is hidden on browsers without `ApplePaySession`.
- [ ] ePays is not offered when the mode has no credentials, or the currency cannot be converted.
- [ ] No request leaves for ePays while a credential of the mode is empty or cannot be read: the
      check is in the one place that sends requests, not only where ePays is offered.
- [ ] A failed or cancelled payment returns the customer to the payment step with the cart kept, and the
      reason shown (ePays's decline reason, in the payment language, when it has one).
- [ ] A waiting page reads ePays within the limit on each poll (S18).
- [ ] A customer whose payment, even a replaced one, is at the bank keeps waiting. They are not told it
      failed (S18).
- [ ] A customer who paid never waits on, or reads about, a replacement that was voided.
- [ ] A refused charge is shown even when it is on the older attempt.
- [ ] A cancelled document does not thank its customer.
- [ ] Customer messages are never technical. Details go to the admin.

### 3.13 Languages

- [ ] English and Arabic, right-to-left included, on checkout, waiting and failure pages.
- [ ] An Arabic website opens the ePays page in Arabic by default: the request field is `lang`, with
      `en` or `ar`. `paymentLang` is only what ePays reports back.
- [ ] `lang` is the language of the page the customer was on, or the admin's fixed choice.
- [ ] Messages follow the payment's language, not the language of whoever triggered the code. A
      notification or scheduler run has no customer language of its own.
- [ ] Multi-language plugins on the platform are handled, and their limits documented.
- [ ] The translation template is regenerated after any string change.
- [ ] Messages shown by scripts, on the settings page too, are translated: check them in an Arabic admin, as
      the platform can expect their translation file under another name.
- [ ] Translations are reviewed by a native Arabic speaker before release.

### 3.14 Currency

- [ ] ePays charges in BHD only, and refuses anything else (422 `CURRENCY_NOT_SUPPORTED`). The plugin
      converts any other document currency before creating the payment.
- [ ] Charged amount, currency, rate and rate source are recorded on the attempt.
- [ ] No exchange rate means ePays is not offered. It never charges 1:1.
- [ ] The rate source is the platform's own, or its multi-currency plugins, each checked against its
      source code. A manual rate or an extension point covers the rest.
- [ ] When ePays is offered, the payment can be created: both use the same rate. A multi-currency plugin
      that records no rate on the order is handled. Test a real order with each one, not only its code.

### 3.15 Gateway sync (S23)

- [ ] *Sync from ePays* follows `nextCursor`, up to 10 pages of 100.
- [ ] Removing stale rows happens only after every page is read.
- [ ] A failed sync keeps what was there.
- [ ] Integrations (class Zoho or Odoo) and inactive gateways are never offered.
- [ ] A gateway is known by its `gatewayTemplate`, e.g. `SAMSUNG_PAY`, not by its type id: ePays numbers a type
      added later on each server itself. The id only counts for a gateway listed without a template.

### 3.16 Merchant tools

- [ ] **Warnings on the settings page (S22):** unreadable key, a key stored without
      encryption, an encryption key under 32 characters, Sandbox or Localhost mode without the
      Sandbox pair, sandbox shown to customers, no exchange rate, rates over 7 days old.
- [ ] **Admin status check (S19):** reads the current and all replaced payments, at any age, with no
      read limit, and reports the result.
- [ ] Attempt details are visible on the document: status, environment, charged amount, rate, gateway
      response, whether it is at the bank, watched until when, whether a review is needed.
- [ ] A log channel the merchant can reach, redacted.

### 3.17 Data lifecycle

- [ ] Upgrades are repeatable, and only change values the plugin set itself.
- [ ] A release that installed shops must pick up bumps the version everywhere it is stated.
- [ ] Upgrading from the previous version keeps payments authenticating.
- [ ] The upgrade is tested from every released version, on a shop with data, in each way a merchant can
      start it. Settings, keys and payments are kept, and the database ends up as on a fresh install.
- [ ] Uninstall removes settings, keys and scheduled jobs, and keeps orders and payment details: they
      are the shop's records.
- [ ] Deactivating stops the scheduled jobs, also when a request arrives at that moment.
- [ ] A staging copy cannot take real money: keys cleared or a warning shown, as the platform allows. A
      server-specific value, like the IP address, is cleared too.
- [ ] Any new secret is added to that protection, with a test.
- [ ] Personal data sent to ePays is listed, the ordered items included, and the platform's privacy tools
      are supported.
- [ ] Multi-company or multi-site platforms keep each tenant's credentials and records apart, in every
      table the plugin adds.

### 3.18 Out of scope

- Refunds, in every integration. A later release, as ePays has a refund API
  (`POST /api/v2/payments/{id}/refunds`).
- A refund made on ePays after a payment completed does not reach the shop.

---

## Part 4: Verification

### Automated

- [ ] CI runs lint, static analysis and tests on every pull request.
- [ ] CI fails a run that executed 0 tests.
- [ ] CI ran on the commit that is released. A job that did not start, e.g. for a billing problem, is not a
      pass: run the same jobs locally, and record it.
- [ ] CI runs the platform's minimum supported versions and its current ones.
- [ ] CI covers each optional configuration, such as the module alone and with sales and accounting, or
      each storage mode.
- [ ] CI scans for secrets (gitleaks).
- [ ] CI jobs run with a read-only token, and the actions and tools they run are pinned to a commit, a
      digest or a checksum: the release branch is what the marketplace publishes. The platform's own
      images (`odoo:18`, `postgres:16`) may follow their tag: the tests run on what merchants install.
- [ ] The marketplace's own check passes on the release package, on the day of the release: it can fail on
      an unchanged package. WordPress.org's does when "Tested up to" is behind the current WordPress.
- [ ] Tests mock the single HTTP entry point. No test calls a real ePays server.
- [ ] Rollback paths are tested with real rollbacks, and after-commit hooks are actually run: test
      frameworks often skip or hide them.
- [ ] Every Part 5 scenario has a test named after it.

### End to end

Run in a browser on the final code, against the sandbox or a local ePays API. A run on earlier code
does not count. Items marked *newer server* need an ePays API with `inFlight`: ask ePays where to test
them.

- [ ] Payment approved, in each checkout type.
- [ ] Declined, then retried on the same document (S4).
- [ ] Back to store from the ePays page.
- [ ] Customer's language: English, Arabic, a bilingual site.
- [ ] Payment in another currency.
- [ ] A single method opening its own form.
- [ ] *Newer server:* voided during 3-D Secure, paid with another method: the charge is withheld, the
      replacement pays.
- [ ] Document cancelled with an open link, also at 3-D Secure (S8).
- [ ] A slow 3-D Secure answer.
- [ ] A payment request answered too late, with its orphan voided, and the next click on the same
      order reaching the payment page.
- [ ] Master key entered, saved, stored encrypted, and absent from pages and logs.
- [ ] Install on a fresh site from the release package.

Late charges cannot be forced on a newer server, and a real at-bank state lasts only while the bank
answers. Cover both with mock tests, and record that in your open-work list.

### On real gateways

- [ ] Sandbox: a full payment, then a declined one and a retry.
- [ ] A real card payment, up to the confirmed order.

---

## Part 5: Acceptance contract

Each row needs a test named after the scenario, with this outcome. The test name proves the row.

| # | Scenario | Expected | Test |
|---|---|---|---|
| S1 | Retry while the current payment is at the bank and its link is live | Its link is reused if nothing changed and at least 5 minutes are left; otherwise not voided, no new payment, "still being confirmed" | |
| S2 | Retry while a replaced payment is at the bank | Same, and nothing is voided first | |
| S3 | Retry when a replaced payment has completed | No new payment; the order is settled | |
| S4 | Retry after a decline | Declined link voided before the new payment | |
| S5 | Retry with under 5 minutes left on the link | Old link voided, new payment created | |
| S6 | Void refused on retry | Re-read; no second payment unless it turned out paid | |
| S7 | Another payment settles the order | Other attempts voided, except any at the bank; the scheduler voids what stays open, until the watch ends | |
| S8 | Order or document cancelled with an open link | Link voided on ePays, even at the bank | |
| S9 | Replaced payment watched by the scheduler | Until `max(link expiry + 30 min, replaced + 2 h)`; `max(link expiry, replaced) + 3 days` at the bank, also when found there later | |
| S10 | Callback for a replaced payment | Read at any age; a read that is limited or fails goes back to the scheduler | |
| S11 | Late charge that matches what is due now | Order paid with it; other payment voided | |
| S12 | Late charge that does not match what is due now | Nothing recorded, other attempts stopped, new payments blocked until released; merchant told by note, log and email; customer told | |
| S13 | Second charge on a paid order | Nothing recorded; merchant told by note, log and email; customer told | |
| S14 | Current payment mismatch | Not paid, customer told to contact the shop, merchant told by note, log and email, new payments blocked until released | |
| S15 | Order total changed after the payment was created | A charge above what is due is refused as in S12 | |
| S16 | Acknowledgement | Completed, and declined, cancelled or voided with no money taken: acknowledged. Refused or refunded: not | |
| S17 | Public routes | At most 5 ePays reads a minute per payment attempt, and 5 payment starts a minute per order; no new payment while 10 replaced ones can still be paid; the scheduler and admin action are exempt; malformed ids rejected without a lookup | |
| S18 | Waiting page | Each poll reads ePays within the limit; a customer whose replaced payment is at the bank keeps waiting | |
| S19 | Admin status check | Reads the current and all replaced payments, at any age | |
| S20 | Request content | Same fields; `lineItems` only when they add up to the fils; description "Order N" in the payment language | |
| S21 | Master key handling | Encrypted with prefix `epays1:`; refused over plain HTTP; an unreadable key warns the admin and never falls back to another key; the production pair is sent to the production server only: Sandbox and Localhost use the Sandbox pair, and without it the gateway is not offered and the settings say why; an empty encryption key is no key | |
| S22 | Admin warnings | Unreadable key, a key stored without encryption, an encryption key under 32 characters, Sandbox or Localhost mode without the Sandbox pair, sandbox shown to customers, no exchange rate, rates over 7 days old | |
| S23 | Gateway sync | Follows `nextCursor`, up to 10 pages | |
| S24 | Void refused while the customer may be paying | Not reported as a connection failure, no second payment, void retried once ePays allows it | |
| S25 | Merchant releases a refused payment | Answers that refusal only: a later one holds again, and other payments are still read before a new one. Not offered when the document expects nothing | |
| S26 | Declined payment paid again on its link | Not reported as declined while at the bank; the customer waits; it is not replaced | |
| S27 | Completed payment on a refunded order | Reported, not confirmed | |
| S28 | What the merchant is told | In the site's language, whoever triggered the read | |
| S29 | Completed payment that cannot be applied | Read again; the merchant is told once, by note, log and email | |
| S30 | Scheduled read that fails | Payment stays watched, for at most 3 days after the first failure; a good read resets that; other payments are still read | |
| S31 | Completed payment of another environment than Production, in Production mode | Not paid; handled as S14 | |
| S32 | Shop-wide call budget | Every request to ePays is counted per clock minute in one record all workers share, by kind of caller. Customers' requests stop at 150 calls: a payment start is refused before any call ("Too many payments are being made right now. Please try again in a minute."), a read on the return route or waiting page goes back to the scheduler as a limited one does (S10). The scheduler stops its run at 90 calls and goes on at the next one. The merchant's own actions are counted, never refused | |

---

## Part 6: Documentation and release

### Documentation

- [ ] `README`: what it does, installing, updating.
- [ ] A developer guide: commands, architecture, easy-to-break rules, your Part 1 answers, and every
      difference from the other integrations with its reason.
- [ ] An open-work list: what is left, and what was not tested and why.
- [ ] Security notes: how to report a problem, what is guaranteed, the risks you cannot remove.
- [ ] `CHANGELOG`.
- [ ] Merchant setup: credentials, domain and IP on the licence, encryption key and how to rotate it,
      scheduler on a quiet site, exchange rates.
- [ ] Plugin only: marketplace listing: external service disclosure, data sent, ePays's terms and
      privacy URLs. WordPress.org also refuses a Plugin URI that is the same as the Author URI, and
      wants its own account names as contributors.
- [ ] Screenshots from a test shop, with no real keys, domains or customer data.

### Before release

- [ ] A scan of the package, logs and diffs finds no key.
- [ ] Development files stay out of the package: tests, tooling, and internal notes.
- [ ] The package is built from the tagged commit, and installed on a fresh site.
- [ ] All scenarios pass on the final code.
- [ ] Arabic reviewed by a native speaker.
- [ ] **Release order checked:** a plugin that handles a new ePays API goes out **before** that API
      reaches production.

### After release

- [ ] Plugin only: the published package is downloaded and confirmed identical to the commit.
- [ ] A real payment on a production shop, with production keys.
- [ ] A new platform plugin is added to the other integrations' developer guides, and to this file.

### Onboard each merchant

- [ ] Active licence with at least one active gateway.
- [ ] API master key, and a sandbox pair.
- [ ] The shop's domain and the server's public IP address on the licence. Check the IP again when a
      host moves servers.
- [ ] Exchange rates set up for shops selling in other currencies.
