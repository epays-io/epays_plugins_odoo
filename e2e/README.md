# End-to-end tests

The addon in a real Odoo 18 shop, in Chrome, against the **local ePays API** and MPGS's test
environment: real card payments through 3-D Secure, and what a customer sees when something goes
wrong. The unit tests in `payment_epays/tests` mock ePays; these do not.

Local only: they need the local ePays API and MPGS's test environment, so CI does not run them.
They are not part of the addon: the release zip holds `payment_epays/` alone.

## What is covered

Every scenario of the parity table in `CLAUDE.md` (S1 to S32), each named in the title of its test:

| Test | Covers |
|---|---|
| `payment.spec.ts` | An approved card payment confirms the order. A declined card shows its reason on the payment step, and a retry on the same order voids the declined link and pays (S4) |
| `benefit.spec.ts` | BENEFIT debit cards: approved, declined then retried (S4), and the separate Benefit option, cancelled on BENEFIT's page. BENEFIT confirms an approval by calling the ePays server, so approvals run on the sandbox only. Skipped if the merchant has no BENEFIT gateway |
| `retry.spec.ts` | Pay again on the same order: S1, S2, S3, S5, S6, S24, S26 |
| `late-charge.spec.ts` | Money ePays took late, twice or for another amount, and its acknowledgement: S7, S10 to S16, S25, S27, S29. A test payment completed after the switch to Production: S31 |
| `scheduler.spec.ts` | The scheduled check: S8, S9, S24, S30, and its share of the shop's call budget (S32) |
| `waiting.spec.ts` | The return route and the waiting page: S17, S18, and the customers' share of the shop's call budget (S32) |
| `admin.spec.ts` | What ePays is sent, and the merchant's side: S19 to S23, S28 |
| `timeout.spec.ts` | A payment request ePays answers too late: the next click reaches the ePays page and pays, and the scheduled check voids the payment ePays created for the first click. Also the live failure of 18.0.1.0.3, where every next click got 409 `IDEMPOTENCY_CONFLICT` |

Tests tagged `@card` pay with MPGS test cards through 3-D Secure; those tagged `@debit` with
BENEFIT's test cards on its own page; the 18.0.1.0.3 test runs only in its
own project.

The other tests take no card. The payments, voids, pages and acknowledgements are the real API's, but
nobody can make it hold a payment at the bank, refuse a void or charge a voided payment on demand: for
those, the forwarder changes its answer about that payment (*Changed answers* below). They show what
the addon does with such an answer, not that ePays gives it.

## Prerequisites

- **The local ePays API** answering on `https://localhost:7124`, from `epays_api_dotnet`
  (`dotnet run --project ePaysCore --launch-profile ePaysCore`).
  Start it without a debugger: Visual Studio pauses the whole API on the exception of a cancelled
  request, and the shops' calls then time out ("Could not establish the connection to the API").
- **A merchant of that API** whose licence allows the domain `localhost` and the address
  `127.0.0.1`, with an active card (MPGS) gateway that accepts customers from Bahrain. The API's
  smoke tool creates one (`Tools/smoke`); the shops script then finds its credentials by itself.
  Otherwise set `E2E_EPAYS_API_ID` and `E2E_EPAYS_MASTER_KEY`.
- **Docker**, **Python 3**, **Node.js 22+** and **Google Chrome**.
- **The API's certificate**: exported with `dotnet dev-certs` when `dotnet` is installed, or the PEM
  file named by `E2E_CA_CERT`.

## Run

```sh
cd e2e
npm install                        # once
python scripts/shops.py up         # the current code's shop on http://127.0.0.1:8069 (admin/admin)
npm test                           # every test of the current code
npm run test:no-card               # without card payments
python scripts/shops.py down       # remove the shops, their database and the state folder
```

`shops.py up --shops 3` starts three shops of the current code, on ports 8069, 8071 and 8072, and
`npm test` then runs three tests at once, one on each.

To reproduce the live failure of 18.0.1.0.3 as well, start its shop on port 8070 too:

