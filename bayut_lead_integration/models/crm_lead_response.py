# -*- coding: utf-8 -*-
"""Bayut lead routing, contact tracking, escalation and archive protection.

* Routing (bayut.connector._bayut_route_user): listing agent -> Odoo user matching Bayut's
  agent email -> round-robin over Bayut Agents in the Bayut Team -> Default Salesperson.
* Contacted:
    - WhatsApp leads: ONLY Bayut's delivery status "agent_contacted_lead" (synced from
      GET /v1/leads every 5 minutes and on every pull). Source = "bayut".
    - Phone / email leads (Bayut does not track them): the agent marks first contact
      (button "First Contact Made", the first-contact activity done, or a note). Source = "manual".
* Escalation (cron every 5 min): agent reminder after REMINDER minutes (24/7); manager alert
  after ESCALATION minutes, only inside the escalation hours (Dubai time); outside them the
  alert goes out at the start of the next window.
* Archive protection: a Bayut lead that was never contacted can only be archived by marking
  it lost WITH a lost reason. Every archive is logged in the chatter and in Sync Logs.
"""
import logging
from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .bayut_connector import BAYUT_LOCAL_UTC_OFFSET

_logger = logging.getLogger(__name__)

PARAM = "bayut_lead_integration."
DEFAULT_REMINDER_MIN = 15
DEFAULT_ESCALATION_MIN = 30
DEFAULT_ESCALATION_START = 9.0     # 09:00 Dubai
DEFAULT_ESCALATION_END = 21.0      # 21:00 Dubai
FIRST_CONTACT_SUMMARY = "Bayut lead: first contact"
LATE_IMPORT_HOURS = 24
DELIVERY_RANK = {"sent": 1, "delivered": 2, "read": 3, "agent_contacted_lead": 4}
GROUP_AGENT = "bayut_lead_integration.group_bayut_agent"
GROUP_MANAGER = "bayut_lead_integration.group_bayut_manager"


def escalation_window_open(now_utc, start, end):
    """True when `now_utc` (naive UTC) falls inside [start, end) hours, Dubai time.
    start == end means always open; start > end wraps past midnight."""
    local = now_utc + BAYUT_LOCAL_UTC_OFFSET
    hour = local.hour + local.minute / 60.0
    if start == end:
        return True
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


