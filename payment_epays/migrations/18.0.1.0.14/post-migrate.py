# Part of ePays Payment Provider. See LICENSE file for full copyright and licensing details.

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """ 18.0.1.0.14: the production credentials are sent to the production server only. Before, a
    provider in Sandbox or Localhost mode without a complete sandbox pair sent its production pair
    there.

    Such a provider keeps working: its production pair is copied to its sandbox pair, which only
    writes down what it was doing. The master key is copied as stored, encrypted with the same key.
    A provider in Production mode is left alone: it sends nothing to another server.
    """
    cr.execute(
        """
        UPDATE payment_provider
           SET epays_sandbox_api_id = epays_api_id,
               epays_sandbox_master_key = epays_master_key
         WHERE code = 'epays'
           AND epays_mode IN ('sandbox', 'localhost')
           AND (COALESCE(epays_sandbox_api_id, '') = ''
                OR COALESCE(epays_sandbox_master_key, '') = '')
           AND COALESCE(epays_api_id, '') != ''
           AND COALESCE(epays_master_key, '') != ''
     RETURNING id
        """
    )
    provider_ids = [row[0] for row in cr.fetchall()]
    if provider_ids:
        _logger.warning(
            "ePays providers %s used their production credentials in Sandbox or Localhost mode: "
            "they were copied to the sandbox credentials, which those modes now require",
            provider_ids,
        )