```sh
python scripts/shops.py up --with-18.0.1.0.3
npm run test:18.0.1.0.3
```

### On the ePays sandbox

The same tests run against `https://testapi.epays.io`, with a sandbox merchant whose licence allows
the domain sent (any: the shop itself is on `127.0.0.1`) and this machine's public IP address, and
whose card gateway takes customers from Bahrain. Put its credentials outside the repository, in
`%LOCALAPPDATA%\epays-e2e\sandbox.json` (`~/epays-e2e/sandbox.json` elsewhere):

```json
{"apiId": "…", "masterKey": "…", "domain": "the licensed domain"}
```

or in `E2E_EPAYS_API_ID`, `E2E_EPAYS_MASTER_KEY` and `E2E_EPAYS_DOMAIN`. Then:

```sh
python scripts/shops.py up --api sandbox
npm test
```

The shops reach the sandbox through an HTTPS proxy in their container, which holds answers as the
forwarder does. Not checked there: the tests that change ePays's answers, which are skipped, as TLS passes through
the proxy untouched; and the orphan cleanup (the sandbox's payment list ignores `status`
and `udf2`, so the addon cannot tell its orphans). Acknowledgements reach it (HTTP 200 since
2026-11-23). Its notifications cannot reach `127.0.0.1`: the browser's return confirms the payments.

`shops.py up` starts Postgres and the shops in Docker (`epays-e2e-*`), installs `website_sale`,
`account_payment` and the addon with demo data, and configures the ePays provider for the local API
in Localhost mode. Running it again keeps the database and updates the modules.

## How it works

- **Reaching the API.** The addon calls the fixed Localhost URL, `https://localhost:7124`. In each
  shop's container, `docker/forward.py` forwards that address to the API on the host, and Odoo
  trusts the API's certificate through `REQUESTS_CA_BUNDLE`.
- **A slow ePays.** While `.state/delay_<shop>.flag` exists, the forwarder holds ePays's answer for
  40 seconds, longer than the addon waits. ePays receives and runs the request, as when the live
  server answered too late. `Shop.holdAnswers()` creates the flag.
- **Changed answers.** While a test has rules (`Shop.epaysAnswers()`, `.state/answers_<shop>.json`),
  the forwarder ends TLS itself, with its own certificate that Odoo also trusts. It still sends each
  request to the real API, and changes only what the rules name: fields of a payment, a failed read, a
  refused void, more pages of gateways. The API's certificate is checked on that side.
- **Time.** A test moves the dates of its own transaction in the database: a link about to expire, a
  payment old enough for the scheduled check. That check runs only when a test calls it.
- **The shop's address.** Odoo is opened on `127.0.0.1`, not `localhost`: the local ePays API sends
  HSTS for `localhost`, after which the browser opens the shop only over HTTPS.
- **The customer.** The admin pays: a provider in Localhost mode cannot be published, so only staff
  see it. `docker/configure.py` gives the admin an address in Bahrain (`E2E_CUSTOMER_COUNTRY`), as a
  gateway can be limited to some countries.
- **Isolation.** Each test first cancels the admin's open carts and takes the payments of earlier tests
  out of the scheduled check, and one test runs at a time on a shop. The shops share one ePays
  merchant, so each numbers its orders with its own prefix: the orphan cleanup goes by order number.

## Known limits

- **MPGS's risk rules.** Its test merchant blocks a card that pays too often in a short time. The
  tests take turns over four test cards, and a test whose card is blocked is skipped with that reason,
  not failed: `npm run report` shows it. Several runs in an hour will skip more and more; a skipped
  test can be run alone later (`npx playwright test -g "<name>"`).
  `EPAYS_E2E_CARDS=2223000000000007,4012000033330026` pays with those cards only, e.g. while another
  suite pays with the others on the same merchant.
- **Only in the unit tests**: the exact limits that a browser adds nothing to, such as amounts that
  differ by less than a fils (S15), and variants of a scenario, such as a held order whose other
  payment is at the bank (S7).