class CrmLead(models.Model):
    _inherit = "crm.lead"

    bayut_assigned_at = fields.Datetime(
        string="Assigned At", copy=False, readonly=True,
        help="When the current owner got this Bayut lead. The response clock starts here.",
    )
    bayut_first_contact_at = fields.Datetime(string="Contacted At", copy=False, readonly=True)
    bayut_first_contact_user_id = fields.Many2one("res.users", string="Contacted By", copy=False, readonly=True)
    bayut_contacted_source = fields.Selection(
        selection=[("bayut", "Bayut (agent contacted lead)"), ("manual", "Manual")],
        string="Contacted Via", copy=False, readonly=True,
        help="Bayut: Bayut reported agent_contacted_lead. Manual: the agent marked first contact in Odoo.",
    )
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
    bayut_portal = fields.Selection(
        selection=[("bayut", "Bayut"), ("dubizzle", "dubizzle")], string="Portal", copy=False, readonly=True,
        index=True)
    bayut_target = fields.Char(
        string="Bayut Target", copy=False, readonly=True,
        help="What the enquiry was about on the portal: listing, agent, agency, call or story.")
    bayut_late_import = fields.Boolean(
        string="Late Import", copy=False, readonly=True, index=True,
        help="The enquiry reached Bayut more than 24 hours before Odoo imported it (catch-up pull). "
             "It waits for first contact like any lead, but sends no reminders or escalations.",
    )

    bayut_contact_link = fields.Char(
        string="Bayut Contact Link", copy=False, readonly=True,
        help="Link sent by Bayut / dubizzle to reply to the enquirer on WhatsApp. Replies through "
             "this link are tracked by Bayut (agent_contacted_lead).",
    )
    bayut_reply_url = fields.Char(string="Reply URL", compute="_compute_bayut_reply_url")
    bayut_reply_tracked = fields.Boolean(string="Reply Tracked by Bayut", compute="_compute_bayut_reply_url")
    bayut_delivery_status = fields.Selection(
        selection=[("sent", "Sent"), ("delivered", "Delivered"), ("read", "Read"),
                   ("agent_contacted_lead", "Agent Contacted Lead")],
        string="Bayut Status", copy=False, readonly=True, index=True, tracking=True,
        help="Latest WhatsApp delivery status reported by Bayut.",
    )
    bayut_delivery_status_at = fields.Datetime(string="Bayut Status Time", copy=False, readonly=True)
    bayut_is_whatsapp = fields.Boolean(compute="_compute_bayut_is_whatsapp", search="_search_bayut_is_whatsapp")
    bayut_can_reassign = fields.Boolean(compute="_compute_bayut_can_reassign")

    @api.depends_context("uid")
    def _compute_bayut_can_reassign(self):
        can = self._bayut_user_can_reassign()
        for lead in self:
            lead.bayut_can_reassign = can

    # ------------------------------------------------------------------ computes
    @api.depends("bayut_lead_type")
    def _compute_bayut_is_whatsapp(self):
        for lead in self:
            lead.bayut_is_whatsapp = (lead.bayut_lead_type or "").lower() == "whatsapp"

    def _search_bayut_is_whatsapp(self, operator, value):
        positive = (operator in ("=", "==") and value) or (operator == "!=" and not value)
        return [("bayut_lead_type", "=ilike" if positive else "not ilike", "whatsapp")]

    @api.depends("bayut_contact_link", "phone", "bayut_lead_id")
    def _compute_bayut_reply_url(self):
        for lead in self:
            if lead.bayut_contact_link:
                lead.bayut_reply_url, lead.bayut_reply_tracked = lead.bayut_contact_link, True
                continue
            digits = "".join(ch for ch in (lead.phone or "") if ch.isdigit())
            lead.bayut_reply_url = f"https://wa.me/{digits}" if lead.bayut_lead_id and digits else False
            lead.bayut_reply_tracked = False

    # ------------------------------------------------------------------ settings
    @api.model
    def _bayut_param(self, key, default, cast=int):
        raw = self.env["ir.config_parameter"].sudo().get_param(PARAM + key)
        try:
            return cast(raw) if raw not in (None, False, "") else default
        except (TypeError, ValueError):
            return default

    @api.model
    def _bayut_sla_minutes(self):
        return (max(self._bayut_param("response_reminder_minutes", DEFAULT_REMINDER_MIN), 1),
                max(self._bayut_param("response_escalation_minutes", DEFAULT_ESCALATION_MIN), 1))

    @api.model
    def _bayut_escalation_hours(self):
        return (self._bayut_param("escalation_hour_start", DEFAULT_ESCALATION_START, float) % 24,
                self._bayut_param("escalation_hour_end", DEFAULT_ESCALATION_END, float) % 24)

    def _bayut_escalation_manager(self):
        """Configured Escalation Manager, else the Bayut Team leader - only if a Bayut Manager."""
        self.ensure_one()
        manager_group = self.env.ref(GROUP_MANAGER, raise_if_not_found=False)
        Users = self.env["res.users"].sudo()
        raw = self.env["ir.config_parameter"].sudo().get_param(PARAM + "response_manager_id")
        candidates = []
        if raw and str(raw).isdigit():
            candidates.append(Users.browse(int(raw)).exists())
        candidates.append(self.team_id.user_id.sudo())
        for user in candidates:
            if user and user.active and manager_group and manager_group in user.all_group_ids:
                return user
        return Users

    def _bayut_lead_link(self):
        self.ensure_one()
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        return f"{base}/odoo/action-bayut_lead_integration.action_bayut_crm_leads/{self.id}"

    # ------------------------------------------------------------------ alerts
    def _bayut_alert(self, users, subject, body_text, activity_summary=None, activity_note=None):
        """Odoo notification (+ optional activity) and an email to `users`. Never raises."""
        self.ensure_one()
        users = users.filtered(lambda u: u and not u.share)
        if not users:
            return
        link = self._bayut_lead_link()
        body = Markup("<p>%s</p><p><a href='%s'>%s</a></p>") % (body_text, link, self.name)
        try:
            lead = self.sudo().with_context(bayut_system_post=True)
            lead.message_post(
                body=body, subject=subject, partner_ids=users.partner_id.ids,
                message_type="notification", subtype_xmlid="mail.mt_note",
            )
            if activity_summary:
                for user in users:
                    lead.with_context(mail_activity_quick_update=True).activity_schedule(
                        "mail.mail_activity_data_todo", user_id=user.id,
                        summary=activity_summary, note=activity_note or body_text,
                        date_deadline=fields.Date.context_today(self),
                    )
            # Exactly ONE email per person: the chatter notification above already emails users
            # whose preference is "Handle by Emails"; only "Handle in Odoo" users (inbox
            # notification, no email) get the direct email below.
            company = self.company_id or self.env.company
            for user in users.filtered(lambda u: u.email and u.notification_type != "email"):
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
        for lead in self.sudo().filtered(lambda l: l.bayut_lead_id and not l.bayut_first_contact_at):
            # Catch-up imports (enquiry older than LATE_IMPORT_HOURS): activity only, no alerts/escalation
            late = bool(lead.bayut_received_at and now - lead.bayut_received_at > timedelta(hours=LATE_IMPORT_HOURS))
            # Late imports are Waiting too (they show in the Waiting filter) but are flagged so the
            # cron never reminds or escalates them.
            lead.with_context(bayut_skip_reassign=True).write({
                "bayut_assigned_at": now,
                "bayut_response_state": "waiting",
                "bayut_late_import": late,
            })
            lead.activity_ids.filtered(lambda a: a.summary == FIRST_CONTACT_SUMMARY).unlink()
            if not lead.user_id:
                continue   # unassigned: nobody to remind, the manager is alerted by the cron
            if lead.bayut_is_whatsapp:
                how = _("Reply with the 'Reply on WhatsApp' button so Bayut records the contact. "
                        "This activity closes by itself when Bayut reports 'agent contacted lead'.")
            else:
                how = _("Call or email the enquirer, then press 'First Contact Made'.")
            note = (_("Imported late from Bayut (received %s). ", lead.bayut_received_at) if late
                    else _("Contact the enquirer within %(min)d minutes. ", min=reminder)) + how
            lead.with_context(mail_activity_quick_update=True).activity_schedule(
                "mail.mail_activity_data_call", user_id=lead.user_id.id,
                summary=FIRST_CONTACT_SUMMARY, note=note,
                date_deadline=fields.Date.context_today(lead),
            )
            if late:
                continue
            who = lead.contact_name or lead.phone or lead.email_from or lead.name
            lead._bayut_alert(
                lead.user_id,
                _("New Bayut lead: %s", who),
                _("New Bayut %(type)s lead from %(who)s (%(phone)s). Please make first contact within "
                  "%(min)d minutes. After %(esc)d minutes without contact your manager is alerted.",
                  type=lead.bayut_lead_type or "", who=who, phone=lead.phone or lead.email_from or "-",
                  min=reminder, esc=escalation) + " " + how,
            )

    # ------------------------------------------------------------------ write guards
    def _bayut_user_can_reassign(self):
        user = self.env.user
        return (self.env.su or user.has_group(GROUP_MANAGER)
                or user.has_group("sales_team.group_sale_salesman"))

    def write(self, vals):
        if not self.env.su and not self.env.context.get("bayut_skip_reassign"):
            # Agents (without Bayut Manager or Sales rights) cannot hand their Bayut leads to someone else
            if "user_id" in vals and not self._bayut_user_can_reassign():
                if any(l.bayut_lead_id and l.user_id.id != (vals["user_id"] or False) for l in self):
                    raise UserError(_("Only a Bayut Manager can reassign Bayut leads."))
            # Never-contacted Bayut leads can only be archived as lost with a lost reason
            if "active" in vals and not vals["active"]:
                has_reason = bool(vals.get("lost_reason_id") or self.env.context.get("bayut_lost_reason_id"))
                blocked = self.filtered(lambda l: l.bayut_lead_id and l.active and not l.bayut_first_contact_at)
                if blocked and not has_reason:
                    raise UserError(_(
                        "This Bayut lead was never contacted (%s). It can only be archived by marking it "
                        "lost with a lost reason (Mark Lost > select a Lost Reason).",
                        ", ".join(blocked.mapped("name")[:5]),
                    ))
        archived = self.filtered(lambda l: l.bayut_lead_id and l.active) if ("active" in vals and not vals["active"]) else self.browse()
        res = super().write(vals)
        if archived:
            archived._bayut_log_archive(vals.get("lost_reason_id") or self.env.context.get("bayut_lost_reason_id"))
        if "user_id" in vals and vals["user_id"] and not self.env.context.get("bayut_skip_reassign"):
            # (Re-)assigned before first contact: the new owner gets a fresh clock and activity
            self.filtered(lambda l: l.bayut_lead_id and not l.bayut_first_contact_at
                          and l.bayut_response_state in ("waiting", "reminded", "escalated")
                          )._bayut_start_response_clock()
        return res

    def action_set_lost(self, **additional_values):
        reason = additional_values.get("lost_reason_id")
        if reason:
            self = self.with_context(bayut_lost_reason_id=reason)
        return super(CrmLead, self).action_set_lost(**additional_values)

    def _bayut_log_archive(self, lost_reason_id=False):
        reason = self.env["crm.lost.reason"].sudo().browse(lost_reason_id).exists() if lost_reason_id else False
        reason_txt = reason.name if reason else _("no lost reason")
        when = fields.Datetime.now()
        connector = self.env["bayut.connector"].sudo()._get_connector()
        for lead in self:
            contacted = _("contacted") if lead.bayut_first_contact_at else _("NEVER contacted")
            text = _("Bayut lead archived by %(user)s on %(when)s (UTC). Reason: %(reason)s. Lead was %(contacted)s.",
                     user=self.env.user.name, when=when, reason=reason_txt, contacted=contacted)
            lead.sudo().with_context(bayut_system_post=True).message_post(
                body=text, message_type="notification", subtype_xmlid="mail.mt_note")
            self.env["bayut.sync.log"]._log({
                "connector_id": connector.id,
                "sync_type": "archive",
                "status": "success" if lead.bayut_first_contact_at else "error",
                "message": f"{lead.name} (#{lead.id}, Bayut id {lead.bayut_lead_id}): {text}",
            })

    # ------------------------------------------------------------------ end of the clock
    def _bayut_mark_first_contact(self, user=None, source="manual", when=None, whatsapp_manual=False):
        """Stamp first contact. WhatsApp leads accept source "bayut", or a manual mark only when it
        comes from "First Contact Made" with a note (whatsapp_manual=True); activity-done and notes
        alone never mark a WhatsApp lead contacted."""
        now = fields.Datetime.now()
        when = min(when or now, now)
        user = user or self.env.user
        for lead in self.sudo().filtered(lambda l: l.bayut_lead_id and not l.bayut_first_contact_at):
            if lead.bayut_is_whatsapp and source != "bayut" and not whatsapp_manual:
                continue
            start = lead.bayut_assigned_at or lead.create_date or when
            lead.with_context(bayut_skip_reassign=True).write({
                "bayut_first_contact_at": when,
                "bayut_first_contact_user_id": (lead.user_id if source == "bayut" else user).id or False,
                "bayut_contacted_source": source,
                "bayut_response_minutes": max(int((when - start).total_seconds() // 60), 0),
                "bayut_response_state": "done",
            })
            open_first = lead.activity_ids.filtered(lambda a: a.summary == FIRST_CONTACT_SUMMARY)
            if open_first:
                open_first.with_context(bayut_system_done=True).action_feedback(
                    feedback=_("Bayut reported: agent contacted lead.") if source == "bayut"
                    else _("First contact made."))

    def _bayut_apply_delivery(self, notifications):
        """Apply Bayut delivery_notifications [{status, created_at}] to this lead."""
        self.ensure_one()
        best, best_at = None, False
        for note in notifications or []:
            if not isinstance(note, dict):
                continue
            status = (note.get("status") or "").strip().lower()
            if status not in DELIVERY_RANK:
                continue
            at = self.env["bayut.connector"]._bayut_received_utc(note.get("created_at"))
            if best is None or DELIVERY_RANK[status] > DELIVERY_RANK[best] or \
                    (status == best and at and (not best_at or at > best_at)):
                best, best_at = status, at
        if not best:
            return False
        lead = self.sudo()
        if DELIVERY_RANK[best] < DELIVERY_RANK.get(lead.bayut_delivery_status or "", 0):
            return False   # never go backwards
        if best != lead.bayut_delivery_status or best_at != lead.bayut_delivery_status_at:
            lead.with_context(bayut_skip_reassign=True).write({
                "bayut_delivery_status": best, "bayut_delivery_status_at": best_at,
            })
        if best == "agent_contacted_lead":
            lead._bayut_mark_first_contact(source="bayut", when=best_at or None)
        return True

    def _bayut_check_can_mark_contact(self):
        """The assigned agent, a Bayut Manager or a Sales user may mark first contact."""
        if self.env.su or self._bayut_user_can_reassign():
            return
        not_mine = self.filtered(lambda l: l.user_id != self.env.user)
        if not_mine:
            raise UserError(_("Only the assigned agent or a Bayut Manager can mark first contact on %s.",
                              ", ".join(not_mine.mapped("name")[:5])))

    def action_bayut_first_contact(self):
        self._bayut_check_can_mark_contact()
        if any(l.bayut_is_whatsapp for l in self):
            # WhatsApp: Bayut normally records the contact; a manual mark needs a note
            self.ensure_one()
            return {
                "name": _("First Contact Made"),
                "type": "ir.actions.act_window",
                "res_model": "bayut.first.contact.wizard",
                "view_mode": "form",
                "target": "new",
                "context": {"default_lead_id": self.id},
            }
        self._bayut_mark_first_contact(source="manual")
        return True

    def action_bayut_reply_whatsapp(self):
        self.ensure_one()
        if not self.bayut_reply_url:
            raise UserError(_("No Bayut contact link or phone number on this lead."))
        return {"type": "ir.actions.act_url", "url": self.bayut_reply_url, "target": "new"}

    def _message_post_after_hook(self, message, *args, **kwargs):
        # A note written by a person counts as manual first contact (phone / email leads only).
        # (*args: the hook takes msg_vals in some Odoo versions and not in others.)
        res = super()._message_post_after_hook(message, *args, **kwargs)
        if (not self.env.context.get("bayut_system_post")
                and message.message_type == "comment"
                and not self.env.user.share and not self.env.is_superuser()
                and self.env.user != self.env.ref("base.user_root", raise_if_not_found=False)):
            self._bayut_mark_first_contact(source="manual")
        return res

    # ------------------------------------------------------------------ cron
    @api.model
    def _bayut_cron_check_response(self):
        Connector = self.env["bayut.connector"].sudo()
        try:
            with self.env.cr.savepoint():
                Connector._bayut_sync_delivery_status()
        except Exception as exc:
            _logger.exception("Bayut delivery status sync failed")
            self.env["bayut.sync.log"]._log({
                "connector_id": Connector._get_connector().id, "sync_type": "leads", "trigger": "scheduled",
                "status": "error",
                "message": _("Bayut WhatsApp status sync crashed: %(t)s: %(e)s", t=type(exc).__name__, e=str(exc)[:500]),
            }, independent=True)

        reminder, escalation = self._bayut_sla_minutes()
        start_h, end_h = self._bayut_escalation_hours()
        now = fields.Datetime.now()
        window_open = escalation_window_open(now, start_h, end_h)
        pending = self.sudo().search([
            ("bayut_response_state", "in", ("waiting", "reminded")),
            ("bayut_first_contact_at", "=", False),
            ("bayut_assigned_at", "!=", False),
            ("bayut_late_import", "=", False),
            ("active", "=", True),
        ])
        for lead in pending:
            waited = int((now - lead.bayut_assigned_at).total_seconds() // 60)
            who = lead.contact_name or lead.phone or lead.email_from or lead.name
            escalate_due = waited >= escalation or (not lead.user_id and waited >= reminder)
            if escalate_due and window_open:
                manager = lead._bayut_escalation_manager()
                lead.with_context(bayut_skip_reassign=True).write({"bayut_response_state": "escalated"})
                if manager:
                    lead._bayut_alert(
                        manager,
                        _("ESCALATION: Bayut lead not contacted for %d min", waited),
                        _("%(agent)s has not contacted the Bayut lead %(who)s (%(phone)s) for %(min)d minutes.",
                          agent=lead.user_id.name or _("Nobody (unassigned)"), who=who,
                          phone=lead.phone or lead.email_from or "-", min=waited),
                        activity_summary=_("Escalated Bayut lead: no first contact"),
                    )
                else:
                    _logger.warning("Bayut escalation for lead %s: no Escalation Manager (Bayut Manager) set", lead.id)
                    self.env["bayut.sync.log"]._log({
                        "connector_id": Connector._get_connector().id, "sync_type": "leads", "status": "error",
                        "message": _("Lead %(name)s escalated but nobody was alerted: set an Escalation Manager "
                                     "who is a Bayut Manager.", name=lead.name),
                    })
            elif waited >= reminder and lead.bayut_response_state == "waiting" and lead.user_id:
                lead.with_context(bayut_skip_reassign=True).write({"bayut_response_state": "reminded"})
                lead._bayut_alert(
                    lead.user_id,
                    _("Reminder: Bayut lead waiting %d min", waited),
                    _("The Bayut lead %(who)s (%(phone)s) has been waiting %(min)d minutes for first contact. "
                      "Your manager is alerted at %(esc)d minutes (between %(start)s and %(end)s, Dubai time).",
                      who=who, phone=lead.phone or lead.email_from or "-", min=waited, esc=escalation,
                      start=self._bayut_hour_label(start_h), end=self._bayut_hour_label(end_h)),
                )
        return True

    @staticmethod
    def _bayut_hour_label(value):
        hours = int(value) % 24
        minutes = int(round((value - int(value)) * 60)) % 60
        return f"{hours:02d}:{minutes:02d}"


class MailActivity(models.Model):
    _inherit = "mail.activity"

    def _action_done(self, feedback=False, attachment_ids=None):
        # An activity done by a person on a phone / email Bayut lead = manual first contact
        lead_ids = [] if self.env.context.get("bayut_system_done") else \
            self.filtered(lambda a: a.res_model == "crm.lead").mapped("res_id")
        user = self.env.user
        res = super()._action_done(feedback=feedback, attachment_ids=attachment_ids)
        if lead_ids:
            self.env["crm.lead"].sudo().browse(lead_ids).exists()._bayut_mark_first_contact(user, source="manual")
        return res
