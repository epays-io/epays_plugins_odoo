# Part of ePays Payment Provider. See LICENSE file for full copyright and licensing details.

from datetime import timedelta

# The ePays servers the provider can use (its mode), and their base URLs. The mode is stored on
# every transaction and gateway row as its environment.
API_URLS = {
    'production': 'https://api.epays.io',
    'sandbox': 'https://testapi.epays.io',
    # An ePays API running on the Odoo server itself, for development.
    'localhost': 'https://localhost:7124',
}
ENVIRONMENTS = [
    ('production', "Production"),
    ('sandbox', "Sandbox"),
    ('localhost', "Localhost"),
]

# Public services that answer with the IP address a request comes from, over https, as plain text.
# Used to show the admin this server's public IP address when ePays cannot tell it.
IP_ECHO_URLS = (
    'https://api.ipify.org',
    'https://icanhazip.com',
)

# The system parameter holding this server's public IP address, as last found. It describes the
# server, not a provider, and must not be a column of payment.provider: a new column there makes
# Apps > Upgrade fail, as Odoo recomputes the providers' colour before the column exists.
SERVER_IP_PARAM = 'payment_epays.server_ip'

# The system parameter holding the id of the last transaction the scheduled check read, when it ran
# out of time: the next run goes on from there. Absent when every transaction had its turn.
CRON_POSITION_PARAM = 'payment_epays.cron_position'

# The API paths used by the addon.
PAYMENTS_PATH = '/api/v2/Payments'
ACKNOWLEDGEMENT_ENDPOINT = '/acknowledgement'
GATEWAYS_PATH = '/api/v2/gateways'

# A request from these hosts stays on the machine, so a master key saved over http crosses no
# network.
LOCAL_HOSTS = ('localhost', '127.0.0.1')

# The shop's landing route after a payment (website_sale), and where a customer whose ePays payment
# failed or was cancelled is sent instead: back to the payment step, with the cart kept, and the
# query parameter that makes the page show why.
SHOP_LANDING_ROUTE = '/shop/payment/validate'
SHOP_PAYMENT_ROUTE = '/shop/payment'
FAILURE_QUERY_PARAM = 'epays_failed'

# The key under which the return route passes the environment named in its URL to the transaction
# lookup.
NOTIFICATION_ENVIRONMENT_KEY = 'epays_environment'

# The timeout of every request made to the ePays API, in seconds.
REQUEST_TIMEOUT = 10
# Creating a payment can take longer: ePays opens the gateway sessions. A slow answer no longer
# blocks the next attempt, which has its own idempotency key (`_epays_get_idempotency_key`).
PAYMENT_REQUEST_TIMEOUT = 30
# The calls that follow the post-processing are shorter: the customer's status page waits on them,
# and a failure only leaves a payment unacknowledged, or open until its link expires.
POST_PROCESSING_TIMEOUT = 5

# The credentials of a provider, and among them the secrets. A secret never leaves the server:
# reading it returns SECRET_MASK once it is set, and writing SECRET_MASK back keeps the stored
# value.
CREDENTIAL_FIELDS = (
    'epays_api_id', 'epays_master_key', 'epays_sandbox_api_id', 'epays_sandbox_master_key',
)
SECRET_FIELDS = ('epays_master_key', 'epays_sandbox_master_key')
# The API ID and master key of each mode: Sandbox and Localhost share the sandbox pair, and the
# production pair is sent to the production server only.
CREDENTIAL_FIELDS_BY_ENVIRONMENT = {
    'production': ('epays_api_id', 'epays_master_key'),
    'sandbox': ('epays_sandbox_api_id', 'epays_sandbox_master_key'),
    'localhost': ('epays_sandbox_api_id', 'epays_sandbox_master_key'),
}
SECRET_MASK = '********'
# What starts a master key encrypted at rest, as in the WooCommerce plugin. The `odoo.conf` option
# and the environment variable holding the encryption key; without either, `database.secret`, which
# is in the same database, so only a configured key protects a master key from a full dump.
SECRET_PREFIX = 'epays1:'
ENCRYPTION_KEY_OPTION = 'epays_encryption_key'
ENCRYPTION_KEY_VARIABLE = 'EPAYS_ENCRYPTION_KEY'
# A configured encryption key is hashed once, not stretched: a shorter one can be guessed from a
# database dump, so the provider form warns about it.
ENCRYPTION_KEY_MIN_LENGTH = 32

