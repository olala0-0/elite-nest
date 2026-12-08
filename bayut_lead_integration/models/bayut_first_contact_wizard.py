# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools.mail import is_html_empty


class BayutFirstContactWizard(models.TransientModel):
    """Manual first contact on a WhatsApp lead (Bayut did not report agent_contacted_lead,
    e.g. the agent replied from their own WhatsApp). A note is mandatory; the lead is marked
    'Contacted Via: Manual' and stops escalating."""
    _name = "bayut.first.contact.wizard"
    _description = "Bayut: First Contact Made (manual)"

    lead_id = fields.Many2one("crm.lead", string="Lead", required=True, readonly=True, ondelete="cascade")
    note = fields.Html(
        string="How did you contact the enquirer?", required=True,
        help="Mandatory. Saved on the lead's chatter.",
    )

    def action_confirm(self):
        self.ensure_one()
        lead = self.lead_id
        if is_html_empty(self.note):
            raise UserError(_("Please write a note: how and when did you contact the enquirer?"))
        lead._bayut_check_can_mark_contact()
        if lead.bayut_first_contact_at:
            raise UserError(_("This lead is already marked as contacted."))
        lead.with_context(bayut_system_post=True).message_post(
            body=Markup("<p><b>%s</b></p>%s") % (_("First contact made (manual)"), self.note),
            message_type="comment", subtype_xmlid="mail.mt_note",
        )
        lead._bayut_mark_first_contact(user=self.env.user, source="manual", whatsapp_manual=True)
        return {"type": "ir.actions.act_window_close"}
