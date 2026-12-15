# -*- coding: utf-8 -*-
from odoo import fields, models, _
from odoo.exceptions import UserError
from .bayut_connector import DEFAULT_LEADS_API_URL, DEFAULT_LISTING_API_URL


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    bayut_api_url = fields.Char(
        string="Bayut Leads API URL",
        default=DEFAULT_LEADS_API_URL,
        config_parameter="bayut_lead_integration.bayut_api_url",
        help="Endpoint URL for the Bayut Leads API.",
    )
    bayut_api_key = fields.Char(
        groups="bayut_lead_integration.group_bayut_user",
        string="Bayut Leads API Key",
        config_parameter="bayut_lead_integration.bayut_api_key",
        help="Bearer API token provided by Bayut Support.",
    )
    bayut_listing_api_url = fields.Char(
        string="Bayut Listing API URL",
        default=DEFAULT_LISTING_API_URL,
        config_parameter="bayut_lead_integration.bayut_listing_api_url",
        help="Endpoint URL for pushing/updating property listings on Bayut Profolio.",
    )
    bayut_listing_api_key = fields.Char(
        groups="bayut_lead_integration.group_bayut_user",
        string="Bayut Listing API Key",
        config_parameter="bayut_lead_integration.bayut_listing_api_key",
        help="Listing API Bearer token provided by the Bayut team.",
    )
    bayut_v7_api_key = fields.Char(
        string="Bayut v7 Pull API Key",
        groups="bayut_lead_integration.group_bayut_user",
        config_parameter="bayut_lead_integration.v7_api_key",
        help="Bearer key for the v7 Pull Leads API (website-client-leads). When set, the backup lead "
             "pull and the WhatsApp status check use v7 instead of v1.",
    )
    bayut_v7_dubizzle_api_key = fields.Char(
        string="dubizzle v7 Pull API Key",
        groups="bayut_lead_integration.group_bayut_user",
        config_parameter="bayut_lead_integration.v7_dubizzle_api_key",
        help="Only if dubizzle gave you a different key. Empty: the Bayut v7 key is used for dubizzle too.",
    )
    bayut_v1_off = fields.Boolean(
        string="Switch off Bayut v1 API",
        config_parameter="bayut_lead_integration.v1_off",
        help="Stops every call to api.bayut.com/v1: lead pull, WhatsApp status, listing sync, publish / "
             "update / unpublish, location search and the v1 connection test.",
    )
    bayut_push_secret = fields.Char(
        groups="bayut_lead_integration.group_bayut_user",
        string="Bayut Push Secret Key",
        config_parameter="bayut_lead_integration.bayut_push_secret",
        help="Secret key issued by Bayut after registering your Push API URL. "
             "Used to verify the X-Bayut-Signature header (md5(secret + body)).",
    )
    dubizzle_push_secret = fields.Char(
        groups="bayut_lead_integration.group_bayut_user",
        string="dubizzle Push Secret Key",
        config_parameter="bayut_lead_integration.dubizzle_push_secret",
        help="Secret key issued by dubizzle after registering your Push API URL. "
             "Used to verify the X-dubizzle-Signature header (md5(secret + body)).",
    )
    bayut_dubizzle_webhook_url = fields.Char(
        string="dubizzle Push API URL",
        compute="_compute_bayut_sync_info",
        readonly=True,
    )
    bayut_default_team_id = fields.Many2one(
        comodel_name="crm.team",
        string="Bayut Team",
        config_parameter="bayut_lead_integration.bayut_default_team_id",
        help="Bayut leads get this sales team. Its members who are Bayut Agents take turns receiving "
             "leads that have no listing agent and no matching Bayut agent email.",
    )
    bayut_default_user_id = fields.Many2one(
        comodel_name="res.users",
        string="Default Salesperson",
        config_parameter="bayut_lead_integration.bayut_default_user_id",
        domain=[("share", "=", False)],
        help="Salesperson automatically assigned to newly imported Bayut leads.",
    )
    bayut_company_id = fields.Many2one(
        comodel_name="res.company",
        string="Bayut Company",
        config_parameter="bayut_lead_integration.bayut_company_id",
        help="Company that owns imported Bayut leads. Saving moves existing Bayut leads "
             "to this company as well.",
    )
    bayut_response_reminder_minutes = fields.Integer(
        string="Remind Agent After (min)",
        default=15,
        config_parameter="bayut_lead_integration.response_reminder_minutes",
        help="Minutes without first contact before the agent gets a reminder.",
    )
    bayut_response_escalation_minutes = fields.Integer(
        string="Alert Manager After (min)",
        default=30,
        config_parameter="bayut_lead_integration.response_escalation_minutes",
        help="Minutes without first contact before the escalation manager is alerted.",
    )
    bayut_response_manager_id = fields.Many2one(
        comodel_name="res.users",
        string="Escalation Manager",
        config_parameter="bayut_lead_integration.response_manager_id",
        domain=lambda self: self.env["bayut.connector"]._bayut_manager_domain(),
        help="Must be a Bayut Manager. Alerted when a Bayut lead is not contacted in time. "
             "Empty: the Bayut Team leader, if a Bayut Manager.",
    )
    bayut_routing_ignore_agent_emails = fields.Char(
        string="Ignore these agent emails for routing",
        config_parameter="bayut_lead_integration.routing_ignore_agent_emails",
        help="Comma-separated. Bayut agent emails that must never decide who gets a lead "
             "(e.g. the agency account Bayut puts on every lead).",
    )
    bayut_escalation_hour_start = fields.Float(
        string="Escalate From (Dubai)",
        default=9.0,
        config_parameter="bayut_lead_integration.escalation_hour_start",
        help="Manager escalations are sent only between these hours, Asia/Dubai time. "
             "Agent reminders run 24/7.",
    )
    bayut_escalation_hour_end = fields.Float(
        string="Escalate Until (Dubai)",
        default=21.0,
        config_parameter="bayut_lead_integration.escalation_hour_end",
    )
    bayut_sync_interval = fields.Integer(
        string="Sync Interval (Minutes)",
        default=10,
        config_parameter="bayut_lead_integration.bayut_sync_interval",
        help="Frequency in minutes for the 'Bayut: Sync Leads' scheduled action.",
    )
    bayut_last_sync = fields.Datetime(
        string="Last Leads Sync",
        compute="_compute_bayut_sync_info",
        readonly=True,
    )
    bayut_xml_feed_url = fields.Char(
        string="Profolio XML Feed URL",
        compute="_compute_bayut_sync_info",
        readonly=True,
    )
    bayut_json_feed_url = fields.Char(
        string="Profolio JSON Feed URL",
        compute="_compute_bayut_sync_info",
        readonly=True,
    )
    bayut_webhook_url = fields.Char(
        string="Leads Webhook URL",
        compute="_compute_bayut_sync_info",
        readonly=True,
    )
    bayut_sync_log_count = fields.Integer(
        string="Bayut Sync Logs Count",
        compute="_compute_bayut_sync_info",
        readonly=True,
    )
    bayut_recent_log_ids = fields.Many2many(
        comodel_name="bayut.sync.log",
        string="Recent Bayut Sync Logs",
        compute="_compute_bayut_sync_info",
        readonly=True,
    )

    def _compute_bayut_sync_info(self):
        connector = self.env["bayut.connector"].sudo()._get_connector()
        recent_logs = self.env["bayut.sync.log"].sudo().search([], limit=10)
        total_logs = self.env["bayut.sync.log"].sudo().search_count([])
        for record in self:
            record.bayut_last_sync = connector.last_sync
            record.bayut_xml_feed_url = connector.xml_feed_url
            record.bayut_json_feed_url = connector.json_feed_url
            record.bayut_webhook_url = connector.webhook_url
            record.bayut_dubizzle_webhook_url = connector.dubizzle_webhook_url
            record.bayut_sync_log_count = total_logs
            record.bayut_recent_log_ids = recent_logs

    def set_values(self):
        manager = self.bayut_response_manager_id
        if manager and not manager.has_group("bayut_lead_integration.group_bayut_manager"):
            raise UserError(_("The Escalation Manager must be a Bayut Manager."))
        super().set_values()
        interval = max(int(self.bayut_sync_interval or 10), 1)
        cron = self.env.ref(
            "bayut_lead_integration.ir_cron_bayut_sync_leads",
            raise_if_not_found=False,
        )
        if cron:
            cron.sudo().write({
                "interval_number": interval,
                "interval_type": "minutes",
            })
        connector = self.env["bayut.connector"].sudo()._get_connector()
        connector.with_context(skip_param_sync=True).write({
            "api_url": self.bayut_api_url or DEFAULT_LEADS_API_URL,
            "api_key": self.bayut_api_key or "",
            "listing_api_url": self.bayut_listing_api_url or DEFAULT_LISTING_API_URL,
            "listing_api_key": self.bayut_listing_api_key or "",
            "default_team_id": self.bayut_default_team_id.id or False,
            "default_user_id": self.bayut_default_user_id.id or False,
            "sync_interval": interval,
        })
        if self.bayut_company_id:
            self.env["bayut.connector"].sudo()._bayut_move_leads_to_company(self.bayut_company_id)

    def action_bayut_test_connection(self):
        """Save current settings and test the Bayut API connection."""
        self.ensure_one()
        self.set_values()
        result = self.env["bayut.connector"].test_api_connection()
        is_ok = bool(result.get("success"))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Bayut Connection Successful") if is_ok else _("Bayut Connection Failed"),
                "message": result.get("message", ""),
                "type": "success" if is_ok else "warning",
                "sticky": not is_ok,
            },
        }

    def action_bayut_sync_now(self):
        """Save current settings and run the Bayut lead synchronization immediately."""
        self.ensure_one()
        self.set_values()
        result = self.env["bayut.connector"].cron_sync_leads(trigger="manual")
        is_ok = result.get("status") in ("success", "skipped")
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Bayut Manual Lead Sync"),
                "message": result.get("message", ""),
                "type": "success" if is_ok else "warning",
                "sticky": not is_ok,
            },
        }

    def action_bayut_sync_listings_now(self):
        """Save current settings and synchronize all published Bayut listings immediately."""
        self.ensure_one()
        self.set_values()
        result = self.env["bayut.connector"].cron_sync_listings()
        is_ok = result.get("status") == "success"
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Bayut Listing Sync"),
                "message": result.get("message", ""),
                "type": "success" if is_ok else "warning",
                "sticky": False,
            },
        }

    def action_open_bayut_sync_logs(self):
        """Smart button action in Settings to view all Bayut sync logs."""
        self.ensure_one()
        return {
            "name": _("Bayut Sync Logs"),
            "type": "ir.actions.act_window",
            "res_model": "bayut.sync.log",
            "view_mode": "list,form",
            "target": "current",
        }
