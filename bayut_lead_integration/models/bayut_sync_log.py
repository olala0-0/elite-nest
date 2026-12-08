# -*- coding: utf-8 -*-
import logging
from datetime import timedelta

from odoo import SUPERUSER_ID, api, fields, models

_logger = logging.getLogger(__name__)

QUIET_LOG_RETENTION_DAYS = 30


class BayutSyncLog(models.Model):
    _name = "bayut.sync.log"
    _description = "Bayut Lead & Listing Sync Log"
    _order = "sync_datetime desc, id desc"
    _rec_name = "sync_datetime"

    connector_id = fields.Many2one(
        comodel_name="bayut.connector",
        string="Bayut Connector",
        ondelete="cascade",
        readonly=True,
    )
    sync_datetime = fields.Datetime(
        string="Sync Date & Time",
        default=fields.Datetime.now,
        required=True,
        readonly=True,
        index=True,
    )
    sync_type = fields.Selection(
        selection=[
            ("leads", "Leads Sync"),
            ("listings", "Listings Sync"),
            ("test", "Connection Test"),
            ("archive", "Lead Archived"),
        ],
        string="Operation",
        default="leads",
        readonly=True,
        index=True,
    )
    trigger = fields.Selection(
        selection=[
            ("scheduled", "Scheduled"),
            ("manual", "Sync Leads Now"),
            ("range", "Date-Range Pull"),
            ("webhook", "Webhook"),
        ],
        string="Trigger",
        readonly=True,
        index=True,
    )
    status = fields.Selection(
        selection=[
            ("success", "Success"),
            ("error", "Error"),
        ],
        string="Status",
        required=True,
        default="success",
        readonly=True,
        index=True,
    )
    leads_created = fields.Integer(
        string="Leads Created",
        default=0,
        readonly=True,
    )
    listings_synced = fields.Integer(
        string="Listings Synced",
        default=0,
        readonly=True,
    )
    message = fields.Text(
        string="Details / Message",
        readonly=True,
    )
    no_change = fields.Boolean(
        string="Nothing New",
        readonly=True,
        help="Successful run that found nothing new. Removed automatically after "
             f"{QUIET_LOG_RETENTION_DAYS} days.",
    )

    @api.model
    def _log(self, vals, independent=False):
        """Write one sync log.

        independent=True writes it in its own database transaction, committed at once, so the
        entry survives even when the calling transaction is rolled back (crash, failed request).
        Use it for error entries. Never raises: a failing log must not break the sync itself.
        """
        vals = dict(vals)
        vals.setdefault("sync_datetime", fields.Datetime.now())
        if independent:
            try:
                with self.env.registry.cursor() as cr:
                    env = api.Environment(cr, SUPERUSER_ID, {})
                    connector_id = vals.get("connector_id")
                    if connector_id and not env["bayut.connector"].browse(connector_id).exists():
                        vals.pop("connector_id")  # connector not committed yet
                    return env["bayut.sync.log"].create(vals).id
            except Exception:
                _logger.exception("Could not write independent Bayut sync log, retrying in the current transaction")
        try:
            with self.env.cr.savepoint():
                return self.sudo().create(vals).id
        except Exception:
            _logger.exception("Could not write Bayut sync log: %s", vals.get("message"))
            return False

    @api.autovacuum
    def _gc_quiet_lead_logs(self):
        """Every run is logged now (also the quiet ones), so drop successful lead runs that
        changed nothing once they are older than QUIET_LOG_RETENTION_DAYS."""
        limit = fields.Datetime.now() - timedelta(days=QUIET_LOG_RETENTION_DAYS)
        self.sudo().search([
            ("no_change", "=", True),
            ("status", "=", "success"),
            ("sync_datetime", "<", limit),
        ]).unlink()
