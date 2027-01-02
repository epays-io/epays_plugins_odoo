# Security

## Reporting a vulnerability

Email **info@epays.io** with "Security: ePays for Odoo" in the subject. Include the version, the steps
to reproduce, and the impact. Do not open a public issue. We answer within five working days.

## What the addon guarantees

- **Orders complete only on a verified payment.**
  - The return route and the ePays notification only identify a payment, and the transaction is found
    by the payment id stored when it was created, with its environment.
  - The status is read from ePays.
  - Amount, currency and the order and invoice numbers must match. A refunded or unrecognised status
    never completes an order, nor does a payment made on a test server once the mode is Production.
- **The master keys:**
  - are stored encrypted (Fernet, prefix `epays1:`), with a key derived for this one purpose. A
    key written to the database directly, without encryption, is reported on the provider form
    and encrypted by the scheduled check;
  - never reach a browser: reads return `********`, and saving the mask keeps the stored key;
  - cannot be searched, grouped, sorted or exported;
  - never appear in a log or an error message;
  - are never replaced by another key: one that can no longer be read warns the administrator, and
    ePays is not offered until it is entered again;
  - go to their own server only: the production key to production, and Sandbox and Localhost mode
    use the sandbox pair alone. Without it ePays is not offered in those modes, and the provider
    form says why; nothing copies the production pair there;
  - are never sent half: without both credentials of the mode, no request leaves;
  - are not saved on a server that has no encryption key at all;
  - can only be changed by Settings administrators, and are refused over plain HTTP outside Localhost
    mode and a local server. Behind a proxy, its `X-Forwarded-Proto` header counts only when Odoo
    runs with `proxy_mode`;
  - are cleared on neutralised copies of the database.
- **Outbound calls** go only to the fixed ePays URL of the mode, over verified https. Redirects are
  refused, so the key is never resent elsewhere. The only other calls are the public IP services of
  *Find this server's IP address*, which carry no credential.
- **The public routes:**
  - validate their input (payment id format, a fixed list of environments);
  - take a payment id for no secret, as ePays draws nine random digits: on it alone they read ePays
    and apply the result, and show nothing of the order;
  - redirect only to Odoo's status page;
  - call ePays at most five times a minute per payment attempt, failed calls included, in each Odoo
    process;
  - start at most five payments a minute per order or invoice, in each Odoo process, and create no
    new payment while ten replaced ones can still be paid, as each retry reads them all;
  - share one budget with all the shop's customers: every request to ePays is counted per minute
    in a table all workers read, and customers' requests stop at 150 a minute. A payment start is
    then refused before any call, and a read is left to the scheduled check, which has its own 90
    a minute. The administrator's actions are counted and never refused;
  - log nothing from the request before it is checked;
  - expose nothing outside the customer's own session.
- **The payment page URL** is a bearer link, so it is kept to system administrators and out of the
  logs, Odoo's own log of the redirect form included. It is accepted only as an https address on the
  ePays server of the mode that a browser reads the same way: no backslash, space, control character
  or user name.
- **The return address sent to ePays** follows the request's host only when that is the merchant
  domain, one of its sub-domains, that domain without `www.`, or an address set in Odoo
  (`web.base.url`, a website's domain). Another host gets the configured address. The Merchant
  Domain is required: a provider cannot be enabled without it, and one without it is not offered
  and sends nothing to ePays.
- **Companies are kept apart**: providers, gateways and unanswered payment requests follow the
  company of their provider.
- **ePays data** (gateway names, decline reasons, gateway responses) is escaped wherever it is shown.
- **Customer data** in requests and responses is written to the log at DEBUG level only.

## Risks the addon cannot remove

- **A key in the database does not survive a full dump.** Without an encryption key of your own, the
  master keys are encrypted with Odoo's `database.secret`, which is in the same database. Set
  `epays_encryption_key` in `odoo.conf`, or the `EPAYS_ENCRYPTION_KEY` environment variable.
- **A short encryption key can be guessed.** The key is hashed once, not stretched. Use a random
  value of at least 32 characters (`python3 -c "import secrets; print(secrets.token_urlsafe(32))"`).
- **Odoo answers any host name its proxy lets through.** The addon does not build ePays's return
  address from an unknown one, but Odoo's own links and emails can. Have the proxy refuse other
  names.
- **Anyone who can run code on the server** (a custom module, Studio server actions, file access) can
  read the keys, as with any addon. Keep administrator accounts to the people who need them.
- **Debug log levels.** With `--log-level=debug_rpc` or `debug_rpc_answer`, Odoo itself logs the values
  an administrator saves, including a new master key. Keep the log at INFO or above in production.
- **The call budget protects ePays and the licence, not the shop's availability.** The limits per
  payment and per order are kept by each Odoo process, and the shop's budget of 150 customer calls
  a minute is shared by all its customers: a visitor with many carts can use it up, and other
  customers are then asked to try again in a minute. The scheduled check and the administrator are
  not affected, so payments already made are still confirmed. No money is at risk. Limit requests
  per visitor at the proxy.
- **A void is best effort.** A customer can keep paying while a page is open, and ePays can complete a
  payment that was voided. The addon keeps those payments, acts on what ePays reports, and a customer
  whose payment ePays shows as with the bank waits for the answer instead of paying again. A payment
  voided during 3-D Secure shows nothing of the kind on an ePays server that does not withhold its
  charge, so a customer can still pay twice: the merchant is told to refund the second payment on
  ePays. A late payment that no longer matches the order is not recorded either: the order waits for
  the merchant, who releases it with *Allow a New Payment*. A payment on a cancelled order is refused
  and left for a refund.
- **A refund made on ePays does not reach Odoo.** Refunds are out of scope for this version.
- **Uninstalling drops the ePays columns of the transactions.** Odoo removes a module's fields with it.
  The internal notes on sales orders and invoices stay, with the payment details.
