"""Runs inside the test API container on a private Compose network."""
import sys
import time
import unittest

import httpx


class API(unittest.TestCase):
    def setUp(self):
        self.client = httpx.Client(base_url="http://localhost:8000/api/v1/", timeout=10)
        self.addCleanup(self.client.close)

    def request(self, path, status=200, token=None, body=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        response = self.client.request("POST" if body is not None else "GET",
                                       path, headers=headers, json=body)
        self.assertEqual(response.status_code, status, path)
        return response.json()

    def test_dashboard(self):
        for route in ["weather-summary", "wind-risk", "by-location",
                      "reasons-breakdown", "orbits-breakdown"]:
            with self.subTest(route=route):
                self.assertIsInstance(self.request("analytics/" + route), dict)
        self.request("launches?limit=0", 422)
        self.request("launches/99999", 404)


class Empty(API):
    def test_startup(self):
        self.assertEqual(self.request("http://localhost:8000/health")["database"], "reachable")
        self.assertEqual(self.request("launches")["items"], [])
        self.assertIn("labLaunch", self.client.get("http://web/").text)
        for name in ["app.js", "hangar.js", "globe-lab.js", "globe-analytics.js",
                     "styles.css", "countries.json", "earth-lab.jpg", "i18n.js"]:
            self.assertEqual(self.client.get("http://web/" + name).status_code, 200)


class Imported(API):
    def test_data(self):
        rows = self.request("launches?has_weather=true")["items"]
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["external_id"] for row in rows}, {"upcoming", "previous"})
        self.assertEqual(self.request(f"launches/{rows[0]['id']}")["wind_speed_10m"], 15)
        self.assertEqual(self.request("analytics/weather-summary")["launches_with_weather"], 2)

    def test_admin_cycle(self):
        logs, trigger = "admin/etl/runs", "admin/etl/run"
        self.request(logs, 401)
        admin = {"username": "manager", "password": "test-only", "role": "admin"}
        self.request("auth/register", 201, body=admin)
        self.request("auth/register", 401, body=dict(admin, username="extra"))
        user = self.request("auth/register", 201, body=dict(admin, username="viewer", role="user"))
        self.request(logs, 403, user["access_token"])
        self.request(trigger, 403, user["access_token"], {})
        self.request("auth/login", 401, body=dict(admin, password="wrong"))
        token = self.request("auth/login", body=admin)["access_token"]
        self.assertEqual(self.request("auth/me", token=token)["user"]["role"], "admin")
        first = self.request(logs, token=token)["items"][0]
        self.assertEqual(first["status"], "success")
        self.request(trigger, 202, token, {})
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            run = self.request(logs, token=token)["items"][0]
            if run["id"] > first["id"] and run["status"] != "running":
                break
            time.sleep(.25)
        else:
            self.fail("ETL did not finish")
        self.assertEqual(run["status"], "success")
        self.assertEqual(run["weather_upserted"], 2)
        self.assertEqual(len(self.request("launches")["items"]), 2)


if __name__ == "__main__":
    suite = {"empty": Empty, "imported": Imported}[sys.argv[1]]
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(suite))
    sys.exit(not result.wasSuccessful())
