# Part of ePays Payment Provider. See LICENSE file for full copyright and licensing details.

import base64
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken

from odoo.exceptions import ValidationError

from odoo.addons.payment_epays import const


class EpaysApiError(ValidationError):
    """ A failed call to the ePays API.

    The message is always generic, so that it can safely reach a customer. The details of the
    failure are kept on the exception for the admin-only diagnosis of the Test connection button.
    """

    def __init__(
        self, message, *, http_status=None, error_code=None, error_message=None, details=None,
        connection_error=None, timed_out=False,
    ):
        super().__init__(message)
        # The request was sent but not answered in time: ePays may still have processed it.
        self.timed_out = timed_out
        self.http_status = http_status
        self.error_code = error_code or ''
        self.error_message = error_message or ''
        self.details = details if isinstance(details, dict) else {}
        self.connection_error = connection_error

    @property
    def reason(self):
        return self.details.get('reason') or ''

    @property
    def observed_ip(self):
        return self.details.get('observedIp')


PAYMENT_ID_RE = re.compile(const.PAYMENT_ID_PATTERN)
# What no URL of ePays holds, and a browser reads differently from `urlsplit`: it takes a backslash
# for a slash, and drops a tab or a line break.
_UNSAFE_URL_RE = re.compile(r'[\\\s\x00-\x20\x7f]')


class Unlogged(str):
    """ A text that a log does not show: Odoo's payment module logs the values of a redirect form
    with `pprint`, which prints this mask instead. The text itself is unchanged. """
    __slots__ = ()

    def __repr__(self):
        return repr(const.SECRET_MASK)


def is_payment_id(value):
    """ Return whether a value received in a public request has the format of an ePays payment id,
    after trimming. """
    return isinstance(value, str) and bool(PAYMENT_ID_RE.match(value.strip()))


def get_https_host(url):
    """ Return the host a browser opens for an https URL, in lower case.

    `urlsplit` and a browser must agree on it: `https://evil.example\\@api.epays.io/` has the host
    `api.epays.io` for the first and `evil.example` for the second, which reads a backslash as a
    slash. A URL with a backslash, a space, a control character or a user part is therefore no URL
    of ePays.

    :param str url: The URL, trimmed.
    :return: The host, or `None` if the URL is not https or can be read in two ways.
    :rtype: str|None
    """
    if not isinstance(url, str) or not url or _UNSAFE_URL_RE.search(url):
        return None
    try:
        parsed_url = urlsplit(url)
        host = parsed_url.hostname
    except ValueError:
        return None
    if parsed_url.scheme != 'https' or '@' in parsed_url.netloc or not host:
        return None
    return host.lower()


def join_references(names, max_length=const.UDF_MAX_LENGTH):
    """ Join references with commas, cutting the list at a whole reference if it is too long.

    A cut list ends with an ellipsis, e.g. `S00001, S00002, …`.

    :param list names: The references to join.
    :param int max_length: The maximum length of the result.
    :return: The joined references.
    :rtype: str
    """
    names = [name for name in names if name]
    joined = const.UDF_LIST_SEPARATOR.join(names)
    if len(joined) <= max_length:
        return joined

    suffix = const.UDF_LIST_SEPARATOR + const.UDF_ELLIPSIS
    kept = ''
    for name in names:
        candidate = f'{kept}{const.UDF_LIST_SEPARATOR}{name}' if kept else name
        if len(candidate) + len(suffix) > max_length:
            break
        kept = candidate
    if not kept:  # Not even the first reference fits: cut it.
        return names[0][:max_length - len(const.UDF_ELLIPSIS)] + const.UDF_ELLIPSIS
    return kept + suffix