# The only currency ePays takes payments in (ISO 4217). A payment in another currency is converted
# to it with Odoo's exchange rate before it is sent to ePays.
CHARGE_CURRENCY = 'BHD'
# Where the rate of a converted payment comes from, recorded with it for the merchant. Odoo's own
# rates are the only source: its multi-currency is built in, there are no plugins to read.
RATE_SOURCE = 'Odoo'

# The code of the single "ePays" payment method, with which the customer chooses the payment
# method on the ePays page.
PRIMARY_PAYMENT_METHOD_CODE = 'epays'

# The brands displayed next to the "ePays" payment method.
PRIMARY_PAYMENT_METHOD_BRAND_CODES = {
    'epays_brand_visa',
    'epays_brand_mastercard',
    'epays_brand_benefit',
    'epays_brand_benefit_pay',
    'epays_brand_apple_pay',
    'epays_brand_google_pay',
    'epays_brand_samsung_pay',
    'epays_brand_tabby',
}

# The payment methods that open one ePays gateway directly. The admin activates them.
INDIVIDUAL_PAYMENT_METHOD_CODES = (
    'epays_card',
    'epays_benefit',
    'epays_benefit_pay',
    'epays_apple_pay',
    'epays_google_pay',
    'epays_samsung_pay',
    'epays_tabby',
)

# Every payment method of the addon offered at checkout (the brands are not offered on their own).
EPAYS_METHOD_CODES = {PRIMARY_PAYMENT_METHOD_CODE, *INDIVIDUAL_PAYMENT_METHOD_CODES}

# The codes of the payment methods to activate when ePays is activated: only the single "ePays"
# option and its brands.
DEFAULT_PAYMENT_METHOD_CODES = {PRIMARY_PAYMENT_METHOD_CODE} | PRIMARY_PAYMENT_METHOD_BRAND_CODES

# The default payment method of an ePays gateway, by its template: the same name on every server.
GATEWAY_TEMPLATE_PAYMENT_METHOD_CODES = {
    'BENEFIT': 'epays_benefit',  # Benefit debit card.
    'HOSTED_SESSION': 'epays_card',
    'GOOGLE_PAY': 'epays_google_pay',
    'APPLE_PAY': 'epays_apple_pay',
    'TABBY': 'epays_tabby',
    'BENEFIT_PAY': 'epays_benefit_pay',
    'SAMSUNG_PAY': 'epays_samsung_pay',
}

# The same by gateway type id, for a gateway listed without a template. Each server numbered the
# types added after the first ones itself: Samsung Pay is 8 on one and 9 on another.
GATEWAY_TYPE_PAYMENT_METHOD_CODES = {
    1: 'epays_benefit',  # Benefit debit card.
    2: 'epays_card',
    3: 'epays_google_pay',
    4: 'epays_apple_pay',
    5: 'epays_tabby',
    6: 'epays_benefit_pay',
    8: 'epays_samsung_pay',
    9: 'epays_samsung_pay',
}

# Pages of `GET /api/v2/gateways` read by a sync, of 100 gateways each.
GATEWAY_SYNC_MAX_PAGES = 10
GATEWAY_SYNC_PAGE_SIZE = 100

# ePays gateways that are integrations rather than checkout payment methods: by their class, or by
# their type id if they are listed without one.
NON_CHECKOUT_GATEWAY_CLASSES = {'zoho', 'odoo'}
NON_CHECKOUT_GATEWAY_TYPES = {7, 8}

