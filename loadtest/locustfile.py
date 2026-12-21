from locust import HttpUser, between, task


import os
import requests
from locust import events


@events.test_start.add_listener
def authenticate(environment, **kwargs):
    if os.getenv("LOAD_FIXTURE") == "yes" and environment.host == "http://api:8000":
        response = requests.post(environment.host + "/api/v1/auth/login",
                                 json={"username": "benchmark", "password": "fixture-only"}, timeout=20)
        response.raise_for_status()
        environment.token = response.json()["access_token"]
    else:
        environment.token = os.environ["LOAD_TOKEN"]


class RocketStormUser(HttpUser):
    wait_time = between(0.5, 1.5)

    def on_start(self):
        self.client.headers["Authorization"] = "Bearer " + self.environment.token

    @task(4)
    def get_launches(self):
        self.client.get("/api/v1/launches?limit=20", name="/api/v1/launches")

    @task(3)
    def get_weather_summary(self):
        self.client.get("/api/v1/analytics/weather-summary", name="/api/v1/analytics/weather-summary")

    @task(2)
    def get_wind_risk(self):
        self.client.get("/api/v1/analytics/wind-risk", name="/api/v1/analytics/wind-risk")

    @task(2)
    def get_by_location(self):
        self.client.get("/api/v1/analytics/by-location", name="/api/v1/analytics/by-location")

    @task(1)
    def get_health(self):
        self.client.get("/health", name="/health")
