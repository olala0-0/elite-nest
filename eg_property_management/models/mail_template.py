from odoo import fields, models


class MailTemplate(models.Model):
    _inherit = 'mail.template'

    is_tenant_email_template = fields.Boolean(
        string="Tenant Email Template",
        default=False,
        help="Listed under Property Management > Configuration > Tenant Email Templates, "
             "where Template Editors can change the wording of the automatic tenant emails.",
    )
