from decimal import Decimal
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from extractcheck.fixtures import make_fixture, make_invoice


class ReviewWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        cls.host = f"http://127.0.0.1:{port}"
        env = {**os.environ, "EXTRACTCHECK_DB": f"{temporary.name}/reviews.sqlite3"}
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "extractcheck.web:app", "--port", str(port), "--log-level", "warning"],
            env=env,
        )

        def stop():
            process.terminate()
            process.wait(timeout=10)

        cls.addClassCleanup(stop)
        for _ in range(100):
            try:
                if cls.request("/api/reviews")[0] == 200:
                    return
            except URLError:
                time.sleep(.05)
        raise RuntimeError("Review server did not start")

    @classmethod
    def request(cls, path, data=None):
        headers = {}
        if isinstance(data, dict):
            data = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        if isinstance(data, bytes) and not headers:
            headers["Content-Type"] = "application/pdf"
        try:
            response = urlopen(Request(cls.host + path, data=data, headers=headers), timeout=30)
        except HTTPError as error:
            response = error
        with response:
            raw = response.read()
            return response.status, json.loads(raw) if response.headers.get_content_type() == "application/json" else raw

    def test_scanned_evidence_correction_and_atomic_audit(self):
        fixture = make_fixture(7710, 3, scanned=True, inconsistent=True)
        self.assertEqual(fixture.pdf, make_fixture(7710, 3, scanned=True, inconsistent=True).pdf)
        status, review = self.request("/api/reviews", fixture.pdf)
        self.assertEqual(status, 200)
        self.assertEqual(review["state"], "pending")
        self.assertTrue(review["draft"]["fields"])
        for evidence in review["draft"]["fields"].values():
            self.assertEqual(evidence["page"], 1)
            self.assertTrue(all(0 <= coordinate <= 1 for coordinate in evidence["box"]))
        path = "/api/reviews/" + review["id"]
        self.assertEqual(self.request("/api/reviews", fixture.pdf)[1]["id"], review["id"])
        self.assertEqual(self.request(path + "/page/1")[1][:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(self.request(path + "/export")[0], 409)
        decision = {"version": 1, "decision": "approved", "fields": {k: str(v) for k, v in fixture.expected.items()},
                    "reason": "Verified quantity and unit rate"}
        self.assertEqual(self.request(path + "/decision", decision)[0], 422)
        decision["fields"]["total"] = f'{float(fixture.expected["total"]) - 7.25:.2f}'
        status, updated = self.request(path + "/decision", decision)
        self.assertEqual(status, 200)
        self.assertEqual(updated["version"], 2)
        self.assertEqual(len(updated["audit"]), 1)
        self.assertEqual(updated["audit"][0]["changes"]["total"]["to"], decision["fields"]["total"])
        self.assertEqual(self.request(path + "/decision", decision)[0], 409)
        self.assertEqual(self.request(path + "/export")[1]["fields"], updated["corrected"])

    def test_shipping_invoice_flags_independent_failures_and_exports_corrected_values(self):
        for fault, tag in (("line", "Line 1 amount"), ("document", "Document total")):
            with self.subTest(fault=fault):
                fixture = make_invoice(20261, 0, scanned=True, fault=fault)
                status, review = self.request("/api/reviews", fixture.pdf)
                self.assertEqual(status, 200)
                self.assertEqual(review["draft"]["document_type"], "Shipping invoice")
                self.assertEqual(set(review["draft"]["required_fields"]), set(fixture.expected))
                validation = [flag["message"] for flag in review["draft"]["findings"]
                              if flag["kind"] == "validation"]
                self.assertEqual(len(validation), 1)
                self.assertTrue(validation[0].startswith(tag), validation)
                self.assertEqual(self.request(f'/api/reviews/{review["id"]}/page/1')[0], 200)

        status, review = self.request("/api/example", b"")
        self.assertEqual(status, 200)
        draft = review["draft"]
        self.assertIsNone(draft["fields"]["quantity"]["value"])
        self.assertIn("?", draft["fields"]["quantity"]["source"])
        self.assertTrue(any(flag["kind"] == "uncertain" and flag["field"] == "quantity"
                            for flag in draft["findings"]))
        fixed = {key: str(value) for key, value in
                 make_invoice(7710, 3, scanned=True, fault="both", ambiguous=True).expected.items()}
        path = f'/api/reviews/{review["id"]}'
        data = {"version": 1, "decision": "approved", "fields": fixed, "reason": "Checked quantities and freight"}
        self.assertEqual(self.request(path + "/decision", data)[0], 422)
        fixed["line_total"] = f'{Decimal(fixed["rate"]) * int(fixed["quantity"]):.2f}'
        fixed["total"] = f'{sum(Decimal(fixed[key]) for key in ("line_total", "line_total_2", "freight")):.2f}'
        self.assertEqual(self.request(path + "/decision", data)[0], 200)
        status, exported = self.request(path + "/export")
        self.assertEqual(status, 200)
        self.assertEqual(exported["fields"]["total"], fixed["total"])
        self.assertEqual(exported["audit"][0]["changes"]["quantity"], {"from": None, "to": 20})

    def test_rejects_non_pdf(self):
        self.assertEqual(self.request("/api/reviews", b"invalid")[0], 422)
