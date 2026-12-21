"""OpenAPI examples use fictional data. Never copy a real session into documentation."""
from fastapi.openapi.utils import get_openapi

user = {"id": 7, "username": "pilot", "role": "user", "preferred_location": "Sample",
        "created_at": "2026-01-02T10:00:00Z"}
pair = {"access_token": "<access>", "refresh_token": "<refresh>", "expires_in": 3600,
        "role": "user", "token_type": "bearer", "user": user}
launch = {"id": 1, "name": "Sample flight", "location_name": "Sample", "wind_speed_10m": 14}
run = {"id": 11, "source": "launches", "status": "success", "fetched": 2, "launches_upserted": 2}
examples = {
    "/health": ("Database reachability and last import outcomes by source.", {"status":"ok","database":"reachable","sources":{}}),
    "/auth/register": ("Standard registration. Creating admins requires admin access.", pair),
    "/auth/login": ("Start a session. expires_in is measured in seconds.", pair),
    "/auth/refresh": ("Replace both tokens in one transaction.", pair),
    "/auth/logout": ("End a session using its refresh token.", None),
    "/auth/me": ("Current profile.", {"user":user}),
    "/users": ("Admin account directory. Page numbers start at 1.", {"items":[user],"page":1}),
    "/users/{uid}": ("Read, edit or deactivate your profile. Administrators may manage other users.", user),
    "/users/{uid}/role": ("Changes invalidate existing sessions.", user),
    "/launches": ("Launches joined to weather by UTC launch hour. Null weather means missing coverage.", {"items":[launch],"count":1}),
    "/launches/{launch_id}": ("Single stored launch and matching hourly weather.", launch),
    "/analytics/weather-summary": ("Means exclude missing samples. Wind in km/h, temperature in C.", {"total_launches":2,"launches_with_weather":1,"avg_wind_speed_kmh":14}),
    "/analytics/by-location": ("Counts by launch site and pad with mean wind.", {"items":[{"location_name":"Sample","launches_count":2}]}),
    "/analytics/wind-risk": ("Heuristic from wind, gusts and precipitation. Unknown if all absent.", {"summary_counts":{"low":1,"unknown":1},"items":[]}),
    "/analytics/orbits-breakdown": ("Shares of selected launches by orbit.", {"items":[{"orbit_name":"Lunar","count":1,"percentage":50}]}),
    "/analytics/reasons-breakdown": ("Shares over all selected rows including scheduled launches.", {"categories":[{"category":"unknown","count":1,"percentage":50}]}),
    "/analytics/trends": ("Mean wind in km/h per UTC launch month and number of unmatched rows.", {"items":[{"month":"2026-01","launches":2,"missing_wind":1,"wind":14}]}),
    "/admin/usage": ("Request counts and percentage of HTTP 4xx or 5xx in the last 24 hours.", {"routes":[{"label":"GET /health","requests":20,"errors":0,"error_percent":0}]}),
    "/etl/{source}/run": ("Queue launches or weather.", {"run_id":11,"status":"queued","source":"launches"}),
    "/etl/{source}/history": ("Newest imports first.", {"page":1,"items":[run]}),
    "/etl/{source}/results": ("Last import or null.", {"latest":run}),
    "/admin/etl/runs": ("Combined history.", {"items":[run]}),
    "/admin/etl/run": ("Launch feed only.", {"run_id":11,"status":"queued","source":"launches"})
}


def schema(app):
    if app.openapi_schema:
        return app.openapi_schema
    doc = get_openapi(title=app.title, version=app.version, routes=app.routes)
    for path, methods in doc["paths"].items():
        key = path.removeprefix("/api/v1")
        desc, example = examples[key.removeprefix("/public")]
        if key.startswith("/public/"):
            desc = "Guest access. " + desc
        for method, operation in methods.items():
            responses = operation["responses"]
            responses.pop("422", None)
            for code in (400,401,403,404,409,503):
                responses[str(code)] = {"description":"Error", "content":{"application/json":{"example":{
                    "error":{"status":code,"request_id":"uuid","message":"Request failed"}}}}}
            for code in ["200","201","202"]:
                if code in responses:
                    responses[code]["content"]["application/json"]["example"] = (
                        user if method == "post" and key == "/users" else example)
            if "requestBody" in operation:
                value = {"username":"pilot","password":"<your password>"}
                if key in ("/auth/logout","/auth/refresh"):
                    value = {"refresh_token":"<refresh>"}
                elif key.endswith("/role"):
                    value = {"role":"user"}
                elif method == "put":
                    value = {"preferred_location":"Sample"}
                operation["requestBody"]["content"]["application/json"]["example"] = value
            url = path.replace("{source}","launches").replace("{uid}","7").replace("{launch_id}","1")
            operation["description"] = desc + " Example: `" + method.upper() + " " + url + "`."
    app.openapi_schema = doc
    return doc
