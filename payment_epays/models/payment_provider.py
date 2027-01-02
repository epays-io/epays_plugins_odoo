# Part of ePays Payment Provider. See LICENSE file for full copyright and licensing details.

import ipaddress
import logging
import os
import pprint
import re
from urllib.parse import urlencode, urlsplit

import requests

from odoo import Command, _, api, fields, models, release
from odoo.exceptions import AccessError, ValidationError
from odoo.http import request
from odoo.tools import SQL, config

from odoo.addons.payment import utils as payment_utils
from odoo.addons.payment.const import REPORT_REASONS_MAPPING
from odoo.addons.payment_epays import const
from odoo.addons.payment_epays import utils as epays_utils
from odoo.addons.payment_epays.utils import EpaysApiError

_logger = logging.getLogger(__name__)

# Whitespace and control characters: never part of a credential, and invalid in an HTTP header.
_INVALID_CREDENTIAL = re.compile(r'[\s\x00-\x1f\x7f]')


class PaymentProvider(models.Model):
    _inherit = 'payment.provider'

    code = fields.Selection(
        selection_add=[('epays', "ePays")], ondelete={'epays': 'set default'}
    )

    # Credentials.
    epays_api_id = fields.Char(
        string="API ID",
        help="The API ID of the ePays merchant, used in production.",
        required_if_provider='epays',
        groups='base.group_system',
        copy=False,
    )
    epays_master_key = fields.Char(
        string="API Master Key",
        help="The API master key of the ePays merchant, used in production. Once saved, it is "
             "never shown again: enter a new key to replace it.",
        required_if_provider='epays',
        groups='base.group_system',
        copy=False,
        exportable=False,
    )
    epays_sandbox_api_id = fields.Char(
        string="Sandbox API ID",
        help="The API ID used in Sandbox and Localhost mode. The production API ID is never sent "
             "to those servers.",
        groups='base.group_system',
        copy=False,
    )
    epays_sandbox_master_key = fields.Char(
        string="Sandbox API Master Key",
        help="The API master key used in Sandbox and Localhost mode. The production master key "
             "is never sent to those servers. Once saved, it is never shown again.",
        groups='base.group_system',
        copy=False,
        exportable=False,
    )
    epays_merchant_domain = fields.Char(
        string="Merchant Domain",
        help="The domain registered on the ePays licence, e.g. shop.example.com. It is required: "
             "ePays checks it on every request, and customers are returned to this domain, one of "
             "its sub-domains or an address configured in Odoo only.",
    )
    epays_mode = fields.Selection(
        string="Mode",
        help="The ePays server that takes the payments. Production takes real payments and is the "
             "only mode allowed when the provider is Enabled. Sandbox and Localhost (an ePays API "
             "running on this server, for development) send test payments with the sandbox "
             "credentials, which they require.",
        selection=const.ENVIRONMENTS,
        default='production',
    )
    epays_api_url = fields.Char(
        string="API URL", compute='_compute_epays_api_url',
    )
    # Not stored on the provider: see `const.SERVER_IP_PARAM`.
    epays_server_ip = fields.Char(
        string="This Server's IP Address",
        help="The public IP address this Odoo server calls ePays from, as last found by \"Find "
             "this server's IP address\" or the connection test. Your ePays licence must list it.",
        compute='_compute_epays_server_ip',
        groups='base.group_system',
    )

    # Options.
    epays_payment_lang = fields.Selection(
        string="Payment Page Language",
        help="The language of the ePays payment page. \"Customer's language\" uses the language "
             "of the website, then the language of the customer.",
        selection=[
            ('customer', "Customer's language"),
            ('en', "English"),
            ('ar', "Arabic"),
        ],
        default='customer',
    )
    epays_link_expiry = fields.Integer(
        string="Payment Link Expiry (minutes)",
        help="How long the customer has to complete the payment on the ePays page.",
        default=const.DEFAULT_LINK_EXPIRY_MINUTES,
    )
    epays_send_customer_details = fields.Boolean(
        string="Send Customer Details",
        help="Send the customer's name, email, phone and address to ePays.",
        default=True,
    )
    epays_warnings = fields.Text(
        string="ePays Warnings",
        help="What the administrator should know about this provider now.",
        compute='_compute_epays_warnings',
        groups='base.group_system',
    )
    epays_gateway_ids = fields.One2many(
        string="ePays Gateways",
        help="The gateways the merchant subscribed to on ePays, as last synced.",
        comodel_name='payment.epays.gateway',
        inverse_name='provider_id',
    )

    #=== COMPUTE METHODS ===#

    @api.depends('epays_mode')
    def _compute_epays_api_url(self):
        for provider in self:
            provider.epays_api_url = const.API_URLS.get(provider.epays_mode or 'production')

    def _compute_epays_server_ip(self):
        server_ip = self.env['ir.config_parameter'].sudo().get_param(const.SERVER_IP_PARAM)
        for provider in self:
            provider.epays_server_ip = server_ip or False

    @api.model
    def _epays_set_server_ip(self, server_ip):
        """ Remember this server's public IP address, for every provider. """
        self.env['ir.config_parameter'].sudo().set_param(const.SERVER_IP_PARAM, server_ip)
        self.env['payment.provider'].invalidate_model(['epays_server_ip'])

    #=== ONCHANGE METHODS ===#

    @api.onchange('state')
    def _onchange_state_epays_mode(self):
        """ Follow the state: Enabled takes real payments, so it uses Production; switching to
        Test moves a provider off Production to the sandbox. A Test provider can still be set back
        to Production by hand, e.g. for staff to try the live gateways. """
        if self.code != 'epays':
            return
        if self.state == 'enabled':
            self.epays_mode = 'production'
        elif self.state == 'test' and self.epays_mode == 'production':
            self.epays_mode = 'sandbox'

    def _compute_epays_warnings(self):
        for provider in self:
            provider.epays_warnings = '\n'.join(provider._epays_get_warnings()) or False

    def _epays_get_warnings(self):
        """ Return the warnings that apply now, once the provider is in use.

        Note: self.ensure_one()

        :return: The warnings.
        :rtype: list[str]
        """
        self.ensure_one()
        if self.code != 'epays' or self.state == 'disabled':
            return []
        warnings = []
        environment = self._epays_get_environment()
        if not self._epays_get_merchant_domain():
            warnings.append(_(
                "ePays is not offered to customers: the Merchant Domain is not set. Enter the "
                "domain registered on your ePays licence."
            ))
        # A key that is there but cannot be read has its own warning, below.
        api_id_field, key_field = const.CREDENTIAL_FIELDS_BY_ENVIRONMENT.get(
            environment, const.CREDENTIAL_FIELDS_BY_ENVIRONMENT['sandbox']
        )
        provider = self.sudo()
        if not (provider[api_id_field] or '').strip() or not provider[key_field]:
            warnings.append(_(
                "ePays is not offered to customers: %(reason)s",
                reason=self._epays_get_missing_credentials_message(environment),
            ))
        warnings += self._epays_get_stored_key_warnings()
        if self.epays_mode != 'production' and self._epays_sends_production_pair():
            warnings.append(_(
                "The sandbox credentials are the production ones, so the production master key is "
                "sent to the server of this mode. Replace them with a sandbox pair from ePays."
            ))
        own_key = self._epays_get_own_encryption_key()
        if own_key and len(own_key) < const.ENCRYPTION_KEY_MIN_LENGTH:
            warnings.append(_(
                "The encryption key of this server (epays_encryption_key) has fewer than "
                "%(length)s characters, so it can be guessed from a copy of the database. Set a "
                "random one of at least that length, then enter the master keys again.",
                length=const.ENCRYPTION_KEY_MIN_LENGTH,
            ))
        if self.state == 'test' and self.is_published and self.epays_mode == 'sandbox':
            warnings.append(_(
                "Sandbox mode is shown to customers: orders paid with test payments are being "
                "confirmed."
            ))
        company = self.company_id
        currency = company.currency_id
        if not self._epays_can_convert(currency, company):
            warnings.append(_(
                "ePays charges in %(charged)s and no exchange rate from %(currency)s is known, so "
                "ePays is not offered.", charged=const.CHARGE_CURRENCY, currency=currency.name,
            ))
        elif self._epays_has_stale_rate(company):
            warnings.append(_(
                "The exchange rate to %(charged)s is more than a week old. It is still used: "
                "update it if it changed.", charged=const.CHARGE_CURRENCY,
            ))
        return warnings

    def _epays_get_stored_key_warnings(self):
        """ Return the warnings about the master keys as they are stored.

        Note: self.ensure_one()

        :return: The warnings.
        :rtype: list[str]
        """
        self.ensure_one()
        provider = self.sudo()
        warnings = []
        if any(provider._epays_read_secret(name) is None for name in const.SECRET_FIELDS):
            warnings.append(_(
                "A stored master key can no longer be read, because the encryption key changed. "
                "Enter it again."
            ))
        # The addon only writes ciphertext: this one was written to the database directly.
        if any(
            provider[name] and not epays_utils.is_encrypted(provider[name])
            for name in const.SECRET_FIELDS
        ):
            warnings.append(_(
                "A master key is stored without encryption, so a copy of the database shows it. "
                "Enter it again: it is then stored encrypted."
            ))
        return warnings

    @api.model
    def _epays_has_stale_rate(self, company):
        """ Return whether the rate that converts the company's currency is too old.

        :param res.company company: The company.
        :return: Whether the newest rate is older than `const.RATE_STALE_AFTER`.
        :rtype: bool
        """
        charge_currency = self._epays_get_charge_currency()
        if charge_currency == company.currency_id:
            return False
        rate = self.env['res.currency.rate'].sudo().search([
            ('currency_id', '=', charge_currency.id),
            ('company_id', 'in', (False, company.root_id.id)),
        ], order='name desc', limit=1)
        return bool(rate) and (
            rate.name < fields.Date.context_today(self) - const.RATE_STALE_AFTER
        )

    #=== CRUD METHODS ===#

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._epays_clean_credentials(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._epays_clean_credentials(vals)
        return super().write(vals)

    @api.model
    def _epays_clean_credentials(self, vals):
        """ Trim pasted credentials, ignore a secret written back as its mask, as a client that read
        the record and saves it whole must not replace the key with the mask, and encrypt the
        others: the database only ever holds ciphertext. """
        for field_name in const.CREDENTIAL_FIELDS:
            value = vals.get(field_name)
            if field_name in const.SECRET_FIELDS and value == const.SECRET_MASK:
                del vals[field_name]
            elif isinstance(value, str):
                vals[field_name] = value.strip() or False
                if vals[field_name] and field_name in const.SECRET_FIELDS:
                    self._epays_check_credential_format(field_name, vals[field_name])
                    self._epays_check_secret_transport(vals)
                    vals[field_name] = self._epays_encrypt_secret(vals[field_name])

    @api.model
    def _epays_encrypt_secret(self, value):
        """ Encrypt a master key for its column.

        :param str value: The master key.
        :return: The stored value.
        :rtype: str
        :raise ValidationError: If the server has no encryption key: a key derived from nothing
                                would be the same on every server.
        """
        try:
            return epays_utils.encrypt_secret(value, self._epays_get_key_material())
        except ValueError:
            raise ValidationError(_(
                "The master key cannot be stored: this server has no encryption key. Set "
                "epays_encryption_key in the Odoo configuration file."
            )) from None

    @api.model
    def _epays_encrypt_clear_secrets(self):
        """ Encrypt, in place, the master keys found stored without encryption.

        The addon only ever writes ciphertext, so such a key was written to the database directly.
        It is still used, as refusing it would stop the payments, but not silently: the provider
        form warns about it, and the scheduled check calls this. The log names the field, never
        its value.

        :return: Whether a key was encrypted, for the caller to commit it.
        :rtype: bool
        """
        key_material = self._epays_get_key_material()
        has_encrypted = False
        for provider in self.sudo().search([('code', '=', 'epays')]):
            for field_name in const.SECRET_FIELDS:
                value = provider[field_name]
                if not value or epays_utils.is_encrypted(value):
                    continue
                try:
                    encrypted = epays_utils.encrypt_secret(value, key_material)
                except ValueError:
                    _logger.warning(
                        "ePays: %s of provider %s is stored without encryption, and this server "
                        "has no encryption key to encrypt it with.", field_name, provider.id,
                    )
                    continue
                # Only the value that was read: a key saved meanwhile is not put back.
                column = SQL.identifier(field_name)
                self.env.cr.execute(SQL(
                    "UPDATE payment_provider SET %s = %s WHERE id = %s AND %s = %s",
                    column, encrypted, provider.id, column, value,
                ))
                provider.invalidate_recordset([field_name])
                has_encrypted = True
                _logger.warning(
                    "ePays: %s of provider %s was stored without encryption. It is encrypted now.",
                    field_name, provider.id,
                )
        return has_encrypted

    @api.model
    def _epays_check_credential_format(self, field_name, value):
        """ A space or a line break in a credential makes every request fail, and `requests`
        repeats an invalid header value in its error message; the value is refused here instead.
        The message names the field, never its value.

        :param str field_name: The name of the credential field.
        :param str value: Its value, not encrypted.
        :raise ValidationError: If the value is malformed.
        """
        if _INVALID_CREDENTIAL.search(value) or value == const.SECRET_MASK:
            raise ValidationError(_(
                "The %s contains spaces or line breaks. Copy it again from ePays.",
                self._fields[field_name].string,
            ))

    def _epays_check_secret_transport(self, vals):
        """ Refuse a master key sent over plain HTTP: it just crossed the network in clear, and an
        administrator should replace it rather than store it.

        :param dict vals: The values being written.
        :raise ValidationError: If the request is not over https, outside of a local server.
        """
        if not request or 'localhost' in (vals.get('epays_mode'), *self.mapped('epays_mode')):
            return
        http_request = request.httprequest
        if http_request.scheme == 'https' or http_request.host.split(':')[0] in const.LOCAL_HOSTS:
            return
        # The header is a proxy's word. Without `proxy_mode` no proxy was declared, and whoever
        # sends the request can write it.
        if config['proxy_mode'] and http_request.headers.get('X-Forwarded-Proto') == 'https':
            return
        raise ValidationError(_(
            "A master key can only be saved over HTTPS: it would cross the network in clear. Open "
            "this page with https:// and save it again. Behind a proxy that ends HTTPS, enable "
            "proxy_mode in the Odoo configuration file."
        ))

    @api.model
    def _epays_get_key_material(self):
        """ Return the secret the master keys are encrypted with.

        :return: The encryption key configured on the server, else the database secret; empty in a
                 database that lost its secret, which is no key (see `epays_utils._get_cipher`).
        :rtype: str
        """
        return (
            self._epays_get_own_encryption_key()
            or self.env['ir.config_parameter'].sudo().get_param('database.secret')
        )

    @api.model
    def _epays_get_own_encryption_key(self):
        """ Return the encryption key the server's administrator configured, if any.

        :return: The value of the configuration option, else of the environment variable.
        :rtype: str|None
        """
        return config.get(const.ENCRYPTION_KEY_OPTION) or os.environ.get(
            const.ENCRYPTION_KEY_VARIABLE
        )

    def _epays_read_secret(self, field_name):
        """ Return a master key of the provider, decrypted.

        Note: self.ensure_one()

        :param str field_name: The name of the secret field.
        :return: The master key, an empty string if none is stored, or `None` if it cannot be
                 decrypted, as the encryption key changed.
        :rtype: str|None
        """
        self.ensure_one()
        return epays_utils.decrypt_secret(self[field_name] or '', self._epays_get_key_material())

    #=== SECRETS: NEVER READ, SEARCHED, GROUPED OR SORTED ===#

    def _read_format(self, fnames, load='_classic_read'):
        """ Override of `base` to send a mask instead of the master keys, to the web client and to
        any RPC call. The addon reads them as record attributes, which this does not affect. """
        result = super()._read_format(fnames, load=load)
        secret_fields = [name for name in const.SECRET_FIELDS if name in fnames]
        for values in result if secret_fields else []:
            for field_name in secret_fields:
                if values.get(field_name):
                    values[field_name] = const.SECRET_MASK
        return result

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None):
        """ Override of `base`: a search on a master key would reveal it character by
        character. """
        self._epays_check_no_secret_in(
            [leaf[0] for leaf in domain or [] if isinstance(leaf, (list, tuple)) and leaf],
            [order or ''],
        )
        return super()._search(domain, offset=offset, limit=limit, order=order)

    @api.model
    def _read_group(  # noqa: PLR0917 - Odoo's signature.
        self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None
    ):
        """ Override of `base`: grouping by a master key would list the keys. """
        self._epays_check_no_secret_in(list(groupby) + list(aggregates), [order or ''])
        return super()._read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset,
            limit=limit, order=order,
        )

    def _export_rows(self, field_paths, *, _is_toplevel_call=True):
        """ Override of `base`: `exportable=False` only hides a field from the export dialog, and
        `export_data` would list the stored keys. """
        self._epays_check_no_secret_in([path[0] for path in field_paths if path], [])
        return super()._export_rows(field_paths, _is_toplevel_call=_is_toplevel_call)

    @api.model
    def _epays_check_no_secret_in(self, field_specs, orders):
        """ Refuse field specs (`field`, `field.sub`, `field:agg`) and orders naming a secret.

        :raise AccessError: If one of them names a master key.
        """
        named = {str(spec).split(':')[0].split('.')[0].strip() for spec in field_specs}
        for order in orders:
            named.update(part.split()[0] for part in order.split(',') if part.split())
        if named & set(const.SECRET_FIELDS):
            raise AccessError(_(
                "The ePays master keys cannot be exported, searched, grouped or sorted."
            ))

    #=== CONSTRAINT METHODS ===#

    @api.constrains(*const.CREDENTIAL_FIELDS)
    def _check_epays_credentials_format(self):
        """ See `_epays_check_credential_format`: for the values not written through the ORM's
        `create` and `write` paths of this model, e.g. by a data file. """
        for provider in self.sudo().filtered(lambda p: p.code == 'epays'):
            for field_name in const.CREDENTIAL_FIELDS:
                value = provider[field_name]
                # A master key is encrypted once checked: see `_epays_clean_credentials`.
                if value and not epays_utils.is_encrypted(value):
                    provider._epays_check_credential_format(field_name, value)

    @api.constrains('state', 'epays_mode')
    def _check_epays_mode_when_enabled(self):
        """ An Enabled provider is published to customers: it must not confirm their orders with
        test payments. """
        for provider in self.filtered(lambda p: p.code == 'epays'):
            if provider.state == 'enabled' and provider.epays_mode not in (False, 'production'):
                raise ValidationError(_(
                    "An enabled ePays provider takes real payments: set its Mode to Production, "
                    "or set its state to Test."
                ))

    @api.constrains('state', 'epays_merchant_domain')
    def _check_epays_merchant_domain(self):
        """ The merchant domain is what ePays checks against the licence, and what decides where
        a customer may be returned to. Without it, both would follow the host a request names. """
        for provider in self.filtered(lambda p: p.code == 'epays'):
            if provider.state != 'disabled' and not provider._epays_get_merchant_domain():
                raise ValidationError(_(
                    "Set the Merchant Domain before enabling ePays: it is the domain registered "
                    "on your ePays licence."
                ))

    @api.constrains('is_published', 'epays_mode')
    def _check_epays_localhost_not_published(self):
        """ Localhost is the developer's own ePays server: a customer sent there would land on
        their own computer. Only internal users may see an unpublished Test provider. """
        for provider in self.filtered(lambda p: p.code == 'epays'):
            if provider.epays_mode == 'localhost' and provider.is_published:
                raise ValidationError(_(
                    "An ePays provider in Localhost mode cannot be published: customers would be "
                    "sent to their own computer. Unpublish it, or set its Mode to Sandbox."
                ))

    @api.constrains('epays_link_expiry')
    def _check_epays_link_expiry(self):
        for provider in self.filtered(lambda p: p.code == 'epays'):
            if provider.epays_link_expiry < 1:
                raise ValidationError(
                    _("The payment link expiry must be at least one minute.")
                )

    #=== BUSINESS METHODS ===#

    def _get_compatible_providers(  # noqa: PLR0917 - Odoo's signature.
        self, company_id, partner_id, amount, currency_id=None, force_tokenization=False,
        is_express_checkout=False, is_validation=False, report=None, **kwargs
    ):
        """ Override of `payment` to offer ePays only with a merchant domain and credentials it can
        use, and in a currency Odoo can convert to the one ePays charges in. """
        providers = super()._get_compatible_providers(
            company_id, partner_id, amount, currency_id=currency_id,
            force_tokenization=force_tokenization, is_express_checkout=is_express_checkout,
            is_validation=is_validation, report=report, **kwargs
        )
        unusable_providers = providers.filtered(
            lambda p: p.code == 'epays' and not p._epays_has_credentials()
        )
        if unusable_providers:
            providers -= unusable_providers
            payment_utils.add_to_report(
                report,
                unusable_providers,
                available=False,
                reason=_("the API credentials are missing or cannot be read"),
            )
        # A provider enabled before the domain was required: see `_check_epays_merchant_domain`.
        undomained_providers = providers.filtered(
            lambda p: p.code == 'epays' and not p._epays_get_merchant_domain()
        )
        if undomained_providers:
            providers -= undomained_providers
            payment_utils.add_to_report(
                report,
                undomained_providers,
                available=False,
                reason=_("the Merchant Domain is not set"),
            )
        currency = self.env['res.currency'].browse(currency_id).exists()
        company = self.env['res.company'].browse(company_id).exists()
        if currency and company and not self._epays_can_convert(currency, company):
            unfiltered_providers = providers
            providers = providers.filtered(lambda p: p.code != 'epays')
            payment_utils.add_to_report(
                report,
                unfiltered_providers - providers,
                available=False,
                reason=REPORT_REASONS_MAPPING['incompatible_currency'],
            )
        return providers

    @api.model
    def _epays_get_charge_currency(self):
        """ Return the currency ePays charges in (BHD). """
        return self.env['res.currency'].with_context(active_test=False).search(
            [('name', '=', const.CHARGE_CURRENCY)], limit=1
        )

    @api.model
    def _epays_can_convert(self, currency, company):
        """ Return whether a payment in the currency can be converted to the one ePays charges in.

        Odoo converts with a rate of 1 when a currency has no rate at all, which would charge
        100 USD as 100 BHD. Both currencies must therefore have a rate, except the company's own
        currency, whose rate is always 1.

        :param res.currency currency: The currency of the payment.
        :param res.company company: The company of the payment.
        :return: Whether the payment can be converted.
        :rtype: bool
        """
        charge_currency = self._epays_get_charge_currency()
        if not charge_currency:
            return False
        if currency == charge_currency:
            return True
        return all(
            c == company.currency_id or self.env['res.currency.rate'].sudo().search_count([
                ('currency_id', '=', c.id),
                ('company_id', 'in', (False, company.root_id.id)),
            ], limit=1)
            for c in (currency, charge_currency)
        )

    def _get_default_payment_method_codes(self):
        """ Override of `payment` to return the default payment method codes. """
        default_codes = super()._get_default_payment_method_codes()
        if self.code != 'epays':
            return default_codes
        return const.DEFAULT_PAYMENT_METHOD_CODES

    @api.model
    def _epays_get_payment_methods(self, codes):
        """ Return the addon's payment methods with the given codes, active or not.

        :param iterable codes: The payment method codes.
        :return: The payment methods.
        :rtype: payment.method
        """
        return self.env['payment.method'].with_context(active_test=False).search(
            [('code', 'in', list(codes))]
        )

    @api.model
    def _epays_ensure_provider_per_company(self, companies=None):
        """ Give every company its own ePays provider, Disabled and without credentials.

        Odoo shows each company only its own providers, and creates the addon's provider in one
        company: without this, ePays would be missing from Payment Providers in every other
        company. Called from the data files on every install and update, and when a company is
        created.

        :param res.company companies: The companies to check; all of them by default.
        :return: None
        """
        base_provider = self.env.ref(
            'payment_epays.payment_provider_epays', raise_if_not_found=False
        )
        if not base_provider:
            return
        base_provider = base_provider.sudo()
        companies = (companies or self.env['res.company'].search([])).sudo()
        providers = self.sudo().with_context(active_test=False).search([('code', '=', 'epays')])
        missing_companies = companies - providers.company_id
        for company in missing_companies:
            base_provider.copy({
                'name': base_provider.name,
                'company_id': company.id,
                'state': 'disabled',
                'is_published': False,
            })
        if missing_companies:
            self._epays_setup_payment_methods()

    @api.model
    def _epays_setup_payment_methods(self):
        """ Link the addon's payment methods to every ePays provider, and activate the default ones
        of the providers that are not disabled.

        Called from the data files on every install and update, so that providers created before
        these payment methods existed, or duplicated for another company, get them too.

        :return: None
        """
        primary_methods = self._epays_get_payment_methods(
            (const.PRIMARY_PAYMENT_METHOD_CODE, *const.INDIVIDUAL_PAYMENT_METHOD_CODES)
        ).filtered('is_primary')
        providers = self.search([('code', '=', 'epays')])
        for provider in providers:
            linked_methods = provider.with_context(active_test=False).payment_method_ids
            if linked_methods != primary_methods:
                provider.payment_method_ids = [Command.set(primary_methods.ids)]
        providers.filtered(lambda p: p.state != 'disabled')._activate_default_pms()

    def _epays_get_environment(self):
        """ Return the ePays environment of new payments: the mode of the provider.

        Note: self.ensure_one()

        :return: `production`, `sandbox` or `localhost`.
        :rtype: str
        """
        self.ensure_one()
        return self.epays_mode or 'production'

    @api.model
    def _epays_get_environment_label(self, environment):
        """ Return the translated name of an environment, e.g. `Sandbox`. """
        labels = dict(self._fields['epays_mode']._description_selection(self.env))
        return labels.get(environment, environment)

    @api.model
    def _epays_get_api_url(self, environment):
        """ Return the base URL of the ePays API for the given environment, without trailing slash.

        :param str environment: `production`, `sandbox` or `localhost`.
        :return: The base URL.
        :rtype: str
        """
        return const.API_URLS.get(environment, const.API_URLS['production'])

    def _epays_get_credentials(self, environment):
        """ Return the API ID and master key to use in the given environment.

        The production pair is sent to the production server only: Sandbox and Localhost use the
        sandbox pair, and have no credentials without it. The sandbox server is not protected as
        production is, and Localhost is whatever answers on this machine. A master key that cannot
        be read is no key: the request fails, rather than falling back on another key.

        Note: self.ensure_one()

        :param str environment: `production`, `sandbox` or `localhost`.
        :return: The API ID and the master key.
        :rtype: tuple[str, str]
        """
        self.ensure_one()
        provider = self.sudo()
        api_id_field, field_name = const.CREDENTIAL_FIELDS_BY_ENVIRONMENT.get(
            environment, const.CREDENTIAL_FIELDS_BY_ENVIRONMENT['sandbox']
        )
        api_id = provider[api_id_field]
        master_key = provider._epays_read_secret(field_name)
        if master_key is None:
            _logger.warning(
                "the %s of provider %s can no longer be decrypted; enter it again", field_name,
                provider.id,
            )
        return (api_id or '').strip(), (master_key or '').strip()

    @api.model
    def _epays_get_missing_credentials_message(self, environment):
        """ Return what the administrator is told when the mode has no credentials.

        :param str environment: `production`, `sandbox` or `localhost`.
        :return: The message, starting in lower case.
        :rtype: str
        """
        if environment == 'production':
            return _("the API ID and the API master key are required.")
        return _(
            "the Sandbox API ID and the Sandbox API master key are required in this mode: the "
            "production ones are never sent to another server."
        )

    def _epays_sends_production_pair(self):
        """ Whether the sandbox pair holds the production credentials, entered there by hand:
        nothing copies them, and a test mode without its own pair is not offered.

        Note: self.ensure_one()

        :return: Whether the two pairs are the same, and complete.
        :rtype: bool
        """
        self.ensure_one()
        production_pair = self._epays_get_credentials('production')
        return all(production_pair) and production_pair == self._epays_get_credentials('sandbox')

    def _epays_has_credentials(self):
        """ Return whether the provider's mode has an API ID and a master key it can read.

        Note: self.ensure_one()

        :return: Whether a request can authenticate.
        :rtype: bool
        """
        self.ensure_one()
        return all(self._epays_get_credentials(self._epays_get_environment()))

    def _epays_get_merchant_domain(self):
        """ Return the merchant domain to authenticate with.

        Note: self.ensure_one()

        It is the configured one only. The host of a request was used without one until
        18.0.1.0.14: whoever named another host then decided the domain sent to ePays and the
        address a customer was returned to, and only the licence check of ePays refused it.

        :return: The configured domain, or an empty string: nothing is sent to ePays then.
        :rtype: str
        """
        self.ensure_one()
        configured_domain = (self.epays_merchant_domain or '').strip()
        # Tolerate a pasted URL: keep only its host.
        if '//' in configured_domain:
            configured_domain = urlsplit(configured_domain).hostname or configured_domain
        return configured_domain.strip('/').lower()

    def _epays_get_base_url(self):
        """ Return the address of the shop that ePays returns the customer and its notification to.

        With Odoo's website, `get_base_url` is the address of the request, so that every website
        gets its own customers back. Its host is then whatever the request named, and Odoo answers
        any name its proxy lets through. It is followed only if it is the merchant domain sent with
        the payment, which ePays checks against the licence, one of its sub-domains, that domain
        without its `www.`, or a name this database is configured with. Otherwise the configured
        address is used. The merchant domain is required, so a host nobody configured never decides
        the address.

        Note: self.ensure_one()

        :return: The base URL.
        :rtype: str
        """
        self.ensure_one()
        base_url = self.get_base_url()
        host = (urlsplit(base_url).hostname or '').lower()
        configured_urls = self._epays_get_configured_base_urls()
        domain = self._epays_get_merchant_domain()
        # A sub-domain of the merchant domain is the merchant's. A parent of it is not: that of
        # `shop.example.co.uk` is `co.uk`, and a hosted shop's is its host's. Only `www.` is
        # dropped.
        configured_hosts = {(urlsplit(url).hostname or '').lower() for url in configured_urls}
        is_known = host and (
            host in configured_hosts
            or domain and (host == domain or host.endswith(f'.{domain}') or domain == f'www.{host}')
        )
        if is_known:
            return base_url
        _logger.warning(
            "this request names a host that neither the merchant domain %s nor this database "
            "knows; ePays returns its payment to %s instead", domain, configured_urls[0],
        )
        return configured_urls[0]

    def _epays_get_configured_base_urls(self):
        """ Return the addresses this database is configured with: the one of the provider's
        website first, if it has one, then `web.base.url` and those of the other websites.

        Note: self.ensure_one()

        :return: The base URLs, at least one.
        :rtype: list[str]
        """
        self.ensure_one()
        base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url') or ''
        if 'website' not in self.env:
            return [base_url]
        websites = self.env['website'].sudo().search([('domain', '!=', False)])
        own_website = self.sudo().website_id if 'website_id' in self._fields else websites.browse()
        own_domains = own_website.filtered('domain').mapped('domain')
        return [*own_domains, base_url, *websites.mapped('domain')]

    def _epays_get_user_agent(self, domain):
        """ Return the User-Agent of the requests to ePays: the Odoo and addon versions, the
        database and the site. ePays stores it as the payment's creation agent, which is how a
        payment is traced back to the Odoo instance that made it (udf6 and above are gateway
        overrides on ePays, not free fields).

        HTTP headers are Latin-1 only, so anything else is dropped.

        :param str domain: The merchant domain of the request.
        :return: The User-Agent, e.g.
                 `Odoo/18.0 payment_epays/18.0.1.0.0 (db prod; site shop.example.com)`.
        :rtype: str
        """
        module = self.env.ref('base.module_payment_epays', raise_if_not_found=False)
        module_version = module and (module.sudo().latest_version or module.installed_version) or ''
        user_agent = (
            f"Odoo/{release.version} payment_epays/{module_version} "
            f"(db {self.env.cr.dbname}; site {domain or '-'})"
        )
        return user_agent.encode('ascii', 'ignore').decode()

    @api.model
    def _epays_get_connection_error_message(self):
        """ Return the generic message of a failed call to ePays. It is safe to show to a
        customer: the details are logged, and shown to the admin by the Test connection button. """
        return "ePays: " + _("Could not establish the connection to the API.")

    def _epays_make_request(
        self, method, path, *, environment, domain, payload=None, idempotency_key=None,
        timeout=None,
    ):
        """ Make a request to the ePays v2 API and return the `data` of the response envelope.

        Note: self.ensure_one()

        :param str method: The HTTP method of the request.
        :param str path: The path of the endpoint, starting with `/api/v2/`.
        :param str environment: The environment to reach: `production`, `sandbox` or
                                `localhost`.
        :param str domain: The merchant domain to authenticate with.
        :param dict payload: The JSON payload of the request, if any.
        :param str idempotency_key: The idempotency key of the request, if any.
        :param int timeout: The seconds to wait for the answer; `const.REQUEST_TIMEOUT` by default.
        :return: The `data` of the response.
        :rtype: dict
        :raise EpaysApiError: If the request fails for any reason. The message is generic; the
                              details are logged and kept on the exception.
        """
        self.ensure_one()

        url = f'{self._epays_get_api_url(environment)}/{path.lstrip("/")}'
        api_id, master_key = self._epays_get_credentials(environment)
        headers = {
            'Accept': 'application/json',
            'X-Api-Id': api_id,
            'X-Api-Master-Key': master_key,
            'X-Merchant-Domain': domain or '',
            'User-Agent': self._epays_get_user_agent(domain),
        }
        if payload is not None:
            headers['Content-Type'] = 'application/json'
        if idempotency_key:
            headers['Idempotency-Key'] = idempotency_key

        generic_message = self._epays_get_connection_error_message()
        if not api_id or not master_key:
            # A pair half filled, or a key that can no longer be read: ePays would only refuse it,
            # and refused calls are what locks a licence.
            _logger.warning(
                "no %s request is sent to %s: provider %s has no credentials for %s", method, url,
                self.id, environment,
            )
            raise EpaysApiError(generic_message, error_message="missing credentials")
        if not domain:
            # A provider enabled before the merchant domain was required. ePays refuses a request
            # without one, and a payment of this provider stores the domain it was created with.
            _logger.warning(
                "no %s request is sent to %s: provider %s has no merchant domain", method, url,
                self.id,
            )
            raise EpaysApiError(generic_message, error_message="missing merchant domain")
        self.env['payment.epays.call.count']._epays_count()
        # The headers are never logged: they hold the master key. The payload and the response
        # hold the customer's personal data, so they are logged at DEBUG level only.
        _logger.info("sending %s request to %s (environment: %s)", method, url, environment)
        _logger.debug("request payload:\n%s", pprint.pformat(payload))
        try:
            # Redirects are refused: `requests` would resend the master key header to the new host,
            # as it strips only the standard `Authorization` header.
            response = requests.request(
                method, url, json=payload, headers=headers,
                timeout=timeout or const.REQUEST_TIMEOUT, allow_redirects=False,
            )
        except requests.exceptions.RequestException as error:
            # Neither the traceback nor the exception chain is kept: `requests` repeats an invalid
            # header value, i.e. a credential, in its error message.
            reason = _redact(str(error), (api_id, master_key))
            if isinstance(error, requests.exceptions.InvalidHeader):
                reason = "invalid credentials format"
            _logger.warning("unable to reach endpoint at %s: %s", url, reason)
            raise EpaysApiError(
                generic_message, connection_error=reason,
                timed_out=isinstance(error, requests.exceptions.ReadTimeout),
            ) from None

        if 300 <= response.status_code < 400:
            _logger.warning(
                "refusing the redirect from %s (HTTP %s) to %s", url, response.status_code,
                response.headers.get('Location'),
            )
            raise EpaysApiError(
                generic_message, http_status=response.status_code,
                error_message="unexpected redirect",
            )

        try:
            body = response.json()
        except ValueError:
            body = None

        failure = epays_utils.get_api_failure(response.ok, body)
        if failure is not None:
            # The code is enough for the log: an error can repeat what the request held.
            _logger.warning(
                "invalid API request at %s (HTTP %s): %s", url, response.status_code,
                failure['error_code'] or '-',
            )
            _logger.debug(
                "response:\n%s",
                pprint.pformat(body if isinstance(body, dict) else response.text[:1000]),
            )
            raise EpaysApiError(
                generic_message, http_status=response.status_code, **failure
            )

        data = epays_utils.read_api_data(body)
        _logger.info("response received from %s (HTTP %s)", url, response.status_code)
        _logger.debug("response data:\n%s", pprint.pformat(epays_utils.get_loggable_data(data)))
        return data

    #=== ACTION METHODS ===#

    def _epays_check_admin_access(self):
        """ Allow the ePays buttons to the users who may configure the provider only.

        Button methods can be called over RPC by anyone who can read the record, and these ones use
        the master key and reveal the server's public IP address.

        :raise AccessError: If the user may not write on the provider.
        """
        self.check_access('write')

    def _epays_as_merchant(self):
        """ Return the records for an action of the merchant: its requests to ePays are counted,
        and never refused for the shop's call budget (S32). """
        return self.with_context(**{const.CALLER_CONTEXT_KEY: 'merchant'})

    def action_epays_test_connection(self):
        """ Make an authenticated call to the server of the provider's mode and report the result
        to the admin.

        This is the only place where the detailed reason of an authentication failure is shown.

        Note: self.ensure_one()

        :return: The client action displaying the result.
        :rtype: dict
        """
        self.ensure_one()
        self._epays_check_admin_access()
        self = self._epays_as_merchant()  # noqa: PLW0642 - as Odoo sets a context.
        environment = self._epays_get_environment()
        label = self._epays_get_environment_label(environment)
        domain = self._epays_get_merchant_domain()
        ok = False
        api_id, master_key = self._epays_get_credentials(environment)
        if not api_id or not master_key:
            result = self._epays_get_missing_credentials_message(environment)
        elif not domain:
            result = _("the Merchant Domain is required.")
        else:
            try:
                self._epays_make_request(
                    'GET', f'{const.PAYMENTS_PATH}?limit=1', environment=environment, domain=domain
                )
            except EpaysApiError as error:
                result = self._epays_diagnose_error(error, domain)
                self._epays_record_server_ip(error)
            else:
                ok = True
                result = _("the connection works.")

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("ePays connection test (merchant domain: %s)", domain or '-'),
                'message': _("%(env)s (%(url)s): %(result)s", env=label,
                             url=self._epays_get_api_url(environment), result=result),
                'type': 'success' if ok else 'warning',
                'sticky': not ok,
            },
        }

    def action_epays_find_server_ip(self):
        """ Find the public IP address of this Odoo server, to register on the ePays licence.

        ePays is asked first: when the licence refuses the server, ePays reports the exact address
        it saw, which is the one to register. Otherwise (no credentials yet, or the licence already
        accepts the server), a public IP echo service is asked.

        Note: self.ensure_one()

        :return: The client action displaying the result.
        :rtype: dict
        """
        self.ensure_one()
        self._epays_check_admin_access()
        self = self._epays_as_merchant()  # noqa: PLW0642 - as Odoo sets a context.
        title = _("This server's IP address")
        epays_verdict, server_ip = self._epays_ask_epays_for_server_ip()
        if not server_ip:
            server_ip = self._epays_get_public_ip()
        if not server_ip:
            return self._epays_notification(title, _(
                "The public IP address of this server could not be found: it may not reach the "
                "internet. Ask your hosting provider for its outbound IP address."
            ), 'warning')

        self._epays_set_server_ip(server_ip)
        if epays_verdict == 'refused':
            message = _(
                "ePays sees this server as %s, and your licence does not allow it yet. Ask ePays "
                "to add this IP address to your licence.", server_ip,
            )
        elif epays_verdict == 'accepted':
            message = _(
                "This server's public IP address is %s. Your ePays licence already allows it: the "
                "connection works.", server_ip,
            )
        else:
            message = _(
                "This server's public IP address is %s. Ask ePays to add it to your licence, then "
                "click Test connection.", server_ip,
            )
        return self._epays_notification(title, message, 'success')

    def _epays_ask_epays_for_server_ip(self):
        """ Make an authenticated call to ePays to learn whether it accepts this server's IP.

        :return: `accepted`, `refused` or `None` (no credentials, or another answer), and the IP
                 address ePays saw when it refused it.
        :rtype: tuple[str|None, str|None]
        """
        environment = self._epays_get_environment()
        api_id, master_key = self._epays_get_credentials(environment)
        if not api_id or not master_key:
            return None, None
        try:
            self._epays_make_request(
                'GET', f'{const.PAYMENTS_PATH}?limit=1', environment=environment,
                domain=self._epays_get_merchant_domain(),
            )
        except EpaysApiError as error:
            observed_ip = self._epays_get_observed_ip(error)
            return ('refused', observed_ip) if observed_ip else (None, None)
        return 'accepted', None

    @api.model
    def _epays_get_observed_ip(self, error):
        """ Return the IP address ePays saw, when it refused it (X004), if valid. """
        if error.http_status != 401 or error.reason != const.AUTH_REASON_INVALID_IP:
            return None
        return _to_ip_address(error.observed_ip)

    def _epays_record_server_ip(self, error):
        """ Keep the IP address ePays refused, so that the admin can copy it from the form. """
        observed_ip = self._epays_get_observed_ip(error)
        if observed_ip:
            self._epays_set_server_ip(observed_ip)

    @api.model
    def _epays_get_public_ip(self):
        """ Return this server's public IP address as a public echo service sees it, if any.

        No credential is sent; the answer must be a bare IP address.

        :return: The IP address, or `None`.
        :rtype: str|None
        """
        for url in const.IP_ECHO_URLS:
            try:
                response = requests.request(
                    'GET', url, headers={'Accept': 'text/plain'},
                    timeout=const.REQUEST_TIMEOUT, allow_redirects=False,
                )
            except requests.exceptions.RequestException as error:
                _logger.info("could not reach %s: %s", url, error)
                continue
            server_ip = _to_ip_address(response.text if response.ok else None)
            if server_ip:
                return server_ip
            _logger.info(
                "%s did not answer with an IP address (HTTP %s)", url, response.status_code
            )
        return None

    def action_epays_sync_gateways(self):
        """ Fetch the merchant's gateways from the server of the provider's mode and update the
        gateway table.

        Gateways that ePays no longer returns are removed. The payment method of a gateway already
        in the table is kept, since the admin may have corrected it.

        Note: self.ensure_one()

        :return: The client action displaying the result.
        :rtype: dict
        """
        self.ensure_one()
        self._epays_check_admin_access()
        self = self._epays_as_merchant()  # noqa: PLW0642 - as Odoo sets a context.
        environment = self._epays_get_environment()
        label = self._epays_get_environment_label(environment)
        domain = self._epays_get_merchant_domain()
        title = _("ePays gateways (%s)", label)

        api_id, master_key = self._epays_get_credentials(environment)
        if not api_id or not master_key:
            message = self._epays_get_missing_credentials_message(environment)
            return self._epays_notification(title, message[:1].upper() + message[1:], 'warning')
        try:
            gateways = self._epays_fetch_gateways(environment, domain)
        except EpaysApiError as error:
            return self._epays_notification(
                title, self._epays_diagnose_error(error, domain), 'warning'
            )

        if gateways and not any(self._epays_get_gateway_ref(gateway) for gateway in gateways):
            # Gateways listed in names this version cannot read: syncing would drop every row, and
            # with them the payment methods offered at checkout.
            _logger.warning(
                "none of the %s gateways returned by ePays has a subscription id this version can "
                "read; leaving the gateway table unchanged", len(gateways),
            )
            return self._epays_notification(
                title,
                _("ePays returned gateways in a format this version of the addon cannot read, so "
                  "nothing was changed. Update the ePays addon."),
                'warning',
            )
        found, mapped = self._epays_update_gateways(environment, gateways)
        return self._epays_notification(
            title,
            _("%(found)s gateways found on ePays, %(mapped)s linked to a payment method.",
              found=found, mapped=mapped),
            'success',
        )

    def _epays_fetch_gateways(self, environment, domain):
        """ Return the merchant's gateways on ePays, following its pages.

        Note: self.ensure_one()

        :param str environment: `production`, `sandbox` or `localhost`.
        :param str domain: The merchant domain.
        :return: The gateways.
        :rtype: list
        :raise EpaysApiError: If a request fails.
        """
        self.ensure_one()
        gateways = []
        query = {'limit': const.GATEWAY_SYNC_PAGE_SIZE}
        for _page in range(const.GATEWAY_SYNC_MAX_PAGES):
            data = self._epays_make_request(
                'GET', f'{const.GATEWAYS_PATH}?{urlencode(query)}',
                environment=environment, domain=domain,
            )
            page, query['cursor'] = epays_utils.read_gateway_page(data)
            gateways.extend(page)
            if not query['cursor']:
                break
        return gateways

    @api.model
    def _epays_get_gateway_ref(self, gateway):
        """ Return the subscription id of a gateway of `GET /api/v2/gateways`, or `''`.

        :param dict gateway: A gateway of the response.
        :return: `subscriptionId`, or `merchantGateway` from a server that predates the rename of
                 2026-10-18.
        :rtype: str
        """
        return epays_utils.read_gateway(gateway)['ref'] if isinstance(gateway, dict) else ''

    def _epays_update_gateways(self, environment, gateways):
        """ Upsert the gateway rows of an environment from the list returned by ePays.

        Note: self.ensure_one()

        :param str environment: `production`, `sandbox` or `localhost`.
        :param list gateways: The `gateways` of the response of `GET /api/v2/gateways`.
        :return: The number of checkout gateways found, and how many are linked to a method.
        :rtype: tuple[int, int]
        """
        self.ensure_one()
        Gateway = self.env['payment.epays.gateway']
        existing_rows = Gateway.search(
            [('provider_id', '=', self.id), ('environment', '=', environment)]
        )
        rows_by_ref = {row.gateway_ref: row for row in existing_rows}
        methods_by_code = {
            method.code: method
            for method in self._epays_get_payment_methods(
                const.GATEWAY_TEMPLATE_PAYMENT_METHOD_CODES.values()
            )
        }

        kept_rows = Gateway
        for gateway in gateways:
            gateway_ref = self._epays_get_gateway_ref(gateway)
            if not gateway_ref or gateway_ref in kept_rows.mapped('gateway_ref'):
                continue
            details = epays_utils.read_gateway(gateway)
            if not epays_utils.is_checkout_gateway(details):
                continue  # An integration, not a checkout payment method.
            values = {
                'gateway_type_id': details['type_id'],
                'name': details['name'] or gateway_ref,
                'gateway_class': details['class'],
                'status': details['status'],
            }
            default_method = methods_by_code.get(epays_utils.get_gateway_method_code(details))
            row = rows_by_ref.get(gateway_ref)
            if row:
                if not row.payment_method_id and default_method:
                    values['payment_method_id'] = default_method.id
                row.write(values)
            else:
                row = Gateway.create({
                    'provider_id': self.id,
                    'environment': environment,
                    'gateway_ref': gateway_ref,
                    'payment_method_id': default_method.id if default_method else False,
                    **values,
                })
            kept_rows |= row

        (existing_rows - kept_rows).unlink()
        return len(kept_rows), len(kept_rows.filtered('payment_method_id'))

    @api.model
    def _epays_notification(self, title, message, notification_type):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': title,
                'message': message,
                'type': notification_type,
                'sticky': notification_type != 'success',
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def _epays_diagnose_error(self, error, domain):
        """ Return a human-readable diagnosis of a failed request, for the admin only.

        :param EpaysApiError error: The failure.
        :param str domain: The merchant domain used for the request.
        :return: The diagnosis.
        :rtype: str
        """
        if error.connection_error:
            return _("the ePays API could not be reached (%s). Check the Mode.",
                     error.connection_error)
        if error.http_status == 401:
            reason = error.reason
            if reason == const.AUTH_REASON_INVALID_DOMAIN:
                return _("the ePays licence does not list the domain %s. Ask ePays to register it, "
                         "or set the Merchant Domain to the registered one.", domain or '-')
            if reason == const.AUTH_REASON_INVALID_IP:
                if error.observed_ip:
                    return _("the ePays licence does not allow the IP address of this Odoo server "
                             "(%s). Ask ePays to register this IP address.", error.observed_ip)
                return _("the ePays licence does not allow the IP address of this Odoo server. "
                         "Ask ePays to register the public IP address of the server.")
            if reason == const.AUTH_REASON_MISSING_LICENSE:
                return _("ePays found no licence for this API ID. Check the API ID.")
            if reason == const.AUTH_REASON_TOO_MANY_ATTEMPTS:
                return _("too many failed attempts. Wait a few minutes before trying again.")
            return _("the API ID or the API master key is wrong.")
        if error.http_status:
            return _("ePays answered with HTTP %(status)s %(code)s %(message)s",
                     status=error.http_status, code=error.error_code,
                     message=error.error_message).strip()
        return _("the response of ePays could not be read.")


def _to_ip_address(value):
    """ Return the value as a normalised IP address, or `None` if it is not exactly one. """
    try:
        return str(ipaddress.ip_address(str(value or '').strip()))
    except ValueError:
        return None


def _redact(text, secrets):
    """ Return the text with the given secrets, raw or as Python would print them, masked. """
    for secret in secrets:
        if secret:
            for form in {secret, repr(secret)[1:-1]}:
                text = text.replace(form, const.SECRET_MASK)
    return text