def read_payment(data):
    """ Return the fields of an ePays payment under the addon's own names, the new one of a renamed
    field first (see `get_first`).

    This module is the only place that knows what ePays calls a field: a rename changes it alone.

    :param dict data: A payment, as the `data` of the v2 payment details or as a listed item.
    :return: The fields; `page_lang` is `None` unless ePays reports `en` or `ar`.
    :rtype: dict
    """
    custom_fields = data.get('customFields')
    custom_fields = custom_fields if isinstance(custom_fields, dict) else {}
    page_lang = data.get('paymentLang')
    return {
        'payment_id': data.get('paymentId'),
        'redirect_url': data.get('redirect'),
        'amount': data.get('amount'),
        'currency': data.get('currency'),
        'status': data.get('status'),
        'result': data.get('result'),
        'transaction_id': data.get('transactionId'),
        'gateway_reference': data.get('gatewayReference'),
        'response_code': data.get('responseCode'),
        'subscription_id': get_first(data, 'subscriptionId', 'gatewayId'),
        'gateway_response': data.get('gatewayResponse'),
        'created_at': data.get('createdAt'),
        'completed_at': get_first(data, 'completedAt', 'paidAt'),
        'page_lang': page_lang if page_lang in ('en', 'ar') else None,
        'notify_url': data.get('notifyUrl'),  # Since 2026-11-11, and not listed.
        'udf2': custom_fields.get('udf2'),
        'udf3': custom_fields.get('udf3'),
        'listed_udf2': data.get('udf2'),
        'listed_udf3': data.get('udf3'),  # Listed since 2026-11-16: `None` on an older server.
    }


def read_payment_list(data):
    """ Return the payments of `GET /api/v2/Payments`. """
    payments = data.get('payments')
    return [payment for payment in payments if isinstance(payment, dict)] \
        if isinstance(payments, list) else []


def to_int(value):
    """ Return the value as an integer, or 0 if it is not one. ePays may send ids as strings. """
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def read_gateway(gateway):
    """ Return the fields of a gateway of `GET /api/v2/gateways` under the addon's own names.

    :param dict gateway: A gateway of the response.
    :return: The fields, as trimmed strings, except `type_id`: a number, 0 if there is none.
    :rtype: dict
    """
    return {
        'ref': str(get_first(gateway, 'subscriptionId', 'merchantGateway') or '').strip(),
        'type_id': to_int(get_first(gateway, 'gatewayTypeId', 'gatewayId')),
        'name': str(gateway.get('gatewayName') or '').strip(),
        'class': str(gateway.get('gatewayClass') or '').strip(),
        'template': str(gateway.get('gatewayTemplate') or '').strip(),
        'status': str(gateway.get('status') or '').strip(),
    }


def is_checkout_gateway(gateway):
    """ Return whether a gateway takes payments at checkout, unlike an integration (Zoho, Odoo).

    :param dict gateway: The fields of the gateway, from `read_gateway`.
    :rtype: bool
    """
    if gateway['class']:
        return gateway['class'].lower() not in const.NON_CHECKOUT_GATEWAY_CLASSES
    if gateway['template']:
        return True  # Integrations have none.
    return gateway['type_id'] not in const.NON_CHECKOUT_GATEWAY_TYPES


def get_gateway_method_code(gateway):
    """ Return the code of the payment method that opens a gateway directly.

    :param dict gateway: The fields of the gateway, from `read_gateway`.
    :return: The code, or `None` for a gateway this version does not know.
    :rtype: str|None
    """
    if gateway['template']:
        return const.GATEWAY_TEMPLATE_PAYMENT_METHOD_CODES.get(gateway['template'].upper())
    return const.GATEWAY_TYPE_PAYMENT_METHOD_CODES.get(gateway['type_id'])


def read_gateway_page(data):
    """ Return a page of `GET /api/v2/gateways`.

    :param dict data: The `data` of the response.
    :return: The gateways, and the cursor of the next page, if any.
    :rtype: tuple[list, str|None]
    """
    gateways, cursor = data.get('gateways'), data.get('nextCursor')
    return (
        gateways if isinstance(gateways, list) else [],
        cursor if cursor and isinstance(cursor, str) else None,
    )


def read_api_data(body):
    """ Return the `data` of a successful response envelope, or an empty dict. """
    data = body.get('data')
    return data if isinstance(data, dict) else {}


def get_loggable_data(data):
    """ Return the `data` of a response as a log may hold it: the URL of the payment page is a
    bearer link, and whoever reads the log could open it.

    :param dict data: The `data` of the response.
    :return: The data, with that URL masked.
    :rtype: dict
    """
    if 'redirect' not in data:
        return data
    return {**data, 'redirect': const.SECRET_MASK}