# The status of an ePays gateway that can take payments.
ACTIVE_GATEWAY_STATUS = 'active'

# Mapping of transaction states to ePays payment statuses.
# The values are compared case-insensitively after trimming. They cover both the canonical `status`
# field of the v2 payment details and the raw `result` field that older ePays servers return alone.
# Any value not listed here (including `SUCCESS` and `Unknown`) leaves the transaction untouched.
# `refunded` is not a transaction state: the money went back, so it never completes an order (see
# `payment.transaction._epays_apply_payment_details`).
PAYMENT_STATUS_MAPPING = {
    'pending': ('pending', '3ds authentication initiated'),
    'done': ('completed', 'captured', 'approved'),
    'refunded': ('refunded',),
    'error': ('failed', 'declined', 'error'),
    'cancel': ('cancelled', 'canceled', 'expired', 'voided'),
}

# The transaction states that count as paid, as in Odoo's `amount_paid`.
PAID_TRANSACTION_STATES = ('authorized', 'done')

# The response code of a payment the gateway approved: ePays completes a payment only with it.
APPROVED_RESPONSE_CODE = '00'

# ePays interprets `expiryDate` in Bahrain time (UTC+3, no daylight saving time).
EPAYS_TIMEZONE_OFFSET = timedelta(hours=3)
EPAYS_DATETIME_FORMAT = '%Y-%m-%dT%H:%M:%S'

# The default validity of a payment link, in minutes.
DEFAULT_LINK_EXPIRY_MINUTES = 60

# An exchange rate older than this may no longer be right: the provider form says so.
RATE_STALE_AFTER = timedelta(days=7)

# The description and the texts of the order lines sent to ePays are limited to this length.
TEXT_MAX_LENGTH = 255

# The size of the ePays custom field columns used by the addon (`udf2` and `udf3` are varchar(255)).
UDF_MAX_LENGTH = 255
UDF_LIST_SEPARATOR = ', '
UDF_ELLIPSIS = '…'

# When the customer pays the same order again, the earlier ePays payment is reused only if its link
# stays valid at least this long.
REUSE_MIN_REMAINING_VALIDITY = timedelta(minutes=5)

