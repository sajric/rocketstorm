from datetime import datetime, timezone
import httpx


def parse_hour_utc(net_str: str) -> tuple[str, str, datetime]:
    dt = datetime.fromisoformat(net_str.replace("Z", "+00:00")).astimezone(timezone.utc)
    date_str = dt.strftime("%Y-%m-%d")
    hour_slot = dt.strftime("%Y-%m-%dT%H:00")
    return date_str, hour_slot, dt


def main() -> None:
    ll_url = "https://lldev.thespacedevs.com/2.2.0/launch/upcoming/?limit=2"

    with httpx.Client(timeout=15.0) as client:
        ll_resp = client.get(ll_url)
        ll_resp.raise_for_status()
        launches = ll_resp.json().get("results", [])

        for item in launches:
            name = item.get("name")
            net = item.get("net")
            pad = item.get("pad") or {}
            lat = pad.get("latitude")
            lon = pad.get("longitude")

            print("\n--- Lansiranje ---")
            print("Naziv:", name)
            print("NET:", net)
            print("Koordinate:", lat, lon)

            if not net or lat is None or lon is None:
                print("Preskačem: nedostaje NET ili koordinate rampe.")
                continue

            date_str, hour_slot, dt_utc = parse_hour_utc(net)
            now_utc = datetime.now(timezone.utc)

            base_url = (
                "https://archive-api.open-meteo.com/v1/archive"
                if dt_utc.date() < now_utc.date()
                else "https://api.open-meteo.com/v1/forecast"
            )

            weather_params = {
                "latitude": lat,
                "longitude": lon,
                "start_date": date_str,
                "end_date": date_str,
                "hourly": "temperature_2m,wind_speed_10m,wind_gusts_10m,precipitation,cloud_cover",
                "timezone": "UTC",
            }

            w_resp = client.get(base_url, params=weather_params)
            w_resp.raise_for_status()
            hourly = w_resp.json().get("hourly", {})
            times = hourly.get("time", [])

            if hour_slot not in times:
                print(f"Vremenski slot {hour_slot} nije pronađen u Open-Meteo odgovoru.")
                continue

            idx = times.index(hour_slot)
            print("Vrijeme u satu lansiranja (UTC):", hour_slot)
            print("Temperatura (°C):", hourly.get("temperature_2m", [None])[idx])
            print("Vjetar (km/h):", hourly.get("wind_speed_10m", [None])[idx])
            print("Udari vjetra (km/h):", hourly.get("wind_gusts_10m", [None])[idx])
            print("Padavine (mm):", hourly.get("precipitation", [None])[idx])
            print("Oblačnost (%):", hourly.get("cloud_cover", [None])[idx])


if __name__ == "__main__":
    main()