def get_notified_payment_id(notification_data):
    """ Return the payment id of a return or a notification from ePays, as it was received. """
    return notification_data.get('paymentId')


def get_response_description(payment_data, lang='en'):
    """ Return the response description in the given language, falling back to the other one.

    :param dict payment_data: The `data` of the v2 payment details.
    :param str lang: `en` or `ar`.
    :return: The description, or an empty string.
    :rtype: str
    """
    description = payment_data.get('responseDescription')
    if isinstance(description, dict):
        other_lang = 'ar' if lang == 'en' else 'en'
        text = description.get(lang) or description.get(other_lang)
    else:
        text = description
    return str(text).strip() if text else ''


def apply_void(payment_data, void_data):
    """ Return the payment details once ePays voided the payment.

    :param dict payment_data: The `data` of the v2 payment details, read before the void.
    :param dict void_data: The `data` of the response to the void.
    :return: The details, with the status of a voided payment.
    :rtype: dict
    """
    voided = dict(payment_data, **{
        key: value for key, value in void_data.items() if not is_empty(value)
    })
    voided['status'] = 'Voided'
    return voided


def get_payment_state(payment_data):
    """ Map the payment details returned by ePays to a transaction state.

    The canonical `status` field takes precedence. When it is absent (an ePays server that predates
    it), the raw `result` field is folded with the same table.

    :param dict payment_data: The `data` of the v2 payment details.
    :return: The target state (`pending`, `done`, `error` or `cancel`), `refunded`, or `None` if
             the value is not recognised, and the value that was mapped.
    :rtype: tuple[str|None, str]
    """
    value = payment_data.get('status')
    if value is None or (isinstance(value, str) and not value.strip()):
        value = payment_data.get('result')
    value = '' if value is None else str(value)
    normalized_value = value.strip().lower()
    for state, statuses in const.PAYMENT_STATUS_MAPPING.items():
        if normalized_value in statuses:
            return state, value.strip()
    return None, value.strip()


def is_encrypted(value):
    """ Return whether a stored master key is in the encrypted format. """
    return isinstance(value, str) and value.startswith(const.SECRET_PREFIX)


def _get_cipher(key_material):
    """ Return the cipher of a secret key material, derived for this one purpose.

    :raise ValueError: Without key material: a key derived from nothing would be the same on every
                       server, and no secret.
    """
    if not key_material:
        raise ValueError("no encryption key")
    digest = hashlib.sha256(f'payment_epays|{key_material}'.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plain, key_material):
    """ Encrypt a master key, so that the database only ever holds ciphertext.

    :param str plain: The master key.
    :param str key_material: The secret the encryption key is derived from.
    :return: The stored value.
    :rtype: str
    :raise ValueError: Without key material.
    """
    return const.SECRET_PREFIX + _get_cipher(key_material).encrypt(plain.encode()).decode()


def decrypt_secret(stored, key_material):
    """ Decrypt a stored master key.

    A value that is not encrypted was written to the database directly, and is returned as it is:
    refusing it would stop the payments. The provider form warns about it and the scheduled check
    encrypts it (`_epays_encrypt_clear_secrets`).

    :param str stored: The stored value.
    :param str key_material: The secret the encryption key is derived from.
    :return: The master key, or `None` if it cannot be decrypted (the secret changed, or there
             is none).
    :rtype: str|None
    """
    if not is_encrypted(stored):
        return stored
    try:
        token = stored[len(const.SECRET_PREFIX):].encode()
        return _get_cipher(key_material).decrypt(token).decode()
    except (InvalidToken, ValueError):
        return None


def _fit_order_line(item, decimals):
    """ Return the line of an item, sent once with its total if a unit price cannot divide it.

    :param dict item: The item, see `get_order_lines`.
    :param int decimals: The decimals of the charged currency.
    :return: The line, as ePays reads it.
    :rtype: dict
    """
    name, quantity = item['name'], item['quantity']
    unit_price, remainder = divmod(item['total'], quantity)
    if remainder:
        name, quantity, unit_price = f"{name} × {quantity}", 1, item['total']
    line = {
        'name': name[:const.TEXT_MAX_LENGTH],
        'quantity': quantity,
        'unitPrice': format_minor_units(unit_price, decimals),
    }
    if item.get('sku'):
        line['sku'] = item['sku'][:const.TEXT_MAX_LENGTH]
    return line


