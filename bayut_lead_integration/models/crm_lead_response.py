# -*- coding: utf-8 -*-
"""Bayut lead routing, first-contact tracking and escalation.

* Routing: the Bayut listing's agent gets the lead, otherwise the members of the Bayut sales
  team take turns (round-robin). See bayut.connector._bayut_route_user.
* First contact: every new Bayut lead gets a "First contact" call activity for its owner.
  The response is stamped when any activity on the lead is marked done, or when the agent
  presses "First Contact Made" on the lead.
* Escalation (cron every 5 min): no first contact after REMINDER minutes -> reminder to the
  agent; after ESCALATION minutes -> the escalation manager is alerted (lead stays with agent).
* Alerts: Odoo inbox notification + activity, and an email.
"""
import logging
from datetime import timedelta
from markupsafe import Markup, escape

from odoo import api, fields, models, _

_logger = logging.getLogger(__name__)

PARAM = "bayut_lead_integration."
DEFAULT_REMINDER_MIN = 15
DEFAULT_ESCALATION_MIN = 30
FIRST_CONTACT_SUMMARY = "Bayut lead: first contact"
LATE_IMPORT_HOURS = 24


class CrmLead(models.Model):
    _inherit = "crm.lead"

    bayut_assigned_at = fields.Datetime(
        string="Assigned At", copy=False, readonly=True,
        help="When the current owner got this Bayut lead. The response clock starts here.",
    )
    bayut_first_contact_at = fields.Datetime(string="First Contact", copy=False, readonly=True)
    bayut_first_contact_user_id = fields.Many2one("res.users", string="First Contact By", copy=False, readonly=True)
    bayut_response_minutes = fields.Integer(
        string="Response Time (min)", copy=False, readonly=True, aggregator="avg",
        help="Minutes from assignment to first contact.",
    )
    bayut_response_state = fields.Selection(
        selection=[
            ("waiting", "Waiting"),
            ("reminded", "Agent Reminded"),
            ("escalated", "Escalated"),
            ("done", "Contacted"),
        ],
        string="Response Status", copy=False, readonly=True, index=True, tracking=True,
    )
    bayut_routing_note = fields.Char(string="Routed By", copy=False, readonly=True)

    # ------------------------------------------------------------------ helpers
    @api.model
    def _bayut_sla_minutes(self):
        params = self.env["ir.config_parameter"].sudo()

        def _int(key, default):
            try:
                return max(int(params.get_param(PARAM + key) or default), 1)
            except (TypeError, ValueError):
                return default
        return _int("response_reminder_minutes", DEFAULT_REMINDER_MIN), \
            _int("response_escalation_minutes", DEFAULT_ESCALATION_MIN)

    def _bayut_escalation_manager(self):
        self.ensure_one()
        raw = self.env["ir.config_parameter"].sudo().get_param(PARAM + "response_manager_id")
        manager = self.env["res.users"].sudo().browse(int(raw)).exists() if raw and str(raw).isdigit() else False
        return manager or self.team_id.user_id

    def _bayut_lead_link(self):
        self.ensure_one()
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        return f"{base}/odoo/crm/{self.id}"

    def _bayut_alert(self, users, subject, body_text, activity_summary=None, activity_note=None):
        """Odoo notification (+ optional activity) and an email to `users`. Never raises."""
        self.ensure_one()
        users = users.filtered(lambda u: u and not u.share)
        if not users:
            return
        link = self._bayut_lead_link()
        body = Markup("<p>%s</p><p><a href='%s'>%s</a></p>") % (body_text, link, self.name)
        try:
            self.with_context(bayut_system_post=True).message_post(
                body=body, subject=subject, partner_ids=users.partner_id.ids,
                message_type="notification", subtype_xmlid="mail.mt_note",
            )
            if activity_summary:
                for user in users:
                    self.with_context(mail_activity_quick_update=True).activity_schedule(
                        "mail.mail_activity_data_todo", user_id=user.id,
                        summary=activity_summary, note=activity_note or body_text,
                        date_deadline=fields.Date.context_today(self),
                    )
            company = self.company_id or self.env.company
            for user in users.filtered("email"):
                self.env["mail.mail"].sudo().create({
                    "subject": subject,
                    "email_from": company.email_formatted or self.env.user.email_formatted,
                    "email_to": user.email_formatted,
                    "body_html": body,
                    "model": "crm.lead",
                    "res_id": self.id,
                    "auto_delete": True,
                })
        except Exception:
            _logger.exception("Bayut alert failed for lead %s", self.id)

    # ------------------------------------------------------------------ start of the clock
    def _bayut_start_response_clock(self):
        """New (or re-assigned) Bayut lead: first-contact activity for the owner + alert."""
        reminder, escalation = self._bayut_sla_minutes()
        now = fields.Datetime.now()
        for lead in self.filtered(lambda l: l.bayut_lead_id and not l.bayut_first_contact_at):
            # Catch-up imports (enquiry older than LATE_IMPORT_HOURS): activity only, no alerts/escalation
            late = bool(lead.bayut_received_at and now - lead.bayut_received_at > timedelta(hours=LATE_IMPORT_HOURS))
            # Unassigned leads also start the clock: nobody gets reminded, the manager is alerted
            lead.with_context(bayut_skip_reassign=True).write({
                "bayut_assigned_at": now,
                "bayut_response_state": False if late else "waiting",
            })
            lead.activity_ids.filtered(lambda a: a.summary == FIRST_CONTACT_SUMMARY).unlink()
            if not lead.user_id:
                continue
            if late:
                lead.with_context(mail_activity_quick_update=True).activity_schedule(
                    "mail.mail_activity_data_call", user_id=lead.user_id.id, summary=FIRST_CONTACT_SUMMARY,
                    note=_("Imported late from Bayut (received %s). Contact the enquirer, then mark this done.",
                           lead.bayut_received_at),
                    date_deadline=fields.Date.context_today(lead),
                )
                continue
            # quick_update: no extra "activity assigned" email, the alert below sends one
            lead.with_context(mail_activity_quick_update=True).activity_schedule(
                "mail.mail_activity_data_call", user_id=lead.user_id.id,
                summary=FIRST_CONTACT_SUMMARY,
                note=_("Contact the enquirer within %(min)d minutes, then mark this activity done.", min=reminder),
                date_deadline=fields.Date.context_today(lead),
            )
            who = lead.contact_name or lead.phone or lead.email_from or lead.name
            lead._bayut_alert(
                lead.user_id,
                _("New Bayut lead: %s", who),
                _("New Bayut %(type)s lead from %(who)s (%(phone)s). Please make first contact within "
                  "%(min)d minutes. After %(esc)d minutes without contact your manager is alerted.",
                  type=lead.bayut_lead_type or "", who=who, phone=lead.phone or lead.email_from or "-",
                  min=reminder, esc=escalation),
            )

    def write(self, vals):
        res = super().write(vals)
        if "user_id" in vals and vals["user_id"] and not self.env.context.get("bayut_skip_reassign"):
            # (Re-)assigned before first contact: the new owner gets a fresh clock and activity
            self.filtered(lambda l: l.bayut_lead_id and not l.bayut_first_contact_at
                          and l.bayut_response_state in ("waiting", "reminded", "escalated")
                          )._bayut_start_response_clock()
        return res

    # ------------------------------------------------------------------ end of the clock
    def _bayut_mark_first_contact(self, user=None):
        now = fields.Datetime.now()
        user = user or self.env.user
        for lead in self.filtered(lambda l: l.bayut_lead_id and not l.bayut_first_contact_at):
            start = lead.bayut_assigned_at or lead.create_date or now
            lead.with_context(bayut_skip_reassign=True).write({
                "bayut_first_contact_at": now,
                "bayut_first_contact_user_id": user.id,
                "bayut_response_minutes": max(int((now - start).total_seconds() // 60), 0),
                "bayut_response_state": "done",
            })

    def action_bayut_first_contact(self):
        open_first = self.activity_ids.filtered(lambda a: a.summary == FIRST_CONTACT_SUMMARY)
        self._bayut_mark_first_contact()
        if open_first:
            open_first.action_feedback(feedback=_("First contact made."))
        return True

    def _message_post_after_hook(self, message, *args, **kwargs):
        # A note or logged message written by a person on the lead also counts as first contact.
        # (*args: the hook takes msg_vals in some Odoo versions and not in others.)
        res = super()._message_post_after_hook(message, *args, **kwargs)
        if (not self.env.context.get("bayut_system_post")
                and message.message_type == "comment"
                and not self.env.user.share and not self.env.is_superuser()
                and self.env.user != self.env.ref("base.user_root", raise_if_not_found=False)):
            self._bayut_mark_first_contact()
        return res

    # ------------------------------------------------------------------ cron
    @api.model
    def _bayut_cron_check_response(self):
        reminder, escalation = self._bayut_sla_minutes()
        now = fields.Datetime.now()
        pending = self.sudo().search([
            ("bayut_response_state", "in", ("waiting", "reminded")),
            ("bayut_first_contact_at", "=", False),
            ("bayut_assigned_at", "!=", False),
            ("active", "=", True),
        ])
        for lead in pending:
            waited = int((now - lead.bayut_assigned_at).total_seconds() // 60)
            who = lead.contact_name or lead.phone or lead.email_from or lead.name
            if waited >= escalation or (not lead.user_id and waited >= reminder):
                manager = lead._bayut_escalation_manager()
                lead.with_context(bayut_skip_reassign=True).write({"bayut_response_state": "escalated"})
                lead._bayut_alert(
                    manager or lead.user_id,
                    _("ESCALATION: Bayut lead not contacted for %d min", waited),
                    _("%(agent)s has not contacted the Bayut lead %(who)s (%(phone)s) for %(min)d minutes.",
                      agent=lead.user_id.name or _("Nobody"), who=who,
                      phone=lead.phone or lead.email_from or "-", min=waited),
                    activity_summary=_("Escalated Bayut lead: no first contact"),
                )
                if not manager:
                    _logger.warning("Bayut escalation for lead %s: no escalation manager configured", lead.id)
            elif waited >= reminder and lead.bayut_response_state == "waiting":
                lead.with_context(bayut_skip_reassign=True).write({"bayut_response_state": "reminded"})
                lead._bayut_alert(
                    lead.user_id,
                    _("Reminder: Bayut lead waiting %d min", waited),
                    _("The Bayut lead %(who)s (%(phone)s) has been waiting %(min)d minutes for first contact. "
                      "Your manager is alerted at %(esc)d minutes.",
                      who=who, phone=lead.phone or lead.email_from or "-", min=waited, esc=escalation),
                )
        return True


class MailActivity(models.Model):
    _inherit = "mail.activity"

    def _action_done(self, feedback=False, attachment_ids=None):
        # Any activity done on a Bayut lead = the lead was handled -> stamp first contact
        lead_ids = self.filtered(lambda a: a.res_model == "crm.lead").mapped("res_id")
        user = self.env.user
        res = super()._action_done(feedback=feedback, attachment_ids=attachment_ids)
        if lead_ids:
            self.env["crm.lead"].sudo().browse(lead_ids).exists()._bayut_mark_first_contact(user)
        return res
