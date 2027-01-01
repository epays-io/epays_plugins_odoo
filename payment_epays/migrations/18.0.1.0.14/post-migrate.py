# Part of ePays Payment Provider. See LICENSE file for full copyright and licensing details.

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """ 18.0.1.0.14: two settings a provider could do without are now required.

    The merchant domain: without one, the domain sent to ePays was the host of each request. A
    provider in use without one gets the domain of its last payment that ePays accepted, which only
    writes down what it was sending. One that never took a payment is left without: ePays is not
    offered until an administrator enters the domain, and the provider's form says so.

    The sandbox credentials: a provider in Sandbox or Localhost mode without a complete sandbox pair
    sent its production pair to that server. Nothing is copied: the production master key must not
    be written down as a sandbox one. ePays is not offered in that mode until the sandbox pair is
    entered, and the provider's form says so. A provider in Production mode is not concerned.
    """
    cr.execute(
        """
        UPDATE payment_provider AS provider
           SET epays_merchant_domain = last_payment.epays_merchant_domain
          FROM (
                SELECT DISTINCT ON (provider_id) provider_id, epays_merchant_domain
                  FROM payment_transaction
                 WHERE provider_reference IS NOT NULL
                   AND COALESCE(epays_merchant_domain, '') != ''
              ORDER BY provider_id, id DESC
               ) AS last_payment
         WHERE provider.id = last_payment.provider_id
           AND provider.code = 'epays'
           AND provider.state != 'disabled'
           AND COALESCE(provider.epays_merchant_domain, '') = ''
     RETURNING provider.id, provider.epays_merchant_domain
        """
    )
    for provider_id, domain in cr.fetchall():
        _logger.warning(
            "ePays provider %s had no Merchant Domain: it is now %s, the domain of its last "
            "payment. Check it against the ePays licence", provider_id, domain,
        )

    cr.execute(
        """
        SELECT id
          FROM payment_provider
         WHERE code = 'epays'
           AND state != 'disabled'
           AND COALESCE(epays_merchant_domain, '') = ''
        """
    )
    provider_ids = [row[0] for row in cr.fetchall()]
    if provider_ids:
        _logger.warning(
            "ePays providers %s have no Merchant Domain: ePays is not offered to customers until "
            "it is set", provider_ids,
        )

    cr.execute(
        """
        SELECT id
          FROM payment_provider
         WHERE code = 'epays'
           AND state != 'disabled'
           AND epays_mode IN ('sandbox', 'localhost')
           AND (COALESCE(epays_sandbox_api_id, '') = ''
                OR COALESCE(epays_sandbox_master_key, '') = '')
        """
    )
    provider_ids = [row[0] for row in cr.fetchall()]
    if provider_ids:
        _logger.warning(
            "ePays providers %s are in Sandbox or Localhost mode without sandbox credentials: "
            "ePays is not offered to customers until they are entered. The production credentials "
            "are no longer sent to another server", provider_ids,
        )
