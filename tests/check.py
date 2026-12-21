"""Integration checks against a temporary Compose project only."""
import os
import sys
import time
import unittest
from uuid import uuid4

import httpx
import psycopg

assert os.environ["LL2_BASE_URL"] == "http://source:9999"
ROOT = "http://localhost:8000"
ADMIN = {"username": "manager", "password": "test-only"}


class API(unittest.TestCase):
    def setUp(self):
        self.client = httpx.Client(base_url=ROOT+"/api/v1/", timeout=15)
        self.addCleanup(self.client.close)
        self.token = None
        self.token = self.req("auth/login", body=ADMIN)["access_token"]

    def req(self, path, status=200, body=None, method=None, token=None):
        auth = self.token if token is None else token
        headers = {"Authorization": "Bearer " + auth} if auth else {}
        r = self.client.request(method or ("POST" if body is not None else "GET"),
                                path, headers=headers, json=body)
        self.assertEqual(r.status_code, status, (path, r.text[:120] if not r.is_success else ""))
        self.assertIn("x-request-id", r.headers)
        if status == 204:
            return
        if status >= 400:
            self.assertEqual(r.json()["error"]["request_id"], r.headers["x-request-id"])
        return r.json()

    def create(self):
        return self.req("auth/register", 201, dict(ADMIN, username=uuid4().hex), token="")

    def run_feed(self, source, expected="success"):
        prefix = f"etl/{source}/"
        uid = self.req(prefix+"run", 202, {})["run_id"]
        for _ in range(100):
            row = self.req(prefix+"results")["latest"]
            if row["id"] == uid and row["status"] not in ("queued","running"):
                self.assertEqual(row["status"], expected, row)
                return row
            time.sleep(.25)
        self.fail("Import still running")

    def test_docs(self):
        self.assertIn("/api/v1/etl/{source}/run",self.req(ROOT+"/openapi.json")["paths"])

    def test_dashboard(self):
        for route in ["weather-summary","wind-risk","by-location","reasons-breakdown","orbits-breakdown","trends"]:
            with self.subTest(route=route):
                self.assertIsInstance(self.req("analytics/"+route), dict)
        self.req("launches?limit=0", 400)
        self.req("launches/99999", 404)


class Empty(API):
    @classmethod
    def setUpClass(cls):
        from accounts import create_user, Registration
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            create_user(conn, Registration(**ADMIN, role="admin"))

    def test_startup(self):
        self.assertEqual(self.req(ROOT+"/health")["database"], "reachable")
        self.assertEqual(self.req("launches")["items"], [])
        self.assertIn("labLaunch", self.client.get("http://web/").text)
        for name in ["app.js","hangar.js","globe-lab.js","globe-analytics.js",
                     "styles.css","countries.json","earth-lab.jpg","i18n.js"]:
            self.assertEqual(self.client.get("http://web/"+name).status_code, 200)


