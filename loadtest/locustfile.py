from locust import HttpUser, between, task


class RocketStormUser(HttpUser):
    wait_time = between(0.5, 1.5)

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
