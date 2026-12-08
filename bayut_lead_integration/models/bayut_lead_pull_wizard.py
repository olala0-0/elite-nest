# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import fields, models


class BayutLeadPullWizard(models.TransientModel):
    _name = "bayut.lead.pull.wizard"
    _description = "Pull Bayut Leads for a Period"

    date_from = fields.Date(
        string="From",
        required=True,
        default=lambda self: fields.Date.context_today(self) - timedelta(days=30),
    )
    date_to = fields.Date(
        string="To",
        required=True,
        default=fields.Date.context_today,
    )

    def action_pull(self):
        self.ensure_one()
        Connector = self.env["bayut.connector"]
        res = Connector.cron_sync_leads(date_from=self.date_from, date_to=self.date_to, trigger="range")
        return Connector._lead_pull_notification(res)
