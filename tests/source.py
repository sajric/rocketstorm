"""Local upstream responses for the disposable Compose project."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer


class Source(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/weather"):
            body = {"hourly": {
                "time": ["2026-01-01T10:00"], "wind_speed_10m": [15],
                "temperature_2m": [20], "wind_gusts_10m": [22],
                "precipitation": [0], "cloud_cover": [15],
            }}
        elif self.path.startswith(("/launch/upcoming/", "/launch/previous/")):
            kind = self.path.split("/")[2]
            body = {"results": [{
                "id": kind, "name": "Sample " + kind, "net": "2026-01-01T10:00:00Z",
                "pad": {"latitude": 39, "longitude": 1, "location": {"name": "Sample"}},
            }], "next": None}
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())


HTTPServer(("0.0.0.0", 9999), Source).serve_forever()