def get_order_lines(items, shipping, charged, decimals):
    """ Return the order lines to send to ePays, or `None` if they cannot add up to the charge.

    Tabby recomputes what it charges from them: the sum of `unitPrice × quantity` plus
    `shippingAmount` (tax and discount are not added). So they are sent only when that sum equals
    the charged amount exactly; otherwise ePays keeps the amount. A line whose total does not divide
    by its quantity is sent once, with its line total.

    :param list items: The items, as dicts with `name`, `quantity`, `sku` and `total`, their total
                       in minor units of the charged currency.
    :param int shipping: The shipping, in minor units.
    :param int charged: The amount charged, in minor units.
    :param int decimals: The decimals of the charged currency.
    :return: The lines, as ePays reads them.
    :rtype: list[dict]|None
    """
    if not items or any(item['total'] < 0 for item in items):
        return None
    if shipping + sum(item['total'] for item in items) != charged:
        return None
    return [_fit_order_line(item, decimals) for item in items]


def get_amount_mismatches(payment_data, amount, currency_name, decimals):
    """ Return which of the amount and the currency ePays reports differ from the charge.

    :param dict payment_data: The `data` of the v2 payment details.
    :param float amount: The amount charged.
    :param str currency_name: The currency charged.
    :param int decimals: The decimals of the charged currency, at which amounts are compared.
    :return: `amount` and/or `currency`, or an empty list if both match.
    :rtype: list[str]
    """
    mismatches = []
    try:
        reported = float(payment_data.get('amount'))
    except (TypeError, ValueError):
        reported = None
    if reported is None or not math.isfinite(reported) \
            or to_minor_units(reported, decimals) != to_minor_units(amount, decimals):
        mismatches.append('amount')
    if str(payment_data.get('currency') or '').strip().upper() != currency_name:
        mismatches.append('currency')
    return mismatches


def has_reference_mismatch(payment_data, udf2, udf3):
    """ Return whether the references ePays reports differ from the ones sent.

    The check is skipped when ePays does not return `customFields`.

    :param dict payment_data: The `data` of the v2 payment details.
    :param str udf2: The sales orders sent.
    :param str udf3: The invoices sent.
    :return: Whether a reference differs, after trimming.
    :rtype: bool
    """
    custom_fields = payment_data.get('customFields')
    if not isinstance(custom_fields, dict):
        return False
    return any(
        str(custom_fields.get(key) or '').strip() != (sent_value or '').strip()
        for key, sent_value in (('udf2', udf2), ('udf3', udf3))
    )


def get_api_failure(is_ok, body):
    """ Return the `error` of a failed response of the ePays API.

    A response fails on an HTTP error, a body that is not a JSON object, or the `ERROR` envelope,
    which ePays can send with HTTP 200.

    :param bool is_ok: Whether the HTTP status is a success.
    :param body: The parsed body of the response, or `None` if it was not JSON.
    :return: What ePays said, as arguments of `EpaysApiError`, or `None` if the request succeeded.
    :rtype: dict|None
    """
    is_object = isinstance(body, dict)
    if is_ok and is_object and str(body.get('status', '')).upper() != 'ERROR':
        return None
    error = body.get('error') if is_object else None
    error = error if isinstance(error, dict) else {}
    return {
        'error_code': error.get('code'),
        'error_message': error.get('message'),
        'details': error.get('details'),
    }


def to_minor_units(amount, decimals):
    """ Return an amount in minor units (e.g. fils), which add up exactly, unlike floats. """
    return round(amount * 10 ** decimals)


def format_minor_units(amount, decimals):
    """ Return minor units as the decimal string ePays reads, e.g. `12.500`. """
    return f'{amount / 10 ** decimals:.{decimals}f}'


