CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(100) UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role VARCHAR(20) NOT NULL DEFAULT 'user',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS launches (
    id SERIAL PRIMARY KEY,
    external_id VARCHAR(120) UNIQUE NOT NULL,
    name VARCHAR(255) NOT NULL,
    net_utc TIMESTAMPTZ,
    status_abbrev VARCHAR(32),
    status_name TEXT,
    orbit_name TEXT,
    mission_type TEXT,
    reason_category TEXT,
    reason_detail TEXT,
    pad_name VARCHAR(255),
    location_name VARCHAR(255),
    latitude DOUBLE PRECISION,
    longitude DOUBLE PRECISION,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS launch_weather (
    id SERIAL PRIMARY KEY,
    launch_id INTEGER NOT NULL REFERENCES launches(id) ON DELETE CASCADE,
    hour_utc TIMESTAMPTZ NOT NULL,
    temperature_2m DOUBLE PRECISION,
    wind_speed_10m DOUBLE PRECISION,
    wind_gusts_10m DOUBLE PRECISION,
    precipitation DOUBLE PRECISION,
    cloud_cover DOUBLE PRECISION,
    source_endpoint VARCHAR(32),
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (launch_id, hour_utc)
);

CREATE TABLE IF NOT EXISTS etl_runs (
    id SERIAL PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    status VARCHAR(32) NOT NULL,
    launches_upserted INTEGER NOT NULL DEFAULT 0,
    weather_upserted INTEGER NOT NULL DEFAULT 0,
    error_message TEXT
);

CREATE INDEX IF NOT EXISTS idx_launches_net_utc ON launches (net_utc);
CREATE INDEX IF NOT EXISTS idx_launch_weather_launch_id ON launch_weather (launch_id);
