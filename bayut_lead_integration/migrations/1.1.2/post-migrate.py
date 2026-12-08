# -*- coding: utf-8 -*-
"""1.1.2: catch-up leads (imported more than 24 h after they reached Bayut) were saved without a
response status, so they did not show in "Waiting". Mark them Waiting + Late Import (no alerts)."""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute(
        """
        UPDATE crm_lead
           SET bayut_response_state = 'waiting', bayut_late_import = TRUE
         WHERE bayut_lead_id IS NOT NULL
           AND bayut_response_state IS NULL
           AND bayut_assigned_at IS NOT NULL
           AND bayut_first_contact_at IS NULL
        """
    )
    _logger.info("Bayut 1.1.2: %s catch-up lead(s) set to Waiting (late import, no alerts).", cr.rowcount)