def is_at_bank(payment_data):
    """ Return whether the customer submitted the payment and the gateway has not answered yet.

    ePays reports `inFlight` while it can no longer stop the customer's money, and refuses to void
    the payment. Older servers do not send it, and set `transactionId` when the customer pays: a
    void does not stop such a payment, as the bank's answer can still take the money on a voided
    payment. `transactionId` can stay empty until the gateway answers, e.g. in the BenefitPay
    wallet, so a payment voided during 3-D Secure cannot be told apart on those servers. A declined
    payment can be `inFlight` too, as ePays lets its customer pay again on the same link; its
    `transactionId` is the one of the decline.

    :param dict payment_data: The `data` of the v2 payment details.
    :return: Whether the customer's money may be moving.
    :rtype: bool
    """
    state = get_payment_state(payment_data)[0]
    if state == 'pending' and not is_empty(payment_data.get('transactionId')):
        return True
    return state in ('pending', 'error') and payment_data.get('inFlight') is True


def has_approved_code(payment_data):
    """ Return whether the gateway approved the payment's money, whatever its status says.

    :param dict payment_data: The `data` of the v2 payment details.
    :return: Whether its response code is the approved one.
    :rtype: bool
    """
    return str(payment_data.get('responseCode') or '').strip() == const.APPROVED_RESPONSE_CODE


def parse_json(value):
    """ Return the value parsed as JSON, or `None` if it is empty or not valid JSON. """
    if not value:
        return None
    try:
        return json.loads(value)
    except ValueError:
        return None


def humanize_key(key):
    """ Turn a camelCase key into a label, e.g. `cardBrand` into `Card Brand`. """
    if key in const.GATEWAY_RESPONSE_LABELS:
        return const.GATEWAY_RESPONSE_LABELS[key]
    words = re.sub(r'(?<=[a-z0-9])(?=[A-Z])|[_\-]+', ' ', str(key)).split()
    return ' '.join(word[:1].upper() + word[1:] for word in words)


def get_first(data, *keys):
    """ Return the first value that carries information among `keys`, e.g. a v2 field and the name
    it had before.

    ePays renamed v2 fields on 2026-10-18 (`gatewayId` and `merchantGateway` became
    `subscriptionId`, the gateway type `gatewayId` became `gatewayTypeId`, `paidAt` became
    `completedAt`). A server not updated yet still sends the former names, so both are read, the
    new one first.

    :param dict data: The data received from ePays.
    :param str keys: The field names, the current one first.
    :return: The value, or `None`.
    """
    for key in keys:
        value = data.get(key)
        if not is_empty(value):
            return value
    return None


def parse_datetime(value):
    """ Return an ePays timestamp as an aware UTC datetime.

    ePays writes ISO 8601 with an offset, e.g. `2026-10-19T22:52:33+03:00`; a timestamp without one
    is in Bahrain time.

    :param str value: The timestamp.
    :return: The datetime in UTC, or `None` if the value is not a timestamp.
    :rtype: datetime|None
    """
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = (parsed - const.EPAYS_TIMEZONE_OFFSET).replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def humanize_status(status):
    """ Return a v2 status as a reader expects it: ePays sends `completed` since 2026-10-18 (snake
    case), `Completed` before.

    :param str status: The `status` of the payment details.
    :return: The status, capitalised when ePays sent it in lower case.
    :rtype: str
    """
    text = str(status).strip().replace('_', ' ')
    return text[:1].upper() + text[1:] if text.islower() else text


def is_empty(value):
    """ Return whether a value carries no information. `0` and `False` are information. """
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, dict)):
        return not value
    return False


def format_value(value):
    """ Format a JSON value for display on a single line. """
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value).strip()


def get_gateway_response_lines(gateway_response):
    """ Return the gateway response as a list of (label, value) pairs, skipping empty values.

    :param dict gateway_response: The `gatewayResponse` object of the v2 payment details.
    :return: The humanised lines, in the order ePays sent them.
    :rtype: list[tuple[str, str]]
    """
    if not isinstance(gateway_response, dict):
        return []
    return [
        (humanize_key(key), format_value(value))
        for key, value in gateway_response.items()
        if not is_empty(value)
    ]