# The polling cron picks transactions from the minimum age, and still open ones up to the maximum: a
# declined one has its own limit, the expiry of its link, and a cancelled one `epays_watch_until`.
CRON_MIN_AGE = timedelta(minutes=5)
CRON_MAX_AGE = timedelta(days=3)
# How often it runs, as in `data/ir_cron.xml`.
CRON_INTERVAL = timedelta(minutes=15)
# Odoo kills a worker whose scheduled jobs take longer than `limit_time_real_cron` (by default
# `limit_time_real`, 120 seconds), and the next run would start over. The time a worker waited for
# work, up to 69 seconds, counts too, so about 50 are left. The check therefore stops by itself
# after this many seconds, or what a lower limit leaves, but not before the minimum. The call in
# progress then still ends.
CRON_WORKER_WAIT = 70
CRON_MAX_TIME = 40
CRON_MIN_TIME = 10
# The part of that time for reading payments, and for each of the two other steps: voiding orphans
# and post-processing.
CRON_POLL_SHARE = 0.5
CRON_STEP_SHARE = 0.25
# When it stops with payments left to read, it runs again after this long. Odoo drops the triggers
# that are due when a job ends, so one for right now would be lost.
CRON_FOLLOW_UP_DELAY = timedelta(minutes=1)
# A payment still pending this long after its link expired is voided on ePays.
CRON_VOID_GRACE_PERIOD = timedelta(minutes=30)
# ePays cannot always stop a customer who is already past its payment page: a payment voided or
# cancelled while it reaches the bank can still be charged, and ePays then reports it completed,
# and a server without `inFlight` does so for one voided during 3-D Secure too. Its status is the
# truth, so a cancelled transaction keeps being read for this long, or until its link would have
# expired if that is later, and for `CRON_MAX_AGE` from then if it was with the gateway. ePays's
# notification is answered at any age.
LATE_CHARGE_WINDOW = timedelta(hours=2)
# Public routes may make Odoo call ePays: at most this many reads of a payment in this many seconds,
# so that a script cannot keep Odoo's workers and ePays's rate limit busy.
FETCH_LIMIT = 5
FETCH_LIMIT_WINDOW = 60
# Starting a payment is a public route too: each click on Pay makes Odoo call ePays, which counts
# the calls of all the shop's customers together, by the address of the server. At most this many
# starts for the same documents in this many seconds, a start that fails included.
START_LIMIT = 5
START_LIMIT_WINDOW = 60
# A retry reads every replaced payment that can still be paid, so that their number decides how many
# calls one click costs. With this many on the documents, no new payment is created: the customer
# waits for their links to expire.
OPEN_ATTEMPT_LIMIT = 10
# The shop-wide budget (S32). The limits above are per payment or per order, and kept by each Odoo
# process: many carts, or many workers, could still use up the calls ePays allows the shop, and
# calls it refuses are what locks a licence. Every request to ePays is counted per clock minute in
# one table that all workers read, by kind of caller. Customers' requests (a payment start, the
# return route, the waiting page) and the scheduled check each stop at their own share, so that
# neither keeps the other from ePays; together they stay under the 300 a minute of an ePays
# server's default limit, with room for the merchant's own actions, which are counted and never
# refused. The WooCommerce plugin has the same shares.
CALLERS = [('customer', "Customers"), ('scheduler', "Scheduled check"), ('merchant', "Merchant")]
CALLER_CONTEXT_KEY = 'epays_caller'
CALL_BUDGET_WINDOW = 60
CALL_BUDGETS = {'customer': 150, 'scheduler': 90}
# Two workers counting in the same instant: the second tries again, this many times in all.
CALL_COUNT_ATTEMPTS = 5
# The counts of older minutes are deleted by the scheduled check.
CALL_COUNT_KEPT_MINUTES = 60
# What ePays accepts as a payment id: anything else in a public request is not one of its payments.
PAYMENT_ID_PATTERN = r'^[A-Za-z0-9_-]{1,64}$'
# A payment request ePays answered too late may still have created the payment: the scheduled check
# voids it once no click can still be waiting for it, and gives up after the maximum age.
UNANSWERED_REQUEST_MIN_AGE = timedelta(minutes=2)
UNANSWERED_REQUEST_MAX_AGE = timedelta(days=1)
# On an ePays server that does not list `udf3` (before 2026-11-16), an invoice's orphan is found by
# a search that can match many payments: only one ePays created this close to when the request was
# recorded is read, and voided if it is the invoice's.
UNANSWERED_REQUEST_CREATION_MARGIN = timedelta(minutes=5)
# The longest free-text search (`q`) ePays accepts on `GET /api/v2/Payments`.
PAYMENT_SEARCH_MAX_LENGTH = 100
# Finished transactions are post-processed by the cron for this long after their last state change.
CRON_POST_PROCESS_LIMIT = timedelta(days=4)

# The reasons published by ePays in `error.details.reason` of a 401 response.
AUTH_REASON_INVALID_DOMAIN = 'X002_INVALID_LICENSE_DOMAIN'
AUTH_REASON_INVALID_IP = 'X004_INVALID_LICENSE_IP'
AUTH_REASON_MISSING_LICENSE = 'X000_MISSING_LICENSE'
AUTH_REASON_TOO_MANY_ATTEMPTS = 'TOO_MANY_ATTEMPTS'

# Keys of `gatewayResponse` whose humanised label is not a plain title-cased split of the key.
GATEWAY_RESPONSE_LABELS = {
    'rrn': 'RRN',
}
