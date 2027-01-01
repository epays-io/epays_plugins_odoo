# Part of ePays Payment Provider. See LICENSE file for full copyright and licensing details.

import logging
import time

import psycopg2

from odoo import api, fields, models

from odoo.addons.payment_epays import const

_logger = logging.getLogger(__name__)

# The minute in which a used-up budget was last logged by this process, by kind of caller.
USED_UP_LOGGED = {}


class PaymentEpaysCallCount(models.Model):
    """ The requests this database sent to ePays in one clock minute, by kind of caller.

    ePays counts the calls of a shop together, whoever of its customers caused them, and refused
    calls are what locks a licence. The limits per payment and per order live in each Odoo process,
    so that a script using many carts, or many workers, could still use the shop's calls up. This
    count is the one every worker reads (S32): customers' requests and the scheduled check each
    have their share of a minute (`const.CALL_BUDGETS`), so that neither keeps the other from
    ePays, and the merchant's own actions are counted but never refused.

    A call is counted in its own database transaction, as the request that makes it can still be
    rolled back, and must not hold the row while ePays answers. All providers count together: they
    call from the same server.
    """
    _name = 'payment.epays.call.count'
    _description = "ePays Calls of a Minute"
    _order = 'minute desc, id desc'

    minute = fields.Integer(required=True)
    caller = fields.Selection(selection=const.CALLERS, required=True)
    calls = fields.Integer(required=True, default=0)

    _sql_constraints = [(
        'minute_caller_unique', 'UNIQUE(minute, caller)',
        "The ePays calls of a minute are counted once by kind of caller.",
    )]

    @api.model
    def _epays_get_minute(self):
        """ Return the clock minute calls are counted in now. """
        return int(time.time() // const.CALL_BUDGET_WINDOW)

    @api.model
    def _epays_get_caller(self):
        """ Return who is calling ePays. The entry points of the scheduled check and of the
        merchant's actions say so in the context; anything else counts as a customer's request, so
        that a path nobody marked is not left without a limit.

        :return: `customer`, `scheduler` or `merchant`.
        :rtype: str
        """
        caller = self.env.context.get(const.CALLER_CONTEXT_KEY)
        return caller if caller in dict(const.CALLERS) else 'customer'

    @api.model
    def _epays_count(self):
        """ Count one request to ePays, as it is sent.

        Another worker counting in the same instant makes this transaction fail, so it is tried
        again. If the count cannot be written, the request is sent anyway: the limits of each
        process still hold, and a database problem must not stop payments.

        :return: None
        """
        minute, caller = self._epays_get_minute(), self._epays_get_caller()
        for _attempt in range(const.CALL_COUNT_ATTEMPTS):
            try:
                with self.pool.cursor() as cr:
                    cr.execute(
                        """
                        INSERT INTO payment_epays_call_count
                                    (minute, caller, calls, create_date, write_date)
                             VALUES (%s, %s, 1, now() AT TIME ZONE 'UTC', now() AT TIME ZONE 'UTC')
                        ON CONFLICT (minute, caller)
                          DO UPDATE SET calls = payment_epays_call_count.calls + 1,
                                        write_date = now() AT TIME ZONE 'UTC'
                        """,
                        (minute, caller),
                    )
            except psycopg2.errors.SerializationFailure:
                continue
            except psycopg2.Error as error:
                _logger.warning("could not count a request to ePays: %s", error.pgcode)
            return
        _logger.warning("could not count a request to ePays: too many workers counting at once")

    @api.model
    def _epays_get_calls(self, caller):
        """ Return the requests of a kind of caller in the current minute, as committed by every
        worker: the cursor of the request reads the database as it was when the request started.

        :param str caller: `customer`, `scheduler` or `merchant`.
        :return: The number of requests, 0 if it cannot be read.
        :rtype: int
        """
        try:
            with self.pool.cursor() as cr:
                cr.execute(
                    "SELECT calls FROM payment_epays_call_count WHERE minute = %s AND caller = %s",
                    (self._epays_get_minute(), caller),
                )
                row = cr.fetchone()
        except psycopg2.Error as error:
            _logger.warning("could not read the count of requests to ePays: %s", error.pgcode)
            return 0
        return row[0] if row else 0

    @api.model
    def _epays_has_budget(self):
        """ Return whether the caller may start something that calls ePays now. It is asked once,
        before a payment start, a public read or a payment of the scheduled check: the calls of
        what was allowed are counted but not cut off, so that nothing stops half done, e.g. with
        the old payment voided and no new one created.

        :return: Whether the caller's share of this minute is not used up. Always for the merchant.
        :rtype: bool
        """
        caller = self._epays_get_caller()
        budget = const.CALL_BUDGETS.get(caller)
        if budget is None:
            return True
        if self._epays_get_calls(caller) < budget:
            return True
        minute = self._epays_get_minute()
        if USED_UP_LOGGED.get(caller) != minute:  # Once a minute: a script must not fill the log.
            USED_UP_LOGGED[caller] = minute
            _logger.warning(
                "this database sent ePays %s requests this minute for its %s: the next ones wait",
                budget, dict(const.CALLERS)[caller].lower(),
            )
        return False

    @api.model
    def _epays_forget_old_minutes(self):
        """ Delete the counts nobody reads any more. Called by the scheduled check.

        :return: None
        """
        self.env.cr.execute(
            "DELETE FROM payment_epays_call_count WHERE minute < %s",
            (self._epays_get_minute() - const.CALL_COUNT_KEPT_MINUTES,),
        )
