import html
import json
import datetime as dt
import tempfile
import urllib.error
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from scripts import refresh_alerts as updater


CAP = """<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
  <identifier>es-test-001</identifier>
  <sender>alertas@defesacivil.gov.br</sender>
  <sent>2026-11-27T12:00:00-03:00</sent>
  <status>Actual</status>
  <msgType>Alert</msgType>
  <scope>Public</scope>
  <info>
    <category>Met</category>
    <event>Chuvas intensas</event>
    <urgency>Immediate</urgency>
    <severity>Moderate</severity>
    <certainty>Likely</certainty>
    <senderName>Defesa Civil</senderName>
    <effective>2026-11-27T12:00:00-03:00</effective>
    <onset>2026-11-27T12:15:00-03:00</onset>
    <expires>2026-11-27T18:00:00-03:00</expires>
    <area>
      <areaDesc>Cariacica/ES</areaDesc>
      <polygon>-20.3,-40.5 -20.2,-40.5 -20.2,-40.3 -20.3,-40.3 -20.3,-40.5</polygon>
      <geocode><valueName>State</valueName><value>ES</value></geocode>
    </area>
  </info>
</alert>"""


class RefreshAlertsTests(unittest.TestCase):
    def test_parses_cap_metadata_and_validity(self):
        node = ET.fromstring(CAP)
        alert = updater.parse_cap_alert(node, "defesacivil")
        self.assertEqual(alert["event"], "Chuvas intensas")
        self.assertEqual(alert["sender"], "Defesa Civil")
        self.assertEqual(alert["severity"], "Moderate")
        self.assertEqual(alert["areas"][0]["description"], "Cariacica/ES")
        self.assertEqual(alert["areas"][0]["geocodes"][0]["value"], "ES")
        self.assertEqual(len(alert["areas"][0]["polygons"][0]), 5)

    def test_extracts_cap_from_atom_content(self):
        feed = (
            '<feed xmlns="http://www.w3.org/2005/Atom"><entry><content type="application/xml">'
            + html.escape(CAP, quote=False)
            + "</content></entry></feed>"
        )
        alerts = updater.extract_cap_alerts(feed)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(updater.parse_cap_alert(alerts[0], "defesacivil")["id"], "es-test-001")

    def test_accepts_only_official_inmet_detail_links(self):
        feed = """<rss version="2.0"><channel>
          <item><link>https://apiprevmet3.inmet.gov.br/avisos/rss/56507</link></item>
          <item><link>https://example.invalid/avisos/rss/56508</link></item>
        </channel></rss>"""
        self.assertEqual(
            updater.matching_feed_links(feed),
            ["https://apiprevmet3.inmet.gov.br/avisos/rss/56507"],
        )

    def test_rejects_inmet_feed_with_unrecognized_notice_links(self):
        feed = """<rss version="2.0"><channel>
          <item><link>https://example.invalid/not-an-official-notice</link></item>
        </channel></rss>"""
        with self.assertRaisesRegex(ValueError, "nenhum link CAP reconhecido"):
            updater.matching_feed_links(feed)

    def test_rejects_idap_entries_without_readable_cap_alerts(self):
        feed = '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>aviso</title></entry></feed>'
        with patch.object(updater, "fetch_text", return_value=feed):
            with self.assertRaisesRegex(ValueError, "nenhum aviso CAP legível"):
                updater.read_defesacivil(dt.datetime.now(dt.timezone.utc))

    def test_cancel_message_removes_referenced_alert(self):
        previous = updater.parse_cap_alert(ET.fromstring(CAP), "defesacivil")
        cancel_xml = CAP.replace("es-test-001", "es-cancel-001").replace(
            "<msgType>Alert</msgType>",
            "<msgType>Cancel</msgType><references>alertas@defesacivil.gov.br,es-test-001,2026-11-27T12:00:00-03:00</references>",
        )
        cancelled = updater.parse_cap_alert(ET.fromstring(cancel_xml), "defesacivil")
        self.assertEqual(updater.apply_cancellations([previous, cancelled]), [])

    def test_expired_and_non_actual_records_are_not_current(self):
        now = updater.parse_datetime("2026-11-27T16:00:00Z")
        alert = updater.parse_cap_alert(ET.fromstring(CAP), "defesacivil")
        self.assertTrue(updater.is_current_actual(alert, now))
        alert["expires"] = "2026-11-27T15:00:00Z"
        self.assertFalse(updater.is_current_actual(alert, now))
        alert["expires"] = "2026-11-27T18:00:00Z"
        alert["status"] = "test"
        self.assertFalse(updater.is_current_actual(alert, now))
        alert["status"] = "actual"
        alert["scope"] = "private"
        self.assertFalse(updater.is_current_actual(alert, now))

    def test_rejects_doctype_in_feed_payload(self):
        with self.assertRaises(ValueError):
            updater.extract_cap_alerts('<!DOCTYPE alert [<!ENTITY x "bad">]><alert>&x;</alert>')

    def test_feed_failure_is_reported_not_as_no_alerts(self):
        def offline(_now):
            raise urllib.error.URLError("offline")

        alerts, source = updater.safe_read(
            "inmet", offline, dt.datetime.now(dt.timezone.utc)
        )
        self.assertEqual(alerts, [])
        self.assertEqual(source["status"], "error")
        self.assertIn("possível", source["message"].lower())

    def test_main_writes_source_errors_instead_of_a_false_empty_result(self):
        def offline(_now):
            raise urllib.error.URLError("offline")

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "alerts.json"
            with patch.object(updater, "OUTPUT", output), patch.object(updater, "read_inmet", offline), patch.object(updater, "read_defesacivil", offline):
                updater.main()
            payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(payload["alerts"], [])
        self.assertEqual(payload["sources"]["inmet"]["status"], "error")
        self.assertEqual(payload["sources"]["defesacivil"]["status"], "error")


    def test_main_preserves_last_valid_alert_for_up_to_two_hours(self):
        now = dt.datetime.now(dt.timezone.utc)
        checked = now.isoformat().replace("+00:00", "Z")
        sample = {
            "id": "saved-alert-1", "sourceId": "inmet", "severity": "Moderate",
            "expires": (now + dt.timedelta(hours=3)).isoformat().replace("+00:00", "Z"),
            "event": "Chuva intensa", "effective": (now - dt.timedelta(minutes=5)).isoformat().replace("+00:00", "Z"),
            "areas": [],
        }
        good = lambda _now: ([sample], {"status": "ok", "checkedAt": checked, "message": None})
        offline = lambda _now: (_ for _ in ()).throw(urllib.error.URLError("offline"))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "alerts.json"
            state = Path(directory) / ".alert-cache" / "alert_state.json"
            with patch.object(updater, "OUTPUT", output), patch.object(updater, "STATE", state), \
                 patch.object(updater, "read_inmet", good), patch.object(updater, "read_defesacivil", lambda _now: ([], {"status":"ok","checkedAt":checked,"message":None})):
                updater.main()
            with patch.object(updater, "OUTPUT", output), patch.object(updater, "STATE", state), \
                 patch.object(updater, "read_inmet", offline), patch.object(updater, "read_defesacivil", lambda _now: ([], {"status":"ok","checkedAt":checked,"message":None})):
                updater.main()
            payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(payload["sources"]["inmet"]["status"], "stale")
        self.assertTrue(payload["sources"]["inmet"]["retained"])
        self.assertEqual([a["id"] for a in payload["alerts"]], ["saved-alert-1"])

    def test_main_preserves_successful_empty_result_after_temporary_failure(self):
        checked = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
        good_empty = lambda _now: ([], {"status": "ok", "checkedAt": checked, "message": None})
        offline = lambda _now: (_ for _ in ()).throw(urllib.error.URLError("offline"))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "alerts.json"
            state = Path(directory) / ".alert-cache" / "alert_state.json"
            with patch.object(updater, "OUTPUT", output), patch.object(updater, "STATE", state), \
                 patch.object(updater, "read_inmet", good_empty), patch.object(updater, "read_defesacivil", good_empty):
                updater.main()
            with patch.object(updater, "OUTPUT", output), patch.object(updater, "STATE", state), \
                 patch.object(updater, "read_inmet", offline), patch.object(updater, "read_defesacivil", good_empty):
                updater.main()
            payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(payload["sources"]["inmet"]["status"], "stale")
        self.assertTrue(payload["sources"]["inmet"]["retained"])
        self.assertEqual(payload["alerts"], [])


if __name__ == "__main__":
    unittest.main()