class Imported(API):
    def test_weather(self):
        rows = self.req("launches?has_weather=true")["items"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(self.req(f"launches/{rows[0]['id']}")["wind_speed_10m"], 15)
        self.assertEqual(self.req("analytics/weather-summary")["launches_with_weather"], 2)

    def test_locations(self):
        self.assertEqual(self.req("analytics/by-location")["items"][0]["launches_count"], 2)
        self.assertEqual(self.req("analytics/trends")["items"][0]["wind"], 15)

    def test_period(self):
        self.req("launches?start=2026-02-01&end=2026-01-01",400)
        self.assertEqual(self.req("analytics/weather-summary?end=2001-01-01")["total_launches"],0)
        self.assertEqual(self.req("launches?site=other")["count"],0)

    def test_guest_dashboard(self):
        rows = self.req("public/launches?limit=1", token="")["items"]
        self.assertEqual(len(rows), 1)
        self.assertNotIn("source_endpoint", rows[0])
        for route in ("weather-summary", "wind-risk", "by-location", "orbits-breakdown", "trends"):
            self.req("public/analytics/" + route, token="")
        self.req("public/launches?limit=201", 400, token="")
        self.req("public/analytics/trends?start=2026-03-01&end=2025-01-01", 400, token="")
        for path in ("auth/me", "users", "admin/usage", "etl/weather/history"):
            self.req(path, 401, token="")
        self.req("etl/weather/run", 401, {}, token="")

    def test_access(self):
        self.req("launches",401,token="")
        self.req("analytics/trends",401,token="")
        token = self.create()["access_token"]
        for path in ["users","admin/usage","etl/weather/history"]:
            self.req(path,403,token=token)
        self.req("etl/weather/run",403,{},token=token)
        self.req("auth/register",403,dict(ADMIN,role="admin"),token=token)

    def test_login(self):
        a = self.req("auth/login",401,dict(ADMIN,password="wrong-pass"))
        b = self.req("auth/login",401,dict(ADMIN,username="missing"))
        self.assertEqual(a["error"]["message"],b["error"]["message"])

    def test_session(self):
        pair = self.create()
        body = {"refresh_token":pair["refresh_token"]}
        new = self.req("auth/refresh",body=body)
        self.req("auth/refresh",401,body)
        self.req("auth/me",401,token=pair["access_token"])
        self.req("auth/me",token=new["access_token"])
        self.req("auth/logout",204,{"refresh_token":new["refresh_token"]})
        self.req("auth/me",401,token=new["access_token"])

    def test_profile(self):
        pair = self.create()
        path = "users/"+str(pair["user"]["id"])
        self.req(path,403,token=self.create()["access_token"])
        self.req(path,400,{"role":"admin"},"PUT",pair["access_token"])
        self.req(path,200,{"preferred_location":"Sample"},"PUT",pair["access_token"])
        self.assertEqual(self.req(path)["preferred_location"],"Sample")
        self.req(path,204,method="DELETE",token=pair["access_token"])
        self.req(path,404)
        self.req("auth/me",401,token=pair["access_token"])

    def test_role(self):
        row = self.req("users",201,dict(ADMIN,username=uuid4().hex))
        path = f"users/{row['id']}"
        self.req(path+"/role",200,{"role":"admin"},"PUT")
        self.assertEqual(self.req(path)["role"],"admin")
        self.assertEqual(len(self.req("users?limit=1&role=admin")["items"]),1)
        self.req(path,204,method="DELETE")

    def test_last_admin(self):
        self.req("users/1",409,method="DELETE")
        self.req("users/1/role",409,{"role":"user"},"PUT")

    def test_usage(self):
        data = self.req("admin/usage")
        self.assertTrue(data["routes"])
        self.assertTrue(data["users"])

    def test_cors(self):
        path = ROOT+"/health"
        for origin, permitted in [("http://localhost:8081",True),("http://unknown.invalid",False)]:
            r = self.client.get(path,headers={"Origin":origin})
            self.assertEqual("access-control-allow-origin" in r.headers,permitted)

    def test_repeat_import(self):
        self.assertEqual(self.run_feed("launches")["launches_upserted"],1)
        self.assertEqual(self.run_feed("weather")["weather_upserted"],2)
        self.assertEqual(len(self.req("etl/weather/history?limit=1&page=2")["items"]),1)
        self.assertEqual(self.req("launches")["count"],2)


class Failure(API):
    def test_outage(self):
        before = self.req("launches")["items"]
        row = self.run_feed("launches","failed")
        self.assertIn("503",row["error_message"])
        health = self.req(ROOT+"/health")
        self.assertEqual(health["status"],"degraded")
        self.assertIsNotNone(health["sources"]["launches"]["age_seconds"])
        self.assertEqual(before,self.req("launches")["items"])
        print("Stored rows:",len(before),"Health:",health,flush=True)


if __name__ == "__main__":
    sys.path.insert(0,"/app")
    suite = {"empty": Empty,"imported": Imported,"failure": Failure}[sys.argv[1]]
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(suite))
    sys.exit(not result.wasSuccessful())
