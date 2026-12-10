import logging
from datetime import date

from dateutil.relativedelta import relativedelta
from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

MODULE = 'eg_property_management'

# (xml id name, record id in production, template name, model)
TENANT_TEMPLATES = [
    ('mail_template_tenant_rent_reminder', 49,
     'Tenant Rent Payment Reminder (before due date)', 'rent.installment'),
    ('mail_template_tenant_renewal_notice', 50,
     'Tenant Contract Expiry Notice (90 days before)', 'rent.contract'),
]


def _find_template(env, rec_id, name, model):
    """The known id is used only if its name and model match; otherwise a
    unique template with that exact name and model. Never guesses."""
    Template = env['mail.template'].with_context(active_test=False, lang='en_US')
    template = Template.browse(rec_id).exists()
    if template and template.model == model and template.name == name:
        return template
    candidates = Template.search([('name', '=', name), ('model', '=', model)])
    return candidates if len(candidates) == 1 else Template


def _link_tenant_templates(env):
    """Give the hand-made tenant templates stable XML ids. noupdate=True: the
    module never rewrites them and the id survives module updates (only
    non-noupdate xml ids missing from the data files are cleaned up).
    Subject and body are not touched - staff may have edited them."""
    IMD = env['ir.model.data']
    for xmlid_name, rec_id, name, model in TENANT_TEMPLATES:
        template = env.ref(f'{MODULE}.{xmlid_name}', raise_if_not_found=False)
        if not template:
            template = _find_template(env, rec_id, name, model)
            if not template:
                _logger.warning(
                    "%s: tenant email template '%s' (%s) not found; the cron will send its "
                    "built-in text until a template is linked to %s.%s.",
                    MODULE, name, model, MODULE, xmlid_name)
                continue
            IMD.create({
                'module': MODULE,
                'name': xmlid_name,
                'model': 'mail.template',
                'res_id': template.id,
                'noupdate': True,
            })
            _logger.info("%s: linked mail.template %s ('%s') as %s.%s",
                         MODULE, template.id, name, MODULE, xmlid_name)
        # Only the flag is written, nothing else on the template.
        env.cr.execute(
            "UPDATE mail_template SET is_tenant_email_template = TRUE WHERE id = %s",
            (template.id,))


def _flag_past_renewal_notices(env):
    """renewal_notice_sent is new. Running contracts whose notice day is today
    or already passed (end date up to today + N months) were handled by the
    old exact-date cron, so mark them: a manual run today must not email a
    tenant who already got this morning's notice. Future notices are
    unaffected."""
    months = int(env['ir.config_parameter'].sudo().get_param(
        'eg_property_management.renewal_notice_months', '3'))
    limit = date.today() + relativedelta(months=months)
    env.cr.execute("""
        UPDATE rent_contract SET renewal_notice_sent = TRUE
        WHERE state = 'running' AND end_date IS NOT NULL AND end_date <= %s
    """, (limit,))
    _logger.info("%s: %s running contract(s) with end date <= %s marked renewal_notice_sent",
                 MODULE, env.cr.rowcount, limit)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    _link_tenant_templates(env)
    _flag_past_renewal_notices(env)
