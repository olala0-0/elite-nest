# -*- coding: utf-8 -*-
"""Bayut / dubizzle v7 Pull Leads API (website-client-leads) - backup to the Push webhook.

Documentation: "New Pull API Documentation (Bayut and dubizzle)".
  GET https://www.bayut.com/api-v7/stats/website-client-leads
  GET https://dubizzle.com/profolio/api-v7/stats/website-client-leads
  Authorization: Bearer <v7 key>  (Settings, never in code)
  type=whatsapp|email + target=listing|agent|agency + is_trulead=1, type=call_logs, type=story_leads
  timestamp="YYYY-MM-DD HH:MM:SS" (Dubai time): leads since then. Answer: a JSON list, no paging.
  Limit: 20 requests per minute (we keep to V7_MAX_PER_MIN, shared by every v7 caller).
"""
import json
import logging
import time
from datetime import datetime, timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .bayut_connector import BAYUT_API_BASE, BAYUT_LOCAL_UTC_OFFSET, DELIVERY_SYNC_DAYS

_logger = logging.getLogger(__name__)

P = "bayut_lead_integration."
PARAM_V7_KEY = P + "v7_api_key"
PARAM_V7_DUBIZZLE_KEY = P + "v7_dubizzle_api_key"     # empty: the Bayut v7 key is used
PARAM_V1_OFF = P + "v1_off"

V7_ENDPOINTS = {
    "bayut": "https://www.bayut.com/api-v7/stats/website-client-leads",
    "dubizzle": "https://dubizzle.com/profolio/api-v7/stats/website-client-leads",
}
_TRULEAD_QUERIES = [(kind, target) for kind in ("whatsapp", "email") for target in ("listing", "agent", "agency")]
V7_QUERIES = {
    "bayut": _TRULEAD_QUERIES + [("call_logs", None), ("story_leads", None)],
    "dubizzle": _TRULEAD_QUERIES + [("call_logs", None)],   # story leads are not documented for dubizzle
}
V7_MAX_PER_MIN = 18          # Bayut allows 20; keep a margin for clock drift / parallel callers
V7_OVERLAP = timedelta(minutes=15)       # re-ask a little before the last pull (dedupe by lead id)
V7_FIRST_LOOKBACK = timedelta(days=3)    # first scheduled pull without a stored timestamp
V7_STATUS_DAYS = DELIVERY_SYNC_DAYS
V7_LOCK_KEY = 74_210_007                 # pg advisory lock: one v7 run at a time, all workers
DTF = "%Y-%m-%d %H:%M:%S"


def _dubai_now():
    return datetime.utcnow() + BAYUT_LOCAL_UTC_OFFSET


