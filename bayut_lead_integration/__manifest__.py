# -*- coding: utf-8 -*-
{
    "name": "Bayut Lead & Listing Integration",
    "version": "1.2.0",
    "category": "Sales/CRM",
    "summary": "Bayut / dubizzle Profolio: real-time leads into Odoo CRM and live listing status from Bayut",
    "description": """
Bayut Lead & Listing Integration
================================
* **Leads**: real-time Push API webhooks (Bayut + dubizzle, signed with X-Bayut-Signature /
  X-dubizzle-Signature) and a backup pull from ``GET /v1/leads`` (phone, WhatsApp, email TruLeads).
  Routing: listing agent, then the Odoo user matching Bayut's agent email (not for phone leads or
  ignored emails), then Bayut Agents of the Bayut Team in turn, then the Default Salesperson.
* **v7 Pull Leads API** (website-client-leads, Bayut + dubizzle) as backup pull when a v7 key is
  set: WhatsApp / email TruLeads (listing, agent, agency), call logs and story leads since the last
  pull, max 18 requests a minute; WhatsApp delivery status from delivery_notifications.
  "Switch off Bayut v1 API" stops every api.bayut.com/v1 call (lead pull, status, listings).
* **Response tracking**: WhatsApp leads count as contacted when Bayut reports
  ``agent_contacted_lead`` (synced every 5 minutes), or by the agent with "First Contact Made" + a
  mandatory note ("Contacted Via: Manual"); phone / email leads with "First Contact Made".
  Agent reminder (24/7) and manager escalation (configurable hours, Dubai time) by Odoo
  notification + email. Never-contacted leads can only be archived as lost with a reason.
* **Access**: own "Bayut Integration" groups (Agent / Manager / Administrator), independent from
  Sales: Bayut-only users work in the Bayut app and never see the CRM app or other leads.
* **Listings**: publish, update and unpublish on Bayut from Odoo (``/v1/properties`` +
  ``/products/attach``, Bayut portal only), with validation before sending, public photo links
  and live location search. Odoo mirrors the real status of every Profolio listing.
* **Honest logging**: every sync run (scheduled, manual, date-range, webhook) writes a Sync Log,
  also when nothing was new; errors are logged in their own transaction so a crash never hides them.
* The Profolio API token is entered in Settings; it is never shipped with the module.
    """,
    "author": "Elite Nest",
    "license": "LGPL-3",
    "depends": [
        "crm",
    ],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "data/ir_cron_data.xml",
        "views/bayut_listing_views.xml",
        "views/bayut_sync_log_views.xml",
        "views/bayut_connector_views.xml",
        "views/crm_lead_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "images": [
        "static/description/icon.svg",
    ],
    "installable": True,
    "application": True,
    "auto_install": True,
}
