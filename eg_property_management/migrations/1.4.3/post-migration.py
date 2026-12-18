import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

OLD_KEY = 'eg_property_management.renewal_notice_months'
NEW_KEY = 'eg_property_management.lease_renewal_notice_days'
MONTHS_TO_DAYS = {'1': 30, '2': 60, '3': 90}
DEFAULT_DAYS = 90


def migrate(cr, version):
    """'Renewal Notice Period' (1/2/3 months) became 'Renewal Notice (Days)':
    carry the saved value over (1 -> 30, 2 -> 60, 3 -> 90; never saved -> 90)
    and remove the old parameter. A days value that already exists is kept."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    params = env['ir.config_parameter'].sudo()
    old_value = params.get_param(OLD_KEY)  # False when it was never saved

    if params.get_param(NEW_KEY):
        _logger.info("eg_property_management: %s already set (%s); kept.", NEW_KEY, params.get_param(NEW_KEY))
    else:
        if not old_value:
            days = DEFAULT_DAYS
        else:
            days = MONTHS_TO_DAYS.get(str(old_value).strip())
            if days is None:
                _logger.warning(
                    "eg_property_management: unexpected %s=%r; using %s days.", OLD_KEY, old_value, DEFAULT_DAYS)
                days = DEFAULT_DAYS
        params.set_param(NEW_KEY, str(days))
        _logger.info("eg_property_management: renewal notice %r month(s) -> %s days (%s).",
                     old_value, days, NEW_KEY)

    if old_value:
        params.set_param(OLD_KEY, False)  # set_param(key, False) deletes the parameter
