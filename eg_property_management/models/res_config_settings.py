from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Allowed range for the renewal notice period, also enforced by the cron.
LEASE_RENEWAL_NOTICE_DAYS_MIN = 1
LEASE_RENEWAL_NOTICE_DAYS_MAX = 365


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    lease_renewal_notice_days = fields.Integer(
        string="Renewal Notice (Days)",
        config_parameter="eg_property_management.lease_renewal_notice_days",
        default=90,
        help="Number of days before the contract end date to email the tenant a renewal notice.",
    )

    @api.constrains('lease_renewal_notice_days')
    def _check_lease_renewal_notice_days(self):
        for rec in self:
            if not LEASE_RENEWAL_NOTICE_DAYS_MIN <= rec.lease_renewal_notice_days <= LEASE_RENEWAL_NOTICE_DAYS_MAX:
                raise ValidationError(_(
                    "Renewal Notice (Days) must be a number between %(min)s and %(max)s.",
                    min=LEASE_RENEWAL_NOTICE_DAYS_MIN, max=LEASE_RENEWAL_NOTICE_DAYS_MAX,
                ))
    rent_invoice_product_id = fields.Many2one(
        comodel_name="product.product",
        string="Rent Invoice Product",
        config_parameter="eg_property_management.rent_invoice_product_id",
        check_company=False,
    )
    rent_invoice_description = fields.Char(
        string="Rent Invoice Description",
        config_parameter="eg_property_management.rent_invoice_description",
    )
    deposit_invoice_product_id = fields.Many2one(
        comodel_name="product.product",
        string="Deposit Invoice Product",
        config_parameter="eg_property_management.deposit_invoice_product_id",
        check_company=False,
    )
    deposit_invoice_description = fields.Char(
        string="Deposit Invoice Description",
        config_parameter="eg_property_management.deposit_invoice_description",
    )
    maintenance_invoice_product_id = fields.Many2one(
        comodel_name="product.product",
        string="Maintenance Invoice Product",
        config_parameter="eg_property_management.maintenance_invoice_product_id",
        check_company=False,
    )
    maintenance_invoice_description = fields.Char(
        string="Maintenance Invoice Description",
        config_parameter="eg_property_management.maintenance_invoice_description",
    )
    penalty_invoice_product_id = fields.Many2one(
        comodel_name="product.product",
        string="Penalty Invoice Product",
        config_parameter="eg_property_management.penalty_invoice_product_id",
        check_company=False,
    )
    penalty_invoice_description = fields.Char(
        string="Penalty Invoice Description",
        config_parameter="eg_property_management.penalty_invoice_description",
    )
    ejari_fee_invoice_product_id = fields.Many2one(
        comodel_name="product.product",
        string="Ejari Fee Invoice Product",
        config_parameter="eg_property_management.ejari_fee_invoice_product_id",
        check_company=False,
    )
    ejari_fee_invoice_description = fields.Char(
        string="Ejari Fee Invoice Description",
        config_parameter="eg_property_management.ejari_fee_invoice_description",
    )
    admin_charge_invoice_product_id = fields.Many2one(
        comodel_name="product.product",
        string="Admin Charge Invoice Product",
        config_parameter="eg_property_management.admin_charge_invoice_product_id",
        check_company=False,
    )
    admin_charge_invoice_description = fields.Char(
        string="Admin Charge Invoice Description",
        config_parameter="eg_property_management.admin_charge_invoice_description",
    )
    commission_invoice_product_id = fields.Many2one(
        comodel_name="product.product",
        string="Commission Invoice Product",
        config_parameter="eg_property_management.commission_invoice_product_id",
        check_company=False,
    )
    commission_invoice_description = fields.Char(
        string="Commission Invoice Description",
        config_parameter="eg_property_management.commission_invoice_description",
    )
    parking_fee_invoice_product_id = fields.Many2one(
        comodel_name="product.product",
        string="Parking Fee Invoice Product",
        config_parameter="eg_property_management.parking_fee_invoice_product_id",
        check_company=False,
    )
    parking_fee_invoice_description = fields.Char(
        string="Parking Fee Invoice Description",
        config_parameter="eg_property_management.parking_fee_invoice_description",
    )
    dilapidation_invoice_product_id = fields.Many2one(
        comodel_name="product.product",
        string="Dilapidation Invoice Product",
        config_parameter="eg_property_management.dilapidation_invoice_product_id",
        check_company=False,
    )
    dilapidation_invoice_description = fields.Char(
        string="Dilapidation Invoice Description",
        config_parameter="eg_property_management.dilapidation_invoice_description",
    )
    shortfall_rent_invoice_product_id = fields.Many2one(
        comodel_name="product.product",
        string="Shortfall Rent Invoice Product",
        config_parameter="eg_property_management.shortfall_rent_invoice_product_id",
        check_company=False,
    )
    shortfall_rent_invoice_description = fields.Char(
        string="Shortfall Rent Invoice Description",
        config_parameter="eg_property_management.shortfall_rent_invoice_description",
    )

    contract_expiry_notice_days = fields.Integer(
        string="Expiry Notice (Days)",
        default=90,
        config_parameter="eg_property_management.contract_expiry_notice_days",
    )
    payment_reminder_min_days = fields.Integer(
        string="Payment Reminder Min Days",
        default=10,
        config_parameter="eg_property_management.payment_reminder_min_days",
    )
    payment_reminder_max_days = fields.Integer(
        string="Payment Reminder Max Days",
        default=15,
        config_parameter="eg_property_management.payment_reminder_max_days",
    )
    finance_user_ids = fields.Many2many(
        comodel_name="res.users",
        string="Finance Notification Users",
        relation="res_config_settings_finance_users_rel",
    )

    def set_values(self):
        super().set_values()
        param = self.env['ir.config_parameter'].sudo()
        param.set_param(
            'eg_property_management.finance_user_ids',
            ','.join(map(str, self.finance_user_ids.ids))
        )

    @api.model
    def get_values(self):
        res = super().get_values()
        param = self.env['ir.config_parameter'].sudo()
        finance_ids_str = param.get_param('eg_property_management.finance_user_ids', '')
        if finance_ids_str:
            user_ids = [int(x) for x in finance_ids_str.split(',') if x.strip().isdigit()]
            res['finance_user_ids'] = [(6, 0, user_ids)]
        return res

    @api.model
    def action_init_default_invoice_params(self):
        """Initialize default ir.config_parameter keys only if they do not already exist,
        preventing UniqueViolation on module upgrade after Settings have been saved."""
        param = self.env['ir.config_parameter'].sudo()
        product_defaults = [
            ('eg_property_management.rent_invoice_product_id', 'eg_property_management.product_product_installment_1'),
            ('eg_property_management.deposit_invoice_product_id', 'eg_property_management.product_product_deposit_2'),
            ('eg_property_management.maintenance_invoice_product_id', 'eg_property_management.product_product_maintenance_4'),
            ('eg_property_management.penalty_invoice_product_id', 'eg_property_management.product_product_penalty_3'),
        ]
        for key, xml_id in product_defaults:
            if not param.get_param(key):
                rec = self.env.ref(xml_id, raise_if_not_found=False)
                if rec:
                    param.set_param(key, str(rec.id))

        text_defaults = [
            ('eg_property_management.rent_invoice_description', 'Rent Installment'),
            ('eg_property_management.deposit_invoice_description', 'Security Deposit'),
            ('eg_property_management.maintenance_invoice_description', 'Maintenance Charge'),
            ('eg_property_management.penalty_invoice_description', 'Penalty'),
        ]
        for key, val in text_defaults:
            if not param.get_param(key):
                param.set_param(key, val)
