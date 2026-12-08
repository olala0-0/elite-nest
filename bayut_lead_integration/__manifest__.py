# -*- coding: utf-8 -*-
{
    "name": "Bayut Lead & Listing Integration",
    "version": "1.0.9",
    "category": "Sales/CRM",
    "summary": "Bayut / dubizzle Profolio: real-time leads into Odoo CRM and live listing status from Bayut",
    "description": """
Bayut Lead & Listing Integration
================================
* **Leads**: real-time Push API webhooks (Bayut + dubizzle, calls + WhatsApp, signed with
  X-Bayut-Signature / X-dubizzle-Signature) and a backup pull from ``GET /v1/leads``.
  Leads are de-duplicated and routed: listing agent first, otherwise round-robin over the
  Bayut sales team.
* **Response tracking**: every new lead gets a first-contact call activity; the agent is
  reminded after 15 min and the escalation manager alerted after 30 min (Odoo notification +
  email). Response time is measured per lead.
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