class BayutConnectorV7(models.Model):
    _inherit = "bayut.connector"

    # Run state kept on the connector record (not in ir.config_parameter: writing a parameter
    # clears Odoo's caches in every worker, which we would do on each request).
    v7_last_pull = fields.Text(
        string="v7 Last Pull", readonly=True, copy=False,
        help="JSON {portal: 'YYYY-MM-DD HH:MM:SS' Dubai time} of the last successful v7 pull per portal.")
    v7_request_times = fields.Text(string="v7 Request Times", readonly=True, copy=False)

    def _v7_state_write(self, vals):
        self._get_connector().sudo().with_context(skip_param_sync=True).write(vals)

    @api.model
    def _v7_last_pulls(self):
        try:
            return json.loads(self._get_connector().sudo().v7_last_pull or "{}")
        except (ValueError, TypeError):
            return {}

    # ------------------------------------------------------------------ switches & keys
    @api.model
    def _bayut_v1_off(self):
        return (self.env["ir.config_parameter"].sudo().get_param(PARAM_V1_OFF) or "").lower() in ("1", "true")

    @api.model
    def _v7_keys(self):
        """{portal: key} for the portals that can be pulled."""
        params = self.env["ir.config_parameter"].sudo()
        key = (params.get_param(PARAM_V7_KEY) or "").strip()
        dkey = (params.get_param(PARAM_V7_DUBIZZLE_KEY) or "").strip() or key
        return {portal: k for portal, k in (("bayut", key), ("dubizzle", dkey)) if k}

    # ------------------------------------------------------------------ v1 off switch (central)
    @api.model
    def _bayut_request(self, method, url, token, params=None, json_body=None, timeout=30):
        if str(url or "").startswith(BAYUT_API_BASE) and self._bayut_v1_off():
            return False, 0, {"message": _("Bayut v1 API is switched off in Settings "
                                           "(\"Switch off Bayut v1 API\").")}
        return super()._bayut_request(method, url, token, params=params, json_body=json_body, timeout=timeout)

    @api.model
    def cron_sync_listings(self):
        if self._bayut_v1_off():
            # Listings are managed manually in Profolio; nothing to log every 15 minutes
            return {"status": "skipped", "listings_synced": 0,
                    "message": _("Listing sync is off: Bayut v1 API is switched off in Settings.")}
        return super().cron_sync_listings()

    # ------------------------------------------------------------------ throttle + lock
    @api.model
    def _v7_try_lock(self):
        self.env.cr.execute("SELECT pg_try_advisory_xact_lock(%s)", [V7_LOCK_KEY])
        return bool(self.env.cr.fetchone()[0])

    @api.model
    def _v7_throttle(self):
        """Wait so that at most V7_MAX_PER_MIN v7 requests happen in any 60 seconds.
        The request times are kept in a parameter, so runs that follow each other share them
        (runs never overlap: see _v7_try_lock)."""
        try:
            times = [float(t) for t in json.loads(self._get_connector().sudo().v7_request_times or "[]")]
        except (ValueError, TypeError):
            times = []
        now = time.time()
        times = [t for t in times if now - t < 60]
        if len(times) >= V7_MAX_PER_MIN:
            wait = 60.5 - (now - min(times))
            if wait > 0:
                _logger.info("Bayut v7: %d requests in the last minute, waiting %.1fs", len(times), wait)
                time.sleep(wait)
            now = time.time()
            times = [t for t in times if now - t < 60]
        times.append(now)
        self._v7_state_write({"v7_request_times": json.dumps(times)})

    @api.model
    def _v7_get(self, portal, key, query):
        """One throttled v7 GET -> (ok, status, items list, error text)."""
        self._v7_throttle()
        ok, status, body = self._bayut_request("GET", V7_ENDPOINTS[portal], key, params=query, timeout=60)
        if not ok:
            return False, status, [], self._bayut_error_text(status, body)
        if isinstance(body, list):
            items = body
        elif isinstance(body, dict) and isinstance(body.get("data"), list):
            items = body["data"]
        elif isinstance(body, dict) and not body:
            items = []          # 200/204 without content = nothing new
        else:
            return False, status, [], _("unexpected answer: %s", str(body)[:200])
        return True, status, [i for i in items if isinstance(i, dict)], ""

    @staticmethod
    def _v7_query(kind, target, since):
        query = {"type": kind, "timestamp": since}
        if target:
            query.update(target=target, is_trulead=1)
        return query

    @api.model
    def _v7_item_id(self, item):
        raw = item.get("lead_id") or ""
        if not raw and item.get("call_log_id") not in (None, ""):
            raw = f"calllog-{item['call_log_id']}"
        return self._normalize_lead_id(raw).lower()

    @staticmethod
    def _v7_item_time(item):
        return str(item.get("date_time") or item.get("call_time")
                   or f"{item.get('date') or ''} {item.get('time') or ''}").strip()

    # ------------------------------------------------------------------ lead pull
    @api.model
    def _pull_leads_v7(self, connector, sync_start, date_from, date_to, trigger):
        """v7 body of cron_sync_leads: same result shape as _pull_leads (v1)."""
        keys = self._v7_keys()
        last_pulls = self._v7_last_pulls()
        if not self._v7_try_lock():
            msg = _("Lead pull (v7) skipped: another Bayut v7 run is in progress. It will run next time.")
            return {"status": "success", "leads_created": 0, "message": msg,
                    "log": {"status": "success", "message": msg, "no_change": True}}

        run_start = _dubai_now()
        until = None
        if date_from:
            date_from = fields.Date.to_date(date_from)
            date_to = fields.Date.to_date(date_to) if date_to else run_start.date()
            if date_from > date_to:
                msg = _("Lead pull not run: start date %(frm)s is after end date %(to)s.", frm=date_from, to=date_to)
                return {"status": "error", "leads_created": 0, "message": msg,
                        "log": {"status": "error", "message": msg}}
            until = datetime.combine(date_to + timedelta(days=1), datetime.min.time()).strftime(DTF)

        totals = {"created": 0, "attached": 0, "skipped": 0, "failed": 0, "ignored": 0}
        fetched, out_calls, errors, lead_errors, per_query = 0, 0, [], [], []
        bayut_ids = {}
        since_by_portal = {}
        for portal, key in keys.items():
            if date_from:
                since = datetime.combine(date_from, datetime.min.time()).strftime(DTF)
            else:
                last = last_pulls.get(portal)
                try:
                    since_dt = datetime.strptime(last, DTF) - V7_OVERLAP if last else run_start - V7_FIRST_LOOKBACK
                except ValueError:
                    since_dt = run_start - V7_FIRST_LOOKBACK
                since = since_dt.strftime(DTF)
            since_by_portal[portal] = since
            portal_errors = []
            for kind, target in V7_QUERIES[portal]:
                label = f"{portal} {kind}{'/' + target if target else ''}"
                ok, status, items, err = self._v7_get(portal, key, self._v7_query(kind, target, since))
                if not ok:
                    portal_errors.append(f"{label}: {err}")
                    continue
                batch = []
                for it in items:
                    if until and self._v7_item_time(it) and self._v7_item_time(it) >= until:
                        continue        # after the requested period
                    if kind == "call_logs" and (it.get("call_type") or "in").lower() != "in":
                        out_calls += 1
                        continue        # outgoing call = agent calling back, not a new enquiry
                    lid = self._v7_item_id(it)
                    if lid and lid in bayut_ids:
                        continue
                    if lid:
                        bayut_ids[lid] = "call" if kind == "call_logs" else kind
                    batch.append({**it, "_v7": {"portal": portal, "kind": kind, "target": target}})
                per_query.append(f"{label} {len(batch)}")
                fetched += len(batch)
                if batch:
                    res = self._process_incoming_leads_payload(batch, source="pull", portal=portal, write_log=False)
                    for k, v in res.get("counts", {}).items():
                        totals[k] = totals.get(k, 0) + v
                    lead_errors += res.get("errors", [])
            errors += portal_errors
            if not portal_errors and not date_from:
                last_pulls[portal] = run_start.strftime(DTF)
                self._v7_state_write({"v7_last_pull": json.dumps(last_pulls)})

        if not keys:
            msg = _("Lead pull (v7) not run: no Bayut v7 Pull API key in Settings.")
            return {"status": "error", "leads_created": 0, "message": msg, "log": {"status": "error", "message": msg}}

        ok_run = not errors
        if ok_run:
            connector.sudo().with_context(skip_param_sync=True).write({"last_sync": sync_start})
        since_txt = ", ".join(f"{p} since {s}" for p, s in since_by_portal.items())
        msg = _(
            "Lead pull v7 (%(since)s, Dubai time%(until)s): %(fetched)d received, %(created)d new lead(s) created, "
            "%(attached)d added to existing leads, %(skipped)d already in Odoo, %(failed)d failed.",
            since=since_txt, until=_(", until %s", until) if until else "", fetched=fetched, **totals,
        )
        if totals.get("ignored"):
            msg = f"{msg} " + _("%d ignored: no name, phone or email.", totals["ignored"])
        if out_calls:
            msg = f"{msg} " + _("%d outgoing call log(s) skipped.", out_calls)
        msg = f"{msg}\n" + _("Per query: %s", " | ".join(per_query) or "-")
        if errors:
            msg = f"{msg}\n" + _("Bayut API errors: %s", " | ".join(errors))
        if lead_errors:
            msg = f"{msg}\n" + _("Failed leads: %s", " | ".join(lead_errors[:10]))
        if trigger == "range" and ok_run:
            msg = f"{msg}\n\n" + self._reconcile_period(date_from, date_to, bayut_ids)
        status = "success" if ok_run and not totals["failed"] else "error"
        return {
            "status": "success" if ok_run else "error",
            "leads_created": totals["created"],
            "message": msg,
            "log": {"status": status, "leads_created": totals["created"], "message": msg,
                    "no_change": status == "success" and not (totals["created"] or totals["attached"])},
        }

    def _pull_leads(self, connector, sync_start, date_from, date_to, trigger):
        """v7 when a v7 key is set; else v1 unless it is switched off."""
        if self._v7_keys():
            return self._pull_leads_v7(connector, sync_start, date_from, date_to, trigger)
        if self._bayut_v1_off():
            msg = _("Lead pull not run: no Bayut v7 Pull API key in Settings and the v1 API is switched off.")
            return {"status": "error", "leads_created": 0, "message": msg, "log": {"status": "error", "message": msg}}
        return super()._pull_leads(connector, sync_start, date_from, date_to, trigger)

    # ------------------------------------------------------------------ WhatsApp status (5-min check)
    @api.model
    def _bayut_sync_delivery_status(self, days=V7_STATUS_DAYS):
        if self._v7_keys():
            return self._v7_sync_delivery_status(days)
        if self._bayut_v1_off():
            return {"updated": 0, "errors": []}
        return super()._bayut_sync_delivery_status(days)

    @api.model
    def _v7_sync_delivery_status(self, days=V7_STATUS_DAYS):
        """Re-read WhatsApp TruLeads that still wait for contact (last `days` days) and apply their
        delivery_notifications. Only the (portal, target) pairs that have such leads are asked."""
        Lead = self.env["crm.lead"].sudo()
        pending = Lead.search([
            ("bayut_lead_id", "!=", False), ("bayut_lead_type", "=ilike", "whatsapp"),
            ("bayut_first_contact_at", "=", False),
            ("bayut_delivery_status", "!=", "agent_contacted_lead"),
            ("create_date", ">=", fields.Datetime.now() - timedelta(days=days)),
        ])
        keys = self._v7_keys()
        if not pending or not keys:
            return {"updated": 0, "errors": []}
        if not self._v7_try_lock():
            return {"updated": 0, "errors": []}     # a pull is running; it applies statuses too
        groups = {}
        for lead in pending:
            portal = lead.bayut_portal or "bayut"
            targets = [lead.bayut_target] if lead.bayut_target in ("listing", "agent", "agency") \
                else ["listing", "agent", "agency"]
            start = (lead.bayut_received_at or lead.create_date) + BAYUT_LOCAL_UTC_OFFSET - timedelta(minutes=1)
            for target in targets:
                groups[(portal, target)] = min(groups.get((portal, target), start), start)
        by_id = {(l.bayut_lead_id or "").lower(): l for l in pending}
        updated, errors = 0, []
        for (portal, target), start in sorted(groups.items()):
            if portal not in keys:
                continue
            ok, status, items, err = self._v7_get(
                portal, keys[portal], self._v7_query("whatsapp", target, start.strftime(DTF)))
            if not ok:
                errors.append(f"{portal} whatsapp/{target}: {err}")
                continue
            for it in items:
                lead = by_id.get(self._v7_item_id(it))
                notes = it.get("delivery_notifications")
                if lead and isinstance(notes, list) and notes:
                    with self.env.cr.savepoint():
                        if lead._bayut_apply_delivery(notes):
                            updated += 1
        if errors:
            raise UserError(_("Bayut WhatsApp status sync (v7) failed: %s", " | ".join(errors)))
        return {"updated": updated, "errors": []}

    # ------------------------------------------------------------------ v7 lead -> our flat dict
    @api.model
    def _parse_lead(self, raw_lead, portal=None):
        if isinstance(raw_lead, dict) and (
                "_v7" in raw_lead or "call_log_id" in raw_lead
                or (raw_lead.get("lead_id") and ("inquirer_details" in raw_lead or "story_details" in raw_lead))):
            return self._parse_v7_lead(raw_lead, portal=portal)
        return super()._parse_lead(raw_lead, portal=portal)

    @api.model
    def _parse_v7_lead(self, item, portal=None):
        """Normalize one v7 record (WhatsApp / email TruLead, call log or story lead) to the
        same dict as _parse_pull_lead, so routing, de-duplication and alerts stay identical."""
        s = self._str

        def sub(obj, key):
            val = obj.get(key) if isinstance(obj, dict) else None
            return val if isinstance(val, dict) else {}

        meta = item.get("_v7") or {}
        kind = meta.get("kind") or ("call_logs" if "call_log_id" in item
                                    else "story_leads" if "story_details" in item else "")
        source = s(item.get("source")).lower()
        portal = meta.get("portal") or (source if source in ("bayut", "dubizzle") else (portal or "bayut"))
        inquirer = sub(item, "inquirer_details")
        agent = sub(item, "agent_details")
        story = sub(item, "story_details")
        listing = sub(item, "listing_details") or sub(story, "listing_details")
        delivery = item.get("delivery_notifications")

        if kind == "call_logs":
            raw_id = s(item.get("lead_id")) or (
                f"calllog-{item['call_log_id']}" if item.get("call_log_id") not in (None, "") else "")
            phone = s(item.get("caller_number"))
            info = {
                "status": s(item.get("call_status")),
                "pickup": s(item.get("call_pickup_time")),
                "duration": s(item.get("call_connected_duration")) or None,
                "total_duration": s(item.get("call_total_duration")) or None,
                "proxy_number": s(item.get("proxy_number")),
                "recording_url": s(item.get("call_recordingurl")),
                "callback": "",
                "callback_recording_url": "",
            }
            return {
                "bayut_lead_id": self._normalize_lead_id(raw_id),
                "portal": portal,
                "lead_type": "call",
                "target": "call",
                "client_name": "",
                "email": "",
                "phone": self._format_phone(phone) if phone else "",
                "message": _("Call from %(loc)s (%(status)s)", loc=s(item.get("caller_location")) or "?",
                             status=s(item.get("call_status")) or "?"),
                "property_ref": s(item.get("listing_reference")) or "N/A",
                "listing_url": "",
                "bayut_listing_external_id": "",
                "contact_link": "",
                "intent": "",
                "enquirer_type": "",
                "agent_name": "",
                "agent_email": "",
                "agent_phone": s(item.get("receiver_number")),
                "call_info": info,
                "delivery": [],
                "created_at": self._v7_item_time(item),
            }

        raw_id = s(item.get("lead_id"))
        channel = raw_id.split("|", 1)[0].lower() if "|" in raw_id else kind
        lead_type = "story" if kind == "story_leads" else (
            "call" if channel == "phone" else (channel if channel in ("whatsapp", "email") else kind or "email"))
        phone = s(inquirer.get("cell"))
        return {
            "bayut_lead_id": self._normalize_lead_id(raw_id),
            "portal": portal,
            "lead_type": lead_type,
            "target": meta.get("target") or ("story" if kind == "story_leads" else ""),
            "client_name": s(inquirer.get("name")),
            "email": s(inquirer.get("email")),
            "phone": self._format_phone(phone) if phone else "",
            "message": s(inquirer.get("message")),
            "property_ref": s(listing.get("listing_reference")) or "N/A",
            "listing_url": s(listing.get("listing_url")),
            "bayut_listing_external_id": s(listing.get("listing_id")),
            "contact_link": "",
            "intent": s(item.get("visitor_intent")),
            "enquirer_type": "",
            "agent_name": s(agent.get("name")),
            "agent_email": s(agent.get("email")),
            "agent_phone": "",
            "call_info": {},
            "delivery": delivery if isinstance(delivery, list) else [],
            "created_at": self._v7_item_time(item),
        }

    # ------------------------------------------------------------------ connection test
    @api.model
    def test_api_connection(self):
        keys = self._v7_keys()
        if self._bayut_v1_off() and not keys:
            raise UserError(_("Nothing to test: the v1 API is switched off and there is no v7 Pull API key."))
        res = {"success": True, "message": ""}
        if not self._bayut_v1_off():
            res = super().test_api_connection()
        if not keys:
            return res
        connector = self._get_connector()
        since = (_dubai_now() - timedelta(days=1)).strftime(DTF)
        lines, ok_all = [], True
        if self._v7_try_lock():
            for portal, key in keys.items():
                ok, status, items, err = self._v7_get(portal, key, self._v7_query("whatsapp", "listing", since))
                ok_all &= ok
                lines.append(_("%(portal)s v7: OK (HTTP %(status)s, %(n)d WhatsApp listing lead(s) in the last 24 h)",
                               portal=portal, status=status, n=len(items)) if ok
                             else _("%(portal)s v7: FAILED - %(err)s", portal=portal, err=err))
        else:
            ok_all, lines = False, [_("v7 not tested: another Bayut v7 run is in progress, try again in a minute.")]
        v7_msg = " ".join(lines)
        self.env["bayut.sync.log"]._log({
            "connector_id": connector.id, "sync_type": "test",
            "status": "success" if ok_all else "error", "message": v7_msg,
        }, independent=not ok_all)
        return {"success": res.get("success", True) and ok_all,
                "message": " ".join(m for m in (res.get("message"), v7_msg) if m)}
