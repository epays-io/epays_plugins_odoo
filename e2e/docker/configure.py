# Part of ePays Payment Provider. See LICENSE file for full copyright and licensing details.
""" Configure a test shop for the local ePays API. Run through `odoo shell`, by `shops.py`.

The credentials come from the environment and are never printed. The admin, who pays in the
tests, gets an address in `E2E_CUSTOMER_COUNTRY`: a gateway can be limited to some countries.
"""

import os
from datetime import datetime, timedelta

odoo_env = globals()['env']

icp = odoo_env['ir.config_parameter'].sudo()
icp.set_param('web.base.url', os.environ['E2E_BASE_URL'])
icp.set_param('web.base.url.freeze', 'True')

# The demo company sells in USD and ePays charges BHD: the addon converts with Odoo's rates.
company = odoo_env.company
bhd = odoo_env.ref('base.BHD')
bhd.active = True
if company.currency_id != bhd and not odoo_env['res.currency.rate'].search(
    [('currency_id', '=', bhd.id), ('company_id', '=', company.id)]
):
    odoo_env['res.currency.rate'].create({
        'currency_id': bhd.id, 'company_id': company.id, 'rate': 0.376, 'name': '2026-01-01',
    })

# Unpublished: only internal users, like the admin, see the provider (Localhost mode cannot be
# published). Sandbox and Localhost use the sandbox pair alone, so the test merchant goes there.
# The production pair is required whatever the mode and is never sent here: it is not a merchant's,
# as the provider warns while the two pairs are the same.
provider = odoo_env['payment.provider'].search(
    [('code', '=', 'epays'), ('company_id', '=', company.id)]
)
provider.ensure_one()
mode = os.environ['E2E_EPAYS_MODE']
api_id, master_key = os.environ['E2E_EPAYS_API_ID'], os.environ['E2E_EPAYS_MASTER_KEY']
provider.write({
    'state': 'test',
    'is_published': False,
    'epays_mode': mode,
    'epays_merchant_domain': os.environ['E2E_EPAYS_DOMAIN'],
    'epays_link_expiry': 60,
    'epays_api_id': 'e2e-no-production-merchant',
    'epays_master_key': 'e2e-no-production-key',
    'epays_sandbox_api_id': api_id,
    'epays_sandbox_master_key': master_key,
})
epays_method = odoo_env['payment.method'].search([('code', '=', 'epays')], limit=1)
epays_method.active = True
provider.payment_method_ids = [(4, epays_method.id)]

order_sequence = odoo_env['ir.sequence'].search([('code', '=', 'sale.order')])
order_sequence.prefix = os.environ['E2E_ORDER_PREFIX']

# The tests run the scheduled check themselves, when their scenario says so.
odoo_env.ref('payment_epays.cron_epays_poll_pending').nextcall = (
    datetime.now() + timedelta(days=7)
).replace(microsecond=0)

country = odoo_env['res.country'].search(
    [('code', '=', os.environ['E2E_CUSTOMER_COUNTRY'])], limit=1
)
odoo_env.ref('base.partner_admin').write({
    'country_id': country.id, 'state_id': False, 'city': 'Manama', 'zip': '317',
    'street': 'Road 1, Block 317',
})
odoo_env.cr.commit()
print(
    f"configured: provider {provider.id} ({provider.state}, {provider.epays_mode}), "
    f"admin in {country.code}"
)
